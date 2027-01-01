# Connect an MCP client

[← Documentation](README.md) · [Project home](../README.md)

Choose the transport your client supports. Each route exposes the same tools for a given [permission mode](security.md).

| Host | Streamable HTTP | SSE |
| --- | --- | --- |
| [Local Python](quick-start.md) | `http://127.0.0.1:8000/mcp` | `http://127.0.0.1:8000/sse` |
| [Local Docker](deployment.md) | `http://127.0.0.1:8765/mcp` | `http://127.0.0.1:8765/sse` |
| [HTTPS proxy](network-deployment.md) | `https://brew.example.com/mcp` | `https://brew.example.com/sse` |

## Streamable HTTP with a desktop client

1. Add an MCP server named `Brewfather`. Select **Streamable HTTP** and paste the URL for your setup. Replace the example hostname with your own.
2. If authentication is enabled, use the [bearer token settings](network-deployment.md#client-configuration). Keep your Brewfather API key on the server.
3. Save, reconnect and start a fresh session. Test with `list_inventory_categories`.

<details>
<summary>ChatGPT Desktop with a local Codex host</summary>

In the desktop app, open **Settings → MCP servers → Add server**, select Streamable HTTP and save the connection. Select **Restart** and check `/mcp` in the composer. If the desktop host uses TOML, merge this entry into `~/.codex/config.toml` for a local Docker service.

```toml
[mcp_servers.brewfather]
url = "http://127.0.0.1:8765/mcp"
# Enable only if the server requires a token and the desktop process can read it.
# bearer_token_env_var = "BREWFATHER_MCP_BEARER_TOKEN"
```

The variable name points to a secret in the client process environment. The NAS's `.env` stays on the NAS. A cloud session has its own network access. [OpenAI's MCP setup guide](https://learn.chatgpt.com/docs/extend/mcp)

</details>

## Stdio with a desktop client

[Get the source and configure Brewfather](quick-start.md#configure-brewfather) first.

For stdio, the client manages the server process. Skip both HTTP startup commands. Run `uv sync --locked` once and use this command to launch the server manually if needed.

```bash
uv --directory src run --locked python -m brewfather_mcp.main
```

A quiet terminal is expected while the process waits for MCP messages on standard input. There is no HTTP port in this mode.

For Claude Desktop on macOS, merge the `brewfather` entry into `mcpServers` in `~/Library/Application Support/Claude/claude_desktop_config.json`. Use `command -v uv` and `pwd` from the repository root to find the absolute paths. Keep the final `/src` in the directory argument.

```json
{
  "mcpServers": {
    "brewfather": {
      "command": "/absolute/path/to/uv",
      "args": [
        "--directory",
        "/absolute/path/to/brewfather-mcp/src",
        "run",
        "--locked",
        "python",
        "-m",
        "brewfather_mcp.main"
      ]
    }
  }
}
```

Restart the desktop client after saving. Other stdio clients can use the same executable and arguments.

## Check the connection

With a token configured, follow the [authenticated connection check](network-deployment.md#check-the-connection). The examples below use the default local configuration.

For **Streamable HTTP**, send an initialization request in a second terminal. Use port `8765` for Docker. A browser address bar cannot send this initialization request.

```bash
curl -i http://127.0.0.1:8000/mcp \
  -H 'Content-Type: application/json' \
  -H 'Accept: application/json, text/event-stream' \
  -d '{"jsonrpc":"2.0","id":1,"method":"initialize","params":{"protocolVersion":"2025-11-25","capabilities":{},"clientInfo":{"name":"check","version":"1"}}}'
```

Expect HTTP `200` with `serverInfo` in the response. This handshake opens an isolated session. Your MCP client will establish its own.

For **SSE**, run the command for your setup.

```bash
# Local HTTP
curl -iN http://127.0.0.1:8000/sse

# Docker Compose
curl -iN http://127.0.0.1:8765/sse
```

Expect HTTP `200`, a `text/event-stream` content type and an `event: endpoint` message. The stream stays open until you press **Ctrl+C**. Each connection gets its own session URL. Configure the client with the original `/sse` URL.

To test MCP, ask your client to run `list_inventory_categories`. This returns a static list without contacting Brewfather. To check API access, run `list_hops` with `{"limit": 1}`. This reads inventory without changing it.

---

[Next · Try a conversation →](examples.md) · [All guides](README.md)
