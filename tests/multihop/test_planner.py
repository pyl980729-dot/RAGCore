"""Multi-hop planner: gating, tolerant parsing and validation."""

import pytest

from ragcore.base import QueryParam
from ragcore.multihop import planner

pytestmark = pytest.mark.offline


class _FakeLLM:
    def __init__(self, *responses):
        self._responses = list(responses)
        self.calls: list[str] = []

    async def __call__(self, prompt, **kwargs):
        self.calls.append(prompt)
        response = self._responses.pop(0)
        if isinstance(response, Exception):
            raise response
        return response


def _config(llm):
    return {"role_llm_funcs": {"keyword": llm}}


def _plan_json(sub_queries, standalone="上海出差住宿标准是多少？", decomposed=True):
    import json

    return json.dumps(
        {
            "standalone_query": standalone,
            "needs_decomposition": decomposed,
            "sub_queries": sub_queries,
        },
        ensure_ascii=False,
    )


async def test_disabled_planner_never_calls_llm(monkeypatch):
    monkeypatch.setenv("MULTIHOP_ENABLED", "false")
    llm = _FakeLLM()
    plan = await planner.maybe_plan_query(
        "住宿标准是多少", QueryParam(mode="mix"), _config(llm)
    )
    assert plan is None
    assert llm.calls == []


async def test_naive_mode_ignores_multihop():
    llm = _FakeLLM()
    plan = await planner.maybe_plan_query(
        "住宿标准是多少",
        QueryParam(mode="naive", enable_multihop=True),
        _config(llm),
    )
    assert plan is None
    assert llm.calls == []


async def test_server_default_on_still_skips_simple_questions(monkeypatch):
    monkeypatch.setenv("MULTIHOP_ENABLED", "true")
    llm = _FakeLLM()
    plan = await planner.maybe_plan_query(
        "住宿标准是多少", QueryParam(mode="mix"), _config(llm)
    )
    assert plan is None
    assert llm.calls == []


async def test_follow_up_question_is_rewritten_from_history():
    llm = _FakeLLM(
        _plan_json(
            [
                {
                    "query": "上海住宿标准是多少？",
                    "high_level_keywords": ["差旅报销"],
                    "low_level_keywords": ["上海", "住宿标准"],
                }
            ],
            standalone="上海住宿标准是多少？",
            decomposed=False,
        )
    )
    param = QueryParam(
        mode="mix",
        enable_multihop=True,
        conversation_history=[
            {"role": "user", "content": "北京住宿标准是多少？"},
            {"role": "assistant", "content": "北京每晚 600 元。"},
        ],
    )
    plan = await planner.maybe_plan_query("那上海呢？", param, _config(llm))

    assert plan is not None
    assert plan.standalone_query == "上海住宿标准是多少？"
    assert plan.decomposed is False
    assert len(plan.sub_queries) == 1
    assert plan.retrieval_query == "上海住宿标准是多少？"
    # The history has to reach the planning prompt.
    assert "北京住宿标准是多少" in llm.calls[0]


async def test_compound_question_decomposes_and_merges_keywords():
    llm = _FakeLLM(
        _plan_json(
            [
                {
                    "query": "上海住宿标准",
                    "high_level_keywords": ["差旅报销"],
                    "low_level_keywords": ["上海", "住宿标准"],
                },
                {
                    "query": "餐费补贴标准",
                    "high_level_keywords": ["差旅报销"],
                    "low_level_keywords": ["餐补", "出差"],
                },
            ]
        )
    )
    plan = await planner.maybe_plan_query(
        "去上海出差 3 晚，住宿和餐补一共能报多少？",
        QueryParam(mode="mix", enable_multihop=True),
        _config(llm),
    )

    assert plan is not None
    assert plan.decomposed is True
    assert [sq.query for sq in plan.sub_queries] == ["上海住宿标准", "餐费补贴标准"]
    assert plan.high_level_keywords == ["差旅报销"]
    assert plan.low_level_keywords == ["上海", "住宿标准", "餐补", "出差"]


async def test_fenced_json_and_duplicate_subqueries_are_tolerated():
    llm = _FakeLLM(
        "```json\n"
        + _plan_json(
            [
                {"query": "住宿标准"},
                {"query": "住宿标准"},
                {"query": ""},
                {"query": "餐补标准"},
            ]
        )
        + "\n```"
    )
    plan = await planner.maybe_plan_query(
        "住宿和餐补分别是多少？",
        QueryParam(mode="mix", enable_multihop=True),
        _config(llm),
    )

    assert plan is not None
    assert [sq.query for sq in plan.sub_queries] == ["住宿标准", "餐补标准"]


async def test_declared_decomposition_with_one_query_is_not_decomposed():
    llm = _FakeLLM(_plan_json([{"query": "住宿标准"}]))
    plan = await planner.maybe_plan_query(
        "住宿标准怎么算？",
        QueryParam(mode="mix", enable_multihop=True),
        _config(llm),
    )
    assert plan is not None
    assert plan.decomposed is False


async def test_invalid_decomposition_payload_falls_back():
    llm = _FakeLLM('{"needs_decomposition": true, "sub_queries": [{"query": ""}]}')
    plan = await planner.maybe_plan_query(
        "住宿和餐补分别是多少？",
        QueryParam(mode="mix", enable_multihop=True),
        _config(llm),
    )
    assert plan is None


async def test_llm_failure_does_not_break_the_query():
    llm = _FakeLLM(RuntimeError("provider down"))
    plan = await planner.maybe_plan_query(
        "住宿和餐补分别是多少？",
        QueryParam(mode="mix", enable_multihop=True),
        _config(llm),
    )
    assert plan is None


async def test_subquery_limit_is_enforced(monkeypatch):
    monkeypatch.setenv("MULTIHOP_MAX_SUBQUERIES", "2")
    llm = _FakeLLM(
        _plan_json(
            [
                {"query": "a"},
                {"query": "b"},
                {"query": "c"},
            ]
        )
    )
    plan = await planner.maybe_plan_query(
        "a 和 b 还有 c 分别是什么？",
        QueryParam(mode="mix", enable_multihop=True),
        _config(llm),
    )
    assert plan is not None
    assert [sq.query for sq in plan.sub_queries] == ["a", "b"]
