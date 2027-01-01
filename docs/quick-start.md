# Quick start with Python

[← Documentation](README.md) · [Project home](../README.md)

Run this setup on the computer that will host the server. Prefer a container? [Start with Docker Compose](deployment.md). Connecting over a network? Use the [NAS and server guide](network-deployment.md).

## Get the source

Install [uv](https://docs.astral.sh/uv/), then run these commands.

```bash
git clone https://github.com/bananabrewery/brewfather-mcp.git
cd brewfather-mcp
```

## Configure Brewfather

Complete these steps once for local HTTP, Docker Compose or stdio.

1. Follow Brewfather’s [Create API Keys guide](https://docs.brewfather.app/api#create-api-keys) to get your User ID and API Key. Choose read-only permissions if you only plan to query data.
2. In your setup directory, copy [`.env.example`](../.env.example) to `.env`. The `-n` flag preserves an existing `.env`.

   ```bash
   cp -n .env.example .env
   ```

3. Open `.env` in your editor, fill in the credentials and choose a permission mode. Keep real credentials out of `.env.example`.

   ```dotenv
   BREWFATHER_API_USER_ID=your-api-user-id
   BREWFATHER_API_KEY=your-api-key
   BREWFATHER_MCP_MODE=readonly
   ```

This example starts with read access. The supplied `.env.example` and the server default to `readwrite`, so **change the mode to `readonly`** if you only want analysis. Keep `.env` private. Local Python processes load it at startup. Compose passes its values into the container at creation time. The image does not contain your credentials.

> **HTTP defaults to localhost.** Set `BREWFATHER_MCP_BEARER_TOKEN` to require authentication on every HTTP request. Non-loopback bindings, hosts or origins require a token. For network access, follow the [HTTPS setup instructions](network-deployment.md#recommended-setup-with-https). All clients share the configured Brewfather account.

## Choose a transport

| Choose | When to use it | Next step |
| --- | --- | --- |
| Streamable HTTP | Your client accepts a server URL. | [Run the server](#local-http-with-uv) and select `/mcp`. |
| SSE | Your client requires the older transport. | [Run the same server](#local-http-with-uv) and select `/sse`. |
| stdio | Your client starts local processes. | [Configure the command](clients.md#stdio-with-a-desktop-client) and skip the HTTP step. |

## Local HTTP with uv

Use uv 0.14.0 to match CI. The project selects Python 3.13 via `.python-version`. uv manages the virtual environment in `.venv` and installs the dependencies pinned in `uv.lock`. No manual activation is needed.

```bash
uv sync --locked
uv run --locked python src/http_runner.py --host 127.0.0.1 --port 8000
```

Leave this terminal open. Choose **Streamable HTTP** at `http://127.0.0.1:8000/mcp` or **SSE** at `http://127.0.0.1:8000/sse`. [Check the connection](clients.md#check-the-connection) from another terminal.

If you installed the [1.3.0 wheel](https://github.com/bananabrewery/brewfather-mcp/releases/tag/v1.3.0), set the Brewfather environment variables and run `brewfather-mcp-http` for the same HTTP service. The `brewfather-mcp` command still uses stdio.

Disconnect the client and press **Ctrl+C** to stop. The runner listens on loopback by default and gives open connections five seconds to finish on shutdown. Restart the server after changing the code or `.env`.

## First conversation

> Show my first three recipes in alphabetical order. Include their IDs and leave my recipes unchanged.

The client should call `list_recipes` with `limit` set to 3 and `order_by` set to `name` in ascending order. You need `recipes.read`. An empty library produces no matches.

**Switching from the original server?** Keep the two checkouts separate. Point your client at this checkout or its HTTP address and disable the old entry to avoid duplicate tool names. You can reuse the same API environment variable names. Start with `readonly`, reconnect and [check the connection](clients.md#check-the-connection).

---

[Next · Connect a client →](clients.md) · [All guides](README.md)
