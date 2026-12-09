"""Thin async REST client and JSON CLI for ``ragcore-server``.

This package must never import ``ragcore`` (or FastAPI): it is published on its
own as the ``ragcore-cli`` distribution and must run without the server stack.
"""

from ragcore_cli._version import __version__
from ragcore_cli.client import (
    DEFAULT_SERVER_URL,
    DEFAULT_TIMEOUT_SECONDS,
    DOC_STATUSES,
    QUERY_MODES,
    RETRIEVE_MODES,
    SORT_DIRECTIONS,
    SORT_FIELDS,
    RAGCoreAPIError,
    RAGCoreClient,
    RAGCoreClientConfig,
    RAGCoreConfigError,
    RAGCoreConnectionError,
    RAGCoreValidationError,
)

__all__ = [
    "DEFAULT_SERVER_URL",
    "DEFAULT_TIMEOUT_SECONDS",
    "DOC_STATUSES",
    "QUERY_MODES",
    "RETRIEVE_MODES",
    "SORT_DIRECTIONS",
    "SORT_FIELDS",
    "RAGCoreAPIError",
    "RAGCoreClient",
    "RAGCoreClientConfig",
    "RAGCoreConfigError",
    "RAGCoreConnectionError",
    "RAGCoreValidationError",
    "__version__",
]
