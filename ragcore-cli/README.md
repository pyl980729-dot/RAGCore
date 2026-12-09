# ragcore-cli

`ragcore-cli` is the REST client (`ragcore_cli`) and the `ragcore` command for a running RAGCore server. It depends only on `aiohttp`, so it installs without the RAGCore server stack:

```bash
pip install ragcore-cli

export RAGCORE_URL="http://127.0.0.1:9621"
export RAGCORE_API_KEY="your-api-key"
ragcore status
ragcore query "How does RAGCore build the knowledge graph?" --mode mix
```

Every command prints one JSON document on stdout. `ragcore` depends on this package, so a server installation already has the `ragcore` command. Both are released together with the same version number.

Full documentation: docs/ClientCLI.md. For shell-less MCP hosts (such as Claude Desktop), install the optional stdio adapter with `pip install 'ragcore-cli[mcp]'` (see docs/MCPServer.md).
