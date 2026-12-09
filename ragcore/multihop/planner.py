"""History-aware query rewriting and decomposition.

The planner runs one cheap LLM call before retrieval. It returns a
:class:`QueryPlan` whose ``standalone_query`` is what the KG search should run
on, and whose ``sub_queries`` list what evidence needs to be gathered. A plan
with a single sub-query is a valid outcome: the question was rewritten (for
example, a follow-up that relies on the conversation) but not decomposed.

Design notes:

* Planning is opt-in. ``QueryParam.enable_multihop`` wins; when it is ``None``
  the ``MULTIHOP_ENABLED`` env var decides, defaulting to off. That keeps the
  stock WebUI -- which never sends the field -- byte-for-byte compatible.
* A failed plan never fails the query. Unparsable output, an empty rewrite, or
  invalid sub-queries all return ``None`` so ``kg_query`` falls back to the
  original single-query path.
* The plan is cached in the LLM response cache under the ``multihop_plan``
  type, so repeated questions in a long demo do not pay the planning call
  twice. ``handle_cache`` already gates this on ``enable_llm_cache``.
"""

from __future__ import annotations

import json
import logging
from dataclasses import dataclass

import json_repair

from ragcore.constants import DEFAULT_QUERY_PRIORITY
from ragcore.prompt import PROMPTS
from ragcore.utils import (
    CacheData,
    compute_args_hash,
    get_env_value,
    get_llm_cache_identity,
    handle_cache,
    remove_think_tags,
    save_to_cache,
    serialize_llm_cache_identity,
    strip_markdown_code_fence,
    tolerant_load_json_dict,
)

logger = logging.getLogger(__name__)

# Bump when the prompt or normalization changes in a way that invalidates
# previously cached plans. The version is part of the planning cache key only;
# answer cache keys carry the plan signature itself.
_MULTIHOP_PLAN_VERSION = "v1"

# Modes that actually run a KG retrieval. ``naive`` searches chunks only and
# ``bypass`` skips retrieval, so neither can use the plan.
_KG_MODES = frozenset({"local", "global", "hybrid", "mix"})

# Markers that usually mean "this question needs several pieces of evidence".
# They are a cheap pre-filter only; the LLM makes the real decision.
_COMPLEX_MARKERS = (
    "并且",
    "同时",
    "分别",
    "比较",
    "对比",
    "一共",
    "总共",
    "合计",
    "以及",
    "还有",
    "然后",
    "为什么",
    "影响",
    "如果",
)

_MAX_KEYWORD_CHARS = 64
_MAX_KEYWORDS_PER_LIST = 8
_MAX_SUBQUERY_CHARS = 300
_MAX_HISTORY_MESSAGES = 6
_MAX_HISTORY_CONTENT_CHARS = 400
_DEFAULT_MAX_SUBQUERIES = 3


@dataclass(frozen=True)
class SubQuery:
    """One focused retrieval query plus the keywords that drive KG search."""

    query: str
    high_level_keywords: tuple[str, ...] = ()
    low_level_keywords: tuple[str, ...] = ()


@dataclass(frozen=True)
class QueryPlan:
    """The planning result for one user question."""

    original_query: str
    standalone_query: str
    sub_queries: tuple[SubQuery, ...]
    decomposed: bool

    @property
    def retrieval_query(self) -> str:
        """Query text the stock retrieval stages should run on."""

        return self.standalone_query or self.original_query

    @property
    def high_level_keywords(self) -> list[str]:
        """Merged high-level keywords; empty when no sub-query supplied any."""

        return _merge_keyword_lists(sq.high_level_keywords for sq in self.sub_queries)

    @property
    def low_level_keywords(self) -> list[str]:
        """Merged low-level keywords; empty when no sub-query supplied any."""

        return _merge_keyword_lists(sq.low_level_keywords for sq in self.sub_queries)

    @property
    def signature(self) -> str:
        """Stable fingerprint of the plan for the answer-cache key."""

        payload = {
            "version": _MULTIHOP_PLAN_VERSION,
            "standalone": self.standalone_query,
            "decomposed": self.decomposed,
            "sub_queries": [
                {
                    "query": sq.query,
                    "hl": list(sq.high_level_keywords),
                    "ll": list(sq.low_level_keywords),
                }
                for sq in self.sub_queries
            ],
        }
        return json.dumps(
            payload, ensure_ascii=False, sort_keys=True, separators=(",", ":")
        )


def multihop_enabled(query_param) -> bool:
    """Whether planning is requested for this query.

    ``QueryParam.enable_multihop`` is tri-state: an explicit request value
    overrides the server default from ``MULTIHOP_ENABLED``.
    """

    explicit = getattr(query_param, "enable_multihop", None)
    if explicit is not None:
        return bool(explicit)
    return get_env_value("MULTIHOP_ENABLED", False, bool)


def _max_subqueries() -> int:
    value = get_env_value("MULTIHOP_MAX_SUBQUERIES", _DEFAULT_MAX_SUBQUERIES, int)
    return max(1, min(5, value))


def _should_plan(query: str, query_param) -> bool:
    """Cheap trigger so most simple lookups never pay the planning call.

    An explicit ``enable_multihop=True`` always plans; otherwise a follow-up
    (history present), a compound marker, or a long question is required.
    """

    if getattr(query_param, "enable_multihop", None) is True:
        return True
    history = getattr(query_param, "conversation_history", None) or []
    if history:
        return True
    text = (query or "").strip()
    if any(marker in text for marker in _COMPLEX_MARKERS):
        return True
    return len(text) >= 30


def _format_history(history: list[dict]) -> str:
    """Render the tail of the conversation for the planning prompt."""

    if not history:
        return "(no prior conversation)"

    lines: list[str] = []
    for message in history[-_MAX_HISTORY_MESSAGES:]:
        if not isinstance(message, dict):
            continue
        role = str(message.get("role", "user")).strip() or "user"
        content = str(message.get("content", "")).strip()
        if not content:
            continue
        if len(content) > _MAX_HISTORY_CONTENT_CHARS:
            content = content[:_MAX_HISTORY_CONTENT_CHARS] + "…"
        lines.append(f"{role}: {content}")
    return "\n".join(lines) if lines else "(no prior conversation)"


def _normalize_keywords(value) -> tuple[str, ...]:
    """Normalize one keyword list: strings only, trimmed, capped, deduped."""

    if not isinstance(value, list):
        return ()
    result: list[str] = []
    seen: set[str] = set()
    for item in value:
        if not isinstance(item, str):
            continue
        keyword = item.strip()
        if not keyword or len(keyword) > _MAX_KEYWORD_CHARS:
            continue
        lowered = keyword.lower()
        if lowered in seen:
            continue
        seen.add(lowered)
        result.append(keyword)
        if len(result) >= _MAX_KEYWORDS_PER_LIST:
            break
    return tuple(result)


def _merge_keyword_lists(groups) -> list[str]:
    merged: list[str] = []
    seen: set[str] = set()
    for group in groups:
        for keyword in group:
            lowered = keyword.lower()
            if lowered in seen:
                continue
            seen.add(lowered)
            merged.append(keyword)
    return merged


def _parse_plan_payload(result) -> dict | None:
    """Tolerantly turn a provider response into a JSON object."""

    if result is None:
        return None

    if hasattr(result, "model_dump") and callable(result.model_dump):
        payload = result.model_dump()
    elif isinstance(result, dict):
        payload = result
    elif isinstance(result, str):
        cleaned = strip_markdown_code_fence(remove_think_tags(result))
        try:
            payload = json.loads(cleaned)
        except json.JSONDecodeError as strict_error:
            try:
                payload = json_repair.loads(cleaned)
                if not isinstance(payload, dict):
                    payload = tolerant_load_json_dict(cleaned) or payload
                logger.warning(
                    "Multi-hop plan required JSON repair: %s; response: %r",
                    strict_error,
                    cleaned[:300],
                )
            except Exception as repair_error:
                logger.warning(
                    "Multi-hop plan JSON parsing failed: %s; repair failed: %s; "
                    "response: %r",
                    strict_error,
                    repair_error,
                    cleaned[:300],
                )
                return None
    else:
        logger.warning(
            "Unsupported multi-hop plan response type: %s", type(result).__name__
        )
        return None

    return payload if isinstance(payload, dict) else None


def _build_plan(query: str, payload: dict) -> QueryPlan | None:
    """Validate a parsed payload and build the plan; None when unusable."""

    if not isinstance(payload, dict):
        return None

    raw_sub_queries = payload.get("sub_queries")
    if not isinstance(raw_sub_queries, list):
        return None

    standalone = str(payload.get("standalone_query", "") or "").strip()
    if not standalone:
        standalone = (query or "").strip()
    if not standalone:
        return None

    limit = _max_subqueries()
    sub_queries: list[SubQuery] = []
    seen: set[str] = set()
    for entry in raw_sub_queries:
        if not isinstance(entry, dict):
            continue
        sub_text = str(entry.get("query", "") or "").strip()
        if not sub_text or len(sub_text) > _MAX_SUBQUERY_CHARS:
            continue
        lowered = sub_text.lower()
        if lowered in seen:
            continue
        seen.add(lowered)
        sub_queries.append(
            SubQuery(
                query=sub_text,
                high_level_keywords=_normalize_keywords(
                    entry.get("high_level_keywords")
                ),
                low_level_keywords=_normalize_keywords(entry.get("low_level_keywords")),
            )
        )
        if len(sub_queries) >= limit:
            break

    if not sub_queries:
        # A rewrite on its own is still useful (history resolution), so keep it
        # as a single-sub-query plan only when the model explicitly asked not
        # to decompose. Otherwise treat the payload as unusable.
        if payload.get("needs_decomposition") is True:
            return None
        sub_queries = [SubQuery(query=standalone)]

    decomposed = bool(payload.get("needs_decomposition")) and len(sub_queries) > 1
    return QueryPlan(
        original_query=query,
        standalone_query=standalone,
        sub_queries=tuple(sub_queries),
        decomposed=decomposed,
    )


def _plan_cache_hash(query: str, query_param, global_config: dict) -> str:
    history = getattr(query_param, "conversation_history", None) or []
    history_digest = compute_args_hash(
        *[
            f"{m.get('role', '')}:{m.get('content', '')}"
            for m in history
            if isinstance(m, dict)
        ]
    )
    llm_identity = get_llm_cache_identity(global_config, "keyword")
    return compute_args_hash(
        _MULTIHOP_PLAN_VERSION,
        query,
        history_digest,
        "\n<llm_identity>\n",
        serialize_llm_cache_identity(llm_identity),
    )


async def maybe_plan_query(
    query: str,
    query_param,
    global_config: dict,
    hashing_kv=None,
) -> QueryPlan | None:
    """Plan retrieval for ``query``; ``None`` means "use the stock path".

    Any failure is swallowed and logged: multi-hop is an enhancement, never a
    precondition for answering.
    """

    if not multihop_enabled(query_param):
        return None
    if getattr(query_param, "mode", "mix") not in _KG_MODES:
        return None
    if not (query or "").strip():
        return None
    if not _should_plan(query, query_param):
        return None

    role_llm_funcs = global_config.get("role_llm_funcs") or {}
    planner_func = role_llm_funcs.get("keyword")
    if planner_func is None:
        logger.warning("Multi-hop planning skipped: no keyword LLM role configured")
        return None

    history = getattr(query_param, "conversation_history", None) or []
    prompt = PROMPTS["multihop_plan"].format(
        max_subqueries=_max_subqueries(),
        history=_format_history(history),
        query=query,
    )

    args_hash = _plan_cache_hash(query, query_param, global_config)
    cached = await handle_cache(
        hashing_kv, args_hash, query, query_param.mode, cache_type="multihop_plan"
    )
    if cached is not None:
        cached_payload = _parse_plan_payload(cached[0])
        if cached_payload is not None:
            plan = _build_plan(query, cached_payload)
            if plan is not None:
                logger.debug("Multi-hop plan cache hit")
                return plan

    try:
        raw_result = await planner_func(prompt, _priority=DEFAULT_QUERY_PRIORITY)
    except Exception as error:  # noqa: BLE001 - enhancement must not break queries
        logger.warning("Multi-hop planning LLM call failed: %s", error)
        return None

    payload = _parse_plan_payload(raw_result)
    if payload is None:
        logger.warning("Multi-hop plan response was not valid JSON; falling back")
        return None

    plan = _build_plan(query, payload)
    if plan is None:
        logger.warning("Multi-hop plan payload was unusable; falling back")
        return None

    if hashing_kv is not None and isinstance(raw_result, str):
        try:
            await save_to_cache(
                hashing_kv,
                CacheData(
                    args_hash=args_hash,
                    content=raw_result,
                    prompt=query,
                    mode=query_param.mode,
                    cache_type="multihop_plan",
                    queryparam={
                        "multihop_plan_version": _MULTIHOP_PLAN_VERSION,
                        "max_subqueries": _max_subqueries(),
                    },
                ),
            )
        except Exception as error:  # noqa: BLE001 - cache is best effort
            logger.warning("Failed to cache multi-hop plan: %s", error)

    logger.info(
        "Multi-hop plan: %d sub-quer%s (decomposed=%s)",
        len(plan.sub_queries),
        "y" if len(plan.sub_queries) == 1 else "ies",
        plan.decomposed,
    )
    return plan
