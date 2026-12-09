"""Multi-hop query planning for RAGCore.

This package adds a history-aware planning step in front of the stock KG
retrieval pipeline:

* :mod:`ragcore.multihop.planner` rewrites the current question into a
  self-contained query and optionally decomposes it into focused sub-queries.
* :mod:`ragcore.multihop.citations` checks the footnote markers of the final
  answer against the reference list returned with the context.

The stock single-query behaviour is preserved unless ``MULTIHOP_ENABLED`` (or
the per-request ``enable_multihop`` flag) turns planning on.
"""

from ragcore.multihop.planner import (
    QueryPlan,
    SubQuery,
    maybe_plan_query,
    multihop_enabled,
)

__all__ = [
    "QueryPlan",
    "SubQuery",
    "maybe_plan_query",
    "multihop_enabled",
]
