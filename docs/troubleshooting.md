# Troubleshooting

[← Documentation](README.md) · [Project home](../README.md)

## Locate the failure

```mermaid
flowchart TD
    Start["Call list_inventory_categories"] --> Works{"Four categories?"}
    Works -->|No| Transport["Check the transport, port and MCP token"]
    Works -->|Yes| Read["Call list_hops with limit 1"]
    Read --> OK{"Successful response?"}
    OK -->|No| API["Check Brewfather credentials, scopes and quota"]
    OK -->|Yes| Ready["Connection verified"]
    classDef focus fill:#1B202D,color:#C1B75E,stroke:#C1B75E,stroke-width:2px
    class Ready focus
```

A successful read can return an empty list. Start a fresh session if the tool catalog looks outdated. [Test the transport](clients.md#check-the-connection) or [check the authenticated endpoint](network-deployment.md#check-the-connection).

## Common issues

| Symptom | What to check |
| --- | --- |
| Missing credentials at startup | Check both values in the repository's `.env`. Restart the local process or recreate the container. |
| Nothing useful appears when opening `/mcp` in a browser | An address bar sends a GET. Use a client or [send an initialization request](clients.md#check-the-connection). |
| MCP returns 401 before tools appear | Check the [MCP bearer header](network-deployment.md#check-the-connection) and proxy forwarding. The Brewfather key belongs on the server. |
| Brewfather returns 401 or 403 | Verify the API User ID, key and permissions. Locally, exported shell variables take precedence over `.env`. |
| Connection refused or 404 | Match Streamable HTTP with `/mcp` and SSE with `/sse`. Check the port and image version. For Docker, inspect `docker compose ps` and the logs. |
| Tool missing after an update | Update the [published image](deployment.md#use-the-published-image), rebuild from source or restart the local runner. Reconnect the client and check its permission mode. |
| Request budget exhausted | Check the number of recipe IDs, categories, pages and retries. See [request settings](../README.md#optional-cache-and-request-settings) before raising the limit. |
| Historical gravity appears stale | Supply the historical `end_time` with its timezone and check the sensor interval against `max_gap_hours`. |
| Port already in use | Change the local `--port` or the host port in Compose, e.g. `127.0.0.1:8766:8765`. Run `docker compose up -d` after editing Compose and update your client URL. |
| Installation builds `cryptography` from source | Some platforms, including Intel Macs, may need a Rust toolchain, a C compiler and OpenSSL development files. Docker Compose is also supported. |
| An editable install cannot import `brewfather_mcp` | Python can skip hidden `.pth` files on macOS. Use the [source commands](quick-start.md#local-http-with-uv), or `uv run --locked --no-editable brewfather-mcp` from the repository root for stdio. |
| HTTP rejects the Host (421) or Origin (403) | Use the default loopback URL or check the [allowed hosts and origins](network-deployment.md#client-configuration). |
| Desktop client cannot start the process | Check both absolute paths and confirm the directory ends in `/src`. |

> [!CAUTION]
> If a write times out, check the record in Brewfather before repeating it. A second stock adjustment can change the balance twice.

## When reporting an issue

Include your server version, transport, permission mode, client, operating system and a minimal example with invented IDs. Remove tokens, cookies, credentials, private records and SSE session URLs. [Report an issue](https://github.com/bananabrewery/brewfather-mcp/issues).

---

[Connection checks](clients.md#check-the-connection) · [All guides](README.md)
