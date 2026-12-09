# RAGCore MCP Server (`ragcore-mcp`)

`ragcore-mcp` is an optional local `stdio` [Model Context Protocol (MCP)](https://modelcontextprotocol.io/) adapter built on the official `mcp` Python SDK over `ragcore_cli`. It serves MCP hosts that do not have a shell (such as Claude Desktop). For shell-capable agents, scripts, and CI, use the [`ragcore` CLI](ClientCLI.md) instead.

## Installation

Install `ragcore-cli` with the optional `mcp` extra. It adds the official `mcp` SDK and that SDK's own dependencies (`pydantic`, `starlette`, `uvicorn`, `jsonschema` and others) to `aiohttp`, and still installs without the `ragcore` server stack:

```bash
pip install 'ragcore-cli[mcp]'
```

## Quick Start (Claude Desktop)

1. Start `ragcore-server` (one server instance per workspace; configure `RAGCORE_API_KEY` if authentication is enabled).
2. Register `ragcore-mcp` in your MCP host configuration:

```json
{
  "mcpServers": {
    "ragcore": {
      "command": "ragcore-mcp",
      "args": ["--url", "http://127.0.0.1:9621"],
      "env": {
        "RAGCORE_API_KEY": "your-api-key"
      }
    }
  }
}
```

Write tools (`ragcore_documents_insert_text`, `ragcore_documents_upload`) are **disabled by default**. Pass `--allow-write` (or set `RAGCORE_MCP_ALLOW_WRITE=true`) to enable them. Destructive operations (`delete`, `clear`) are intentionally never exposed over MCP.

> **Before enabling writes:** `ragcore_documents_upload` takes a path on the machine that runs `ragcore-mcp` and sends that file to the server. With `--allow-write`, the model can therefore upload any file the adapter's user account can read, and the file's content then becomes retrievable through queries. Enable writes only for a host and a server you trust with those files. A relative path is resolved against the adapter's working directory, which the MCP host chooses, so pass absolute paths.

## Tools

All tools delegate directly to `ragcore_cli.RAGCoreClient` and mirror the CLI command surface:

| Tool | Write? | Purpose |
|---|---|---|
| `ragcore_status` | No | Server health, document status counts, and pipeline summary (`full=true` for raw output) |
| `ragcore_pipeline` | No | Indexing pipeline state and optional trailing history messages |
| `ragcore_query` | No | Synthesized answer with references (`mix`, `local`, `global`, `hybrid`, `naive`, `bypass`) |
| `ragcore_retrieve` | No | Raw entities, relationships, chunks, and references via `/query/data` |
| `ragcore_graph_search` | No | Fuzzy-search canonical entity labels |
| `ragcore_graph_subgraph` | No | Fetch a connected subgraph around an entity label |
| `ragcore_documents_list` | No | Paginated document listing with status filters and sorting |
| `ragcore_documents_status` | No | Track ingestion status by `track_id` |
| `ragcore_documents_failed` | No | List failed documents and their error messages |
| `ragcore_documents_types` | No | List file extensions accepted by the server |
| `ragcore_documents_insert_text` | Yes (`--allow-write`) | Enqueue text with a required `file_source` for indexing |
| `ragcore_documents_upload` | Yes (`--allow-write`) | Upload a local file via `POST /documents/upload` |

## Configuration

`ragcore-mcp` uses the same connection settings as the `ragcore` CLI. CLI flags override environment variables.

| CLI Flag | Environment Variable | Default | Description |
|---|---|---|---|
| `--url` | `RAGCORE_URL` | `http://127.0.0.1:9621` | Base URL of `ragcore-server` (supports `API_PREFIX`) |
| `--api-key` | `RAGCORE_API_KEY` | unset | Sent as `X-API-Key` |
| `--timeout` | `RAGCORE_TIMEOUT` | `120` | Upstream HTTP timeout in seconds |
| `--allow-write` / `--no-allow-write` | `RAGCORE_MCP_ALLOW_WRITE` | `false` | Opt in to write tools (`insert_text`, `upload`) |
| `--version` | — | — | Print `ragcore-mcp` version and exit |
