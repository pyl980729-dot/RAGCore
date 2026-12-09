"""Contract drift guards and runtime-isolation checks for ``ragcore_cli``."""

from __future__ import annotations

import os
from pathlib import Path
import subprocess
import sys
import tomllib
from typing import get_args

import pytest

import ragcore_cli
from ragcore.base import DocStatus
from ragcore_cli.views import ACTIVE_DOC_STATUSES
from ragcore_cli.client import (
    DOC_STATUSES,
    QUERY_MODES,
    RETRIEVE_MODES,
    SORT_DIRECTIONS,
    SORT_FIELDS,
)

pytestmark = pytest.mark.offline

_DELIBERATELY_EXCLUDED_DOC_STATUSES = frozenset({"preprocessed"})


def test_client_enums_match_server_models(monkeypatch):
    # ragcore.api.auth parses sys.argv on first import via ragcore.api.config.
    monkeypatch.setattr(sys, "argv", ["ragcore-server"])
    from ragcore.api.routers.document_routes import DocumentsRequest
    from ragcore.api.routers.query_routes import QueryRequest

    server_query_modes = set(get_args(QueryRequest.model_fields["mode"].annotation))
    assert set(QUERY_MODES) == server_query_modes
    assert set(RETRIEVE_MODES) == server_query_modes - {"bypass"}

    server_doc_statuses = {status.value for status in DocStatus}
    # Ensure the deliberate exclusion stays accurate rather than going stale.
    assert _DELIBERATELY_EXCLUDED_DOC_STATUSES <= server_doc_statuses
    assert (
        set(DOC_STATUSES) == server_doc_statuses - _DELIBERATELY_EXCLUDED_DOC_STATUSES
    )
    # Every status is either still moving (a --wait keeps polling) or settled:
    # a status added to DocStatus must be classified here.
    assert set(ACTIVE_DOC_STATUSES) | {"processed", "failed", "deleting"} == set(
        DOC_STATUSES
    )

    server_sort_fields = set(
        get_args(DocumentsRequest.model_fields["sort_field"].annotation)
    )
    assert set(SORT_FIELDS) == server_sort_fields

    server_sort_directions = set(
        get_args(DocumentsRequest.model_fields["sort_direction"].annotation)
    )
    assert set(SORT_DIRECTIONS) == server_sort_directions

    # Keep MCP tool Literal types in lockstep with ragcore_cli.client constants.
    from ragcore_cli.mcp_server import (
        DocStatusValue,
        QueryMode,
        RetrieveMode,
        SortDirection,
        SortField,
    )

    assert set(get_args(QueryMode)) == set(QUERY_MODES)
    assert set(get_args(RetrieveMode)) == set(RETRIEVE_MODES)
    assert set(get_args(DocStatusValue)) == set(DOC_STATUSES)
    assert set(get_args(SortField)) == set(SORT_FIELDS)
    assert set(get_args(SortDirection)) == set(SORT_DIRECTIONS)


def test_cli_version_matches_core_version():
    """ragcore-cli is released in lockstep with ragcore, which pins it exactly."""
    from ragcore._version import __version__ as core_version

    assert ragcore_cli.__version__ == core_version
    checkout = Path(__file__).resolve().parents[2]
    # The tests must exercise this checkout's ragcore_cli, not the one an
    # editable install in a shared venv points at (pytest `pythonpath`).
    assert (
        Path(ragcore_cli.__file__).resolve().is_relative_to(checkout / "ragcore-cli")
    )
    pyproject = checkout / "pyproject.toml"
    dependencies = tomllib.loads(pyproject.read_text(encoding="utf-8"))["project"][
        "dependencies"
    ]
    cli_pins = [d for d in dependencies if d.startswith("ragcore-cli")]
    assert cli_pins == [f"ragcore-cli=={core_version}"]


def test_client_runtime_does_not_import_ragcore_or_fastapi():
    """``ragcore_cli`` must run where only the ``ragcore-cli`` distribution is installed."""
    repo_root = str(Path(ragcore_cli.__file__).resolve().parents[1])
    env = dict(os.environ)
    existing = env.get("PYTHONPATH")
    env["PYTHONPATH"] = f"{repo_root}{os.pathsep}{existing}" if existing else repo_root
    probe = (
        "import sys; "
        "import ragcore_cli; "
        "import ragcore_cli.cli; "
        "forbidden = [m for m in sys.modules if m == 'fastapi' or m.startswith('fastapi.') "
        "or m == 'ragcore' or m.startswith('ragcore.') "
        "or m == 'mcp' or m.startswith('mcp.')]; "
        "assert not forbidden, f'Unexpected server/MCP imports: {forbidden}'"
    )
    proc = subprocess.run(
        [sys.executable, "-c", probe],
        capture_output=True,
        text=True,
        env=env,
        check=False,
    )
    assert proc.returncode == 0, proc.stderr or proc.stdout
