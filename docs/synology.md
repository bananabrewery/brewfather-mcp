# Synology NAS and authenticated HTTP

[Quick start](../README.md#quick-start) · [Permissions](../README.md#mcp-permissions) · [Connection checks](#check-the-connection)

These settings work on Synology and other Docker or Python hosts. Download the [1.3.0 Compose file](https://github.com/bananabrewery/brewfather-mcp/releases/download/v1.3.0/docker-compose.yaml) and [environment template](https://github.com/bananabrewery/brewfather-mcp/releases/download/v1.3.0/env.example). The Compose file uses `ghcr.io/bananabrewery/brewfather-mcp:1.3.0`. Keep your existing Brewfather credentials and back up the project’s YAML and `.env` before changing anything. Version 1.2.0 does not implement these authentication settings.

## Prepare the project

1. Choose a directory on the NAS for the [Container Manager project](https://kb.synology.com/en-global/DSM/help/ContainerManager/docker_project). For a source build, put this checkout there. For an offline installation, import the Linux image that matches your NAS CPU and use the matching standalone Compose file. Keep the image tag in that file.
2. Keep the existing `.env` next to the Compose file. For a new installation, copy `env.example` (or [`.env.example`](../.env.example) in a checkout) to `.env`, add your Brewfather User ID and API key, and start with `BREWFATHER_MCP_MODE=readonly`.
3. Generate an independent token locally with `openssl rand -hex 32`. Save the output in a password manager and set `BREWFATHER_MCP_BEARER_TOKEN` to that value in `.env`. Store the raw token without a `Bearer ` prefix. Restrict access to this file and avoid putting it in screenshots or logs.
4. Choose one of the network configurations below. Replace example addresses with your own. Set each variable only once. Compose and the application must use the same `.env` file.
5. Update the existing project’s YAML and recreate the container. For a new project, select **Project → Create**, choose the directory and supply the Compose YAML. From the command line, run `docker compose pull` for the published image, then `docker compose up -d --force-recreate`. Skip the pull for an offline import. For a checkout, use `docker compose up -d --build`. Only one project can use the container name and port at a time.

## Recommended setup with HTTPS

Keep the backend on loopback. Configure a reverse proxy on the same NAS with a valid certificate for your hostname. Forward HTTPS requests for `https://brew.example.com` to `http://127.0.0.1:8765`. Preserve the original Host and Authorization headers, HTTP methods, session headers, cookies and paths. Forward `/mcp`, `/sse` and `/messages/`, including the query string. Allow streaming without buffering or a short idle timeout.

Have the proxy overwrite `X-Forwarded-Proto` with `https`. If Docker presents the proxy as a non-loopback peer, set [`FORWARDED_ALLOW_IPS`](https://uvicorn.dev/settings/#http) in `.env` to that trusted proxy address as seen by the container. Avoid `*`. This lets the server recognize HTTPS for redirects and mark [preview cookies as Secure](https://www.rfc-editor.org/rfc/rfc6265#section-4.1.2.5).

```dotenv
BREWFATHER_MCP_BIND_IP=127.0.0.1
BREWFATHER_MCP_ALLOWED_HOSTS=brew.example.com,127.0.0.1:8765
BREWFATHER_MCP_ALLOWED_ORIGINS=https://brew.example.com
```

Add the token from step 3. Connect to `https://brew.example.com/mcp` or `https://brew.example.com/sse`. The client must send the token even when connecting locally. Keep access restricted to trusted devices through the NAS firewall or a VPN.

## Direct IP on a private network

For a NAS with a fixed IPv4 address, use that address as the host binding. This example uses a documentation address. Replace all three occurrences.

```dotenv
BREWFATHER_MCP_BIND_IP=192.0.2.10
BREWFATHER_MCP_ALLOWED_HOSTS=192.0.2.10:8765,localhost,127.0.0.1
BREWFATHER_MCP_ALLOWED_ORIGINS=http://192.0.2.10:8765
```

Add the token from step 3. The Streamable HTTP URL is `http://192.0.2.10:8765/mcp`. The SSE URL ends in `/sse`. **Plain HTTP exposes the token and brewery data in transit.** Use HTTPS or an encrypted tunnel for real credentials. Do not forward port 8765 from the internet. See [RFC 6750, section 5](https://www.rfc-editor.org/rfc/rfc6750#section-5).

## Client configuration

Select a client that supports a static bearer token or custom headers. In a token field, enter the raw secret. In a headers editor, use `Authorization` as the name and `Bearer <your-token>` as the value. Send the header on every HTTP request, including SSE message POSTs and Streamable HTTP session termination. URL parameters cannot authenticate a client. The server does not provide an OAuth login or per-user accounts.

All token holders use the same Brewfather account and the same [permission mode](../README.md#mcp-permissions). To rotate a token, replace it in `.env`, recreate the container and update the clients. Stdio ignores HTTP settings.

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
| Connection refused or timeout | Check the NAS IP, published port, firewall, project directory and container logs. Verify that the project loaded its `.env`. |
| 401 Unauthorized | Send exactly one Authorization header. Check that the proxy forwards it and that the client has the latest token. |
| 421 Invalid Host header | Allow the Host value reaching the container, including the port if specified. |
| 403 Invalid Origin header | Allow the actual client origin, including its scheme and non-default port. |
| SSE opens but calls fail | Forward `/messages/` and its query string. Confirm the client sends the header on POST as well as GET. |
