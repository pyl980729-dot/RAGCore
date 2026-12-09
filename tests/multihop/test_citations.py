"""Citation checking: marker mapping, dangling detection and cleanup."""

import pytest

from ragcore.multihop.citations import verify_citations

pytestmark = pytest.mark.offline


def _raw_data(*file_paths):
    return {
        "metadata": {},
        "data": {
            "references": [
                {"reference_id": str(index + 1), "file_path": path}
                for index, path in enumerate(file_paths)
            ]
        },
    }


def test_valid_markers_are_mapped_to_reference_files():
    raw_data = _raw_data("a.md", "b.md")
    result = verify_citations("住宿费上限为 600 元 [1]，餐补为 100 元 [2]。", raw_data)

    report = result["report"]
    assert report["markers_found"] == 2
    assert report["dangling_markers"] == []
    assert report["uncited_reference_ids"] == []
    assert [c["file_path"] for c in report["citations"]] == ["a.md", "b.md"]
    assert result["cleaned_answer"] == "住宿费上限为 600 元 [1]，餐补为 100 元 [2]。"
    assert raw_data["metadata"]["citation_check"] == report


def test_dangling_markers_are_reported_and_stripped():
    raw_data = _raw_data("a.md")
    result = verify_citations("住宿费上限为 600 元 [3]。", raw_data)

    report = result["report"]
    assert report["dangling_markers"] == ["[3]"]
    assert report["stripped"] is True
    assert result["cleaned_answer"] == "住宿费上限为 600 元。"
    assert raw_data["metadata"]["citation_check"]["dangling_markers"] == ["[3]"]


def test_caret_footnote_markers_are_supported():
    raw_data = _raw_data("a.md")
    result = verify_citations("住宿费 [^1]", raw_data)
    assert result["report"]["dangling_markers"] == []
    assert result["report"]["citations"][0]["reference_id"] == "1"


def test_uncited_references_are_listed():
    raw_data = _raw_data("a.md", "b.md")
    result = verify_citations("只引用了 [1]。", raw_data)
    assert result["report"]["uncited_reference_ids"] == ["2"]


def test_strip_can_be_disabled():
    raw_data = _raw_data("a.md")
    result = verify_citations("限 600 元 [9]。", raw_data, strip_dangling=False)
    assert result["report"]["stripped"] is False
    assert result["cleaned_answer"] == "限 600 元 [9]。"


def test_answer_without_references_reports_every_marker():
    raw_data = {"metadata": {}, "data": {"references": []}}
    result = verify_citations("限 600 元 [1]。", raw_data)
    assert result["report"]["dangling_markers"] == ["[1]"]
    assert result["cleaned_answer"] == "限 600 元。"
