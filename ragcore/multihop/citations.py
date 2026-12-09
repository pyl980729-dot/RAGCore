"""Citation checking for answers generated over KG context.

The stock prompt asks the model to cite sources as ``[1]``-style footnotes, and
the retrieval payload ships a reference list whose ``reference_id`` values are
the numbers those footnotes point at. Nothing verified the two stay in sync:
the model can cite a number that has no reference, or ignore references it was
given. This module reports both cases and, when configured, removes the
dangling markers so the answer text never points at nothing.

Reference ids are per-response (``generate_reference_list_from_chunks`` in
``ragcore.utils`` assigns them by file), so they must never be treated as
stable across queries -- only chunk ids are stable.
"""

from __future__ import annotations

import logging
import re

from ragcore.utils import get_env_value

logger = logging.getLogger(__name__)

_MARKER_PATTERN = re.compile(r"\[\^?(\d{1,3})\]")
_MAX_STRIP_PASSES = 2


def citation_check_enabled() -> bool:
    """Whether post-generation citation checking runs (on by default)."""

    return get_env_value("MULTIHOP_CITATION_CHECK", True, bool)


def _reference_index(raw_data: dict) -> dict[str, dict]:
    """Map string reference ids (``"1"``) to their reference rows."""

    references = (raw_data or {}).get("data", {}).get("references") or []
    index: dict[str, dict] = {}
    for reference in references:
        if not isinstance(reference, dict):
            continue
        reference_id = str(reference.get("reference_id", "")).strip()
        if reference_id:
            index[reference_id] = reference
    return index


def verify_citations(
    answer: str,
    raw_data: dict,
    *,
    strip_dangling: bool | None = None,
) -> dict:
    """Check footnote markers against the reference list in ``raw_data``.

    Returns the report and mutates ``raw_data["metadata"]["citation_check"]``
    so ``/query/data`` exposes it. The answer itself is cleaned in place only
    when ``strip_dangling`` (or ``MULTIHOP_CITATION_STRIP_DANGLING``, default
    true) is enabled and dangling markers exist.
    """

    if strip_dangling is None:
        strip_dangling = get_env_value("MULTIHOP_CITATION_STRIP_DANGLING", True, bool)

    index = _reference_index(raw_data)
    markers = _MARKER_PATTERN.findall(answer or "")

    cited_order: list[str] = []
    dangling: list[str] = []
    citations: list[dict] = []
    for marker in markers:
        reference_id = str(int(marker))
        if reference_id in index:
            if reference_id not in cited_order:
                cited_order.append(reference_id)
                reference = index[reference_id]
                citations.append(
                    {
                        "marker": f"[{reference_id}]",
                        "reference_id": reference_id,
                        "file_path": reference.get("file_path"),
                    }
                )
        elif reference_id not in dangling:
            dangling.append(reference_id)

    uncited = [rid for rid in index if rid not in cited_order]

    cleaned_answer = answer
    if dangling and strip_dangling and answer:
        for _ in range(_MAX_STRIP_PASSES):
            cleaned_answer = _MARKER_PATTERN.sub(
                lambda match: (
                    match.group(0) if str(int(match.group(1))) in index else ""
                ),
                cleaned_answer,
            )
        cleaned_answer = re.sub(r"[ \t]{2,}", " ", cleaned_answer)
        cleaned_answer = re.sub(r"\s+([，。；：、！？,.!?;:])", r"\1", cleaned_answer)

    report = {
        "markers_found": len(markers),
        "valid_markers": len(markers)
        - sum(1 for marker in markers if str(int(marker)) in dangling),
        "dangling_markers": [f"[{rid}]" for rid in dangling],
        "uncited_reference_ids": uncited,
        "citations": citations,
        "stripped": bool(dangling and strip_dangling),
    }

    if not isinstance(raw_data.get("metadata"), dict):
        raw_data["metadata"] = {}
    raw_data["metadata"]["citation_check"] = report

    if dangling:
        logger.info(
            "Citation check: %d dangling marker(s) %s, %d uncited reference(s)",
            len(dangling),
            [f"[{rid}]" for rid in dangling],
            len(uncited),
        )

    return {"report": report, "cleaned_answer": cleaned_answer}
