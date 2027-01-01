# Network deployment on a NAS or server

[← Documentation](README.md) · [Local Docker](deployment.md) · [HTTPS](#recommended-setup-with-https) · [Private network](#direct-ip-on-a-private-network) · [Start the server](#start-the-server) · [Connection checks](#check-the-connection)

Use this guide when an MCP client connects from another device. A NAS, a home server or a virtual machine can run the same HTTP service. Streamable HTTP uses `/mcp` and SSE uses `/sse`. For clients on the same machine, the [default localhost setup](../README.md#quick-start) is sufficient.

## Choose how to run the server

If you are upgrading, back up your Compose file and `.env`. Keep your Brewfather credentials and permission mode. Network authentication requires version 1.3.0 or later.

| Deployment | Preparation |
| --- | --- |
| Docker Compose or a NAS with a Compose interface | Save the [1.3.0 Compose file](https://github.com/bananabrewery/brewfather-mcp/releases/download/v1.3.0/docker-compose.yaml) and [environment template](https://github.com/bananabrewery/brewfather-mcp/releases/download/v1.3.0/env.example) in the same project directory. For a new installation, copy `env.example` to `.env`. |
| Docker from source | Use the repository checkout as your project directory. For a new installation, copy [`.env.example`](../.env.example) to `.env`. |
| Python | Install the [wheel](https://github.com/bananabrewery/brewfather-mcp/releases/tag/v1.3.0) or [set up a source checkout](quick-start.md). Configure the variables below in the service environment or the checkout's `.env`. |

The published Compose file uses `ghcr.io/bananabrewery/brewfather-mcp:1.3.0` for Linux AMD64 and ARM64. For an offline installation, import the image for the host's CPU and keep its tag consistent with the Compose file.

## Configure credentials and network access

1. For a new installation, [set the Brewfather User ID and API key](quick-start.md#configure-brewfather). Start with `BREWFATHER_MCP_MODE=readonly`.
2. Generate a separate token with `openssl rand -hex 32`. Save it in a password manager and set `BREWFATHER_MCP_BEARER_TOKEN` to the raw value without the `Bearer ` prefix. Keep `.env` private and avoid putting credentials in screenshots or logs.
3. Choose **one** of the two configurations below. Replace the example hostname or IP address with your own and set each variable only once. Both examples use port `8765`. For Compose, keep `.env` next to the YAML file so Compose and the service use the same settings.

## Recommended setup with HTTPS

```mermaid
flowchart TD
    Client["Trusted MCP client"] -->|"HTTPS · Bearer token"| Proxy["Reverse proxy · brew.example.com"]
    subgraph Host["NAS or server"]
        Proxy -->|"HTTP · 127.0.0.1:8765"| MCP["Brewfather MCP"]
    end
    MCP -->|"HTTPS · Brewfather API credentials"| API["Brewfather API"]
    classDef focus fill:#1B202D,color:#C1B75E,stroke:#C1B75E,stroke-width:2px
    class MCP focus
```

The reverse proxy terminates TLS. Only the proxy needs to reach the backend port. [How authentication works](security.md#keep-the-credentials-separate)

This example runs the reverse proxy directly on the same host as the MCP service. Keep the service on loopback and configure a valid certificate for your hostname. Forward requests from `https://brew.example.com` to `http://127.0.0.1:8765`. If the proxy runs in a separate container, use the backend address reachable from the proxy's network. Inside a container, `127.0.0.1` refers to that container.

Preserve the original Host and Authorization headers, HTTP methods, session headers, cookies and paths. Forward `/mcp`, `/sse` and `/messages/`, including the query string. Allow streaming without buffering or a short idle timeout.

Have the proxy overwrite `X-Forwarded-Proto` with `https`. If the proxy connects from a non-loopback address, set [`FORWARDED_ALLOW_IPS`](https://uvicorn.dev/settings/#http) in the service environment to the trusted proxy address as seen by the MCP server. Avoid `*`. This lets the server recognize HTTPS for redirects and mark [preview cookies as Secure](https://www.rfc-editor.org/rfc/rfc6265#section-4.1.2.5).

```dotenv
BREWFATHER_MCP_BIND_IP=127.0.0.1
BREWFATHER_MCP_ALLOWED_HOSTS=brew.example.com,127.0.0.1:8765
BREWFATHER_MCP_ALLOWED_ORIGINS=https://brew.example.com
```

Connect to `https://brew.example.com/mcp` or `https://brew.example.com/sse`. The client must send the token even when connecting locally. Restrict access to trusted devices through a firewall or VPN.

## Direct IP on a private network

> [!WARNING]
> Plain HTTP exposes the bearer token and brewery data to anyone able to observe the connection. Use an encrypted tunnel or VPN for this configuration. Keep port `8765` off the public internet. See [RFC 6750, section 5](https://www.rfc-editor.org/rfc/rfc6750#section-5).

For direct access over a VPN or encrypted tunnel, bind to the server's private IPv4 address. Replace all three occurrences of the example address `192.0.2.10`.

```dotenv
BREWFATHER_MCP_BIND_IP=192.0.2.10
BREWFATHER_MCP_ALLOWED_HOSTS=192.0.2.10:8765,localhost,127.0.0.1
BREWFATHER_MCP_ALLOWED_ORIGINS=http://192.0.2.10:8765
```

The Streamable HTTP URL is `http://192.0.2.10:8765/mcp`. The SSE URL ends in `/sse`.

## Start the server

Choose the option that matches your installation. Run commands from the project directory.

| Deployment | Start or update |
| --- | --- |
| Published Docker image | Run `docker compose pull`, then `docker compose up -d --force-recreate`. Skip the pull for an offline import. |
| NAS or web interface for Compose | Create or update the project with the YAML file, ensure it loads the project's `.env` for variable substitution and container settings, then redeploy. |
| Docker from source | Run `docker compose up -d --build`. |
| Installed Python package | Run `brewfather-mcp-http --port 8765`. |
| Python from source | Run `uv run --locked python src/http_runner.py --port 8765`. |

The Python commands select port `8765` to match the examples. The default Python port is `8000`. After changing settings, recreate the container or restart the Python process.

## Client configuration

Select a client that supports a static bearer token or custom headers. In a token field, enter the raw secret. In a headers editor, use `Authorization` as the name and `Bearer <your-token>` as the value. Send the header on every HTTP request, including SSE message POSTs and Streamable HTTP session termination. URL parameters cannot authenticate a client. The server does not provide an OAuth login or per-user accounts.

All token holders use the same Brewfather account and the same [permission mode](../README.md#mcp-permissions). To rotate a token, replace it in the server configuration, recreate the container or restart the Python process, then update the clients. Stdio ignores HTTP settings.

| Setting | Behavior |
| --- | --- |
| `BREWFATHER_MCP_BIND_IP` | Defaults to `127.0.0.1`. Selects the host interface for Compose. For Python, an explicit `--host` takes precedence. |
| `BREWFATHER_MCP_ALLOWED_HOSTS` | Comma-separated Host values. A bare name or IP allows any port. Include the port to restrict it. Use brackets around IPv6 hosts. The default allows loopback and the configured concrete non-loopback IP. With a wildcard listener, explicitly list the hostnames clients will use. |
| `BREWFATHER_MCP_ALLOWED_ORIGINS` | Comma-separated exact HTTP(S) origins without paths or trailing slashes. Defaults to HTTP loopback origins. Requests without Origin are supported. Add the client's actual origin when it sends one. This setting does not enable CORS. |
| `BREWFATHER_MCP_BEARER_TOKEN` | Required for any non-loopback binding, host or origin. When configured it also protects loopback. Use at least 32 characters from the bearer token alphabet and a secret distinct from the Brewfather key. |

Explicit lists replace the defaults. Wildcard entries are rejected. The Compose file passes the resolved binding to the process as `BREWFATHER_MCP_PUBLISHED_IP` because Docker listens on `0.0.0.0` inside the container. Leave this internal value under Compose control. Do not change only the port mapping. A standalone `--host 0.0.0.0` requires authentication.

## Check the connection

A browser address bar cannot send a normal MCP initialization. A request without a token to a protected endpoint should return HTTP 401. For an authenticated test, run the following in Bash with your HTTPS hostname. The token stays out of the command history and curl arguments.

```bash
read -rsp 'MCP token: ' MCP_TOKEN
echo
printf 'Authorization: Bearer %s\n' "$MCP_TOKEN" | curl -sS -H @- \
  -H 'Content-Type: application/json' -H 'Accept: application/json, text/event-stream' \
  -d '{"jsonrpc":"2.0","id":1,"method":"initialize","params":{"protocolVersion":"2025-11-25","capabilities":{},"clientInfo":{"name":"check","version":"1"}}}' \
  https://brew.example.com/mcp
unset MCP_TOKEN
```

Expect `serverInfo` with version `1.3.0`. You can also ask your client to run `list_inventory_categories` without contacting Brewfather.

| Symptom | Check |
| --- | --- |
| Connection refused or timeout | Check the server address, port, firewall and service logs. Verify that the service loaded the expected environment variables. |
| 401 Unauthorized | Send exactly one Authorization header. Check that the proxy forwards it and that the client has the latest token. |
| 421 Invalid Host header | Allow the Host value reaching the server, including the port if specified. |
| 403 Invalid Origin header | Allow the actual client origin, including its scheme and non-default port. |
| SSE opens but calls fail | Forward `/messages/` and its query string. Confirm the client sends the header on POST as well as GET. |

---

[Connect a client →](clients.md) · [Troubleshooting](troubleshooting.md)
