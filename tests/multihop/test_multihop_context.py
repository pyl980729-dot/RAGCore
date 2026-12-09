"""Multi-hop retrieval merging and its use of the shared 4-stage pipeline."""

import pytest

from ragcore.base import QueryContextResult, QueryParam
from ragcore.multihop.planner import QueryPlan, SubQuery
from ragcore import operate

pytestmark = pytest.mark.offline


class _FakeChunkStorage:
    def __init__(self):
        self.global_config = {}
        self.embedding_calls: list[list[str]] = []

    async def embedding_func(self, texts, **kwargs):
        self.embedding_calls.append(list(texts))
        return [[0.5] * 4 for _ in texts]


def _plan():
    return QueryPlan(
        original_query="去上海出差 3 晚，住宿和餐补一共能报多少？",
        standalone_query="上海出差 3 晚的住宿与餐补标准",
        sub_queries=(
            SubQuery(
                query="上海住宿标准",
                high_level_keywords=("差旅报销",),
                low_level_keywords=("上海", "住宿标准"),
            ),
            SubQuery(
                query="餐补标准",
                high_level_keywords=("差旅报销",),
                low_level_keywords=("餐补",),
            ),
        ),
        decomposed=True,
    )


@pytest.mark.asyncio
async def test_build_multihop_context_merges_and_delegates(monkeypatch):
    seen_queries: list[str] = []
    captured: dict = {}

    async def fake_keywords(query, param, global_config, hashing_kv=None):
        seen_queries.append(query)
        return list(param.hl_keywords), list(param.ll_keywords)

    async def fake_search(
        query,
        ll_keywords,
        hl_keywords,
        knowledge_graph_inst,
        entities_vdb,
        relationships_vdb,
        text_chunks_db,
        query_param,
        chunks_vdb=None,
        progress_callback=None,
    ):
        captured.setdefault("top_k", []).append(query_param.top_k)
        return {
            "final_entities": [
                {"entity_name": "住宿标准", "description": "x"},
                {"entity_name": "餐补"},
            ],
            "final_relations": [
                {"src_id": "住宿标准", "tgt_id": "上海", "weight": 1.0},
                {"src_id": "上海", "tgt_id": "住宿标准", "weight": 0.9},
            ],
            "vector_chunks": [
                {"chunk_id": "chunk-1", "content": "c1", "file_path": "a.md"},
                {"chunk_id": "chunk-2", "content": "c2", "file_path": "a.md"},
            ],
            "chunk_tracking": {"chunk-1": {"source": "E", "frequency": 1, "order": 1}},
            "query_embedding": [0.1, 0.2],
        }

    async def fake_finalize(search_result, query, *args, **kwargs):
        captured["search_result"] = search_result
        captured["query"] = query
        return QueryContextResult(
            context="ctx",
            raw_data={
                "metadata": {"query_mode": "mix"},
                "data": {"entities": [], "relationships": [], "chunks": []},
            },
        )

    monkeypatch.setattr(operate, "get_keywords_from_query", fake_keywords)
    monkeypatch.setattr(operate, "_perform_kg_search", fake_search)
    monkeypatch.setattr(operate, "_finalize_query_context", fake_finalize)

    chunk_storage = _FakeChunkStorage()
    result = await operate._build_multihop_context(
        _plan(),
        knowledge_graph_inst=object(),
        entities_vdb=object(),
        relationships_vdb=object(),
        text_chunks_db=chunk_storage,
        query_param=QueryParam(mode="mix", top_k=40, chunk_top_k=20),
        chunks_vdb=object(),
    )

    assert result is not None
    assert seen_queries == ["上海住宿标准", "餐补标准"]
    # Every sub-query keeps the caller's budget; stage 4 caps the merged context.
    assert captured["top_k"] == [40, 40]

    merged = captured["search_result"]
    assert [entity["entity_name"] for entity in merged["final_entities"]] == [
        "住宿标准",
        "餐补",
    ]
    # (住宿标准, 上海) and (上海, 住宿标准) are the same undirected relation.
    assert len(merged["final_relations"]) == 1
    assert len(merged["vector_chunks"]) == 2
    # The shared chunk was seen twice and its frequency accumulated.
    assert merged["chunk_tracking"]["chunk-1"]["frequency"] == 2

    # The rewritten question, not the first sub-query, drives vector selection.
    assert captured["query"] == "上海出差 3 晚的住宿与餐补标准"
    assert chunk_storage.embedding_calls == [["上海出差 3 晚的住宿与餐补标准"]]

    multihop = result.raw_data["metadata"]["processing_info"]["multihop"]
    assert multihop["decomposed"] is True
    assert multihop["sub_query_count"] == 2
    assert [item["query"] for item in multihop["sub_queries"]] == [
        "上海住宿标准",
        "餐补标准",
    ]


@pytest.mark.asyncio
async def test_single_query_context_delegates_to_shared_finalizer(monkeypatch):
    captured = {}

    async def fake_search(*args, **kwargs):
        return {
            "final_entities": [{"entity_name": "住宿标准"}],
            "final_relations": [],
            "vector_chunks": [],
            "chunk_tracking": {},
            "query_embedding": None,
        }

    async def fake_finalize(search_result, query, *args, **kwargs):
        captured["query"] = query
        return QueryContextResult(context="ctx", raw_data={"metadata": {}, "data": {}})

    monkeypatch.setattr(operate, "_perform_kg_search", fake_search)
    monkeypatch.setattr(operate, "_finalize_query_context", fake_finalize)

    result = await operate._build_query_context(
        "上海住宿标准",
        "住宿标准",
        "差旅报销",
        knowledge_graph_inst=object(),
        entities_vdb=object(),
        relationships_vdb=object(),
        text_chunks_db=_FakeChunkStorage(),
        query_param=QueryParam(mode="mix"),
    )

    assert result is not None
    assert captured["query"] == "上海住宿标准"
