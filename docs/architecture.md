# Architecture and operational limits

[← Documentation](README.md) · [Setup](../README.md#quick-start) · [API coverage](#api-coverage) · [Permissions](#permissions-and-privacy) · [HTTP limits](#http-limits) · [Write safeguards](#write-safeguards)

The server runs on your computer, NAS or server. Your client chooses which tools to call. The API key stays with the server.

```mermaid
flowchart TD
    Client["MCP client"] -->|stdio| MCP["Brewfather MCP"]
    Client -->|"Streamable HTTP · /mcp or SSE · /sse"| Policy["Bearer, Host and Origin checks"]
    Policy --> MCP
    MCP --> Local["Local prompts and calculations"]
    MCP --> Reads["API client and read cache"]
    Reads -->|HTTPS| API["Brewfather API"]
    classDef focus fill:#1B202D,color:#C1B75E,stroke:#C1B75E,stroke-width:2px
    class MCP focus
```

## What happens during a tool call

1. An MCP client starts the [stdio process](../src/brewfather_mcp/main.py) or connects to the [HTTP runner](../src/brewfather_mcp/http_runner.py) over Streamable HTTP (`/mcp`) or SSE (`/sse`). All transports use the same [`MCPServer` instance](../src/brewfather_mcp/server.py).
2. The server registers tools for the configured mode, checks argument names and validates inputs. Each call gets its own request budget.
3. The [API client](../src/brewfather_mcp/api.py) chooses the fields and pages to request. The [transport](../src/brewfather_mcp/transport.py) checks HTTP permissions and limits, reuses connections within the session and sends requests to Brewfather over HTTPS.
4. Pydantic models validate responses. Planning, recipe analysis, fermentation and history run locally. Thirteen read tools return structured data alongside JSON text. The [reference](tools.md) covers the text and JSON alternatives.

[Prompts](tools.md#brewing-assistant-prompts) render locally. The MCP client decides which tools to invoke and what context to send to its model provider. A prompt alone makes no Brewfather requests. Treat ingredient names and notes as data, and review the client's privacy settings before sharing brewery records.

<details>
<summary>Follow a shopping list from question to answer</summary>

```mermaid
sequenceDiagram
    actor Brewer
    participant Client as MCP client
    participant Server as Brewfather MCP
    participant API as Brewfather API
    Brewer->>Client: What should I buy for three batches?
    Client->>Server: generate_shopping_list with three recipe IDs
    Server->>Server: Validate arguments and check cached reads
    opt Recipe or inventory data needed
        Server->>API: Fetch required records over HTTPS
        API-->>Server: Recipes and stock
    end
    Server->>Server: Match lots and count shared stock once
    Server-->>Client: Shortages and items to review
    Client-->>Brewer: Shopping list
```

[See the three-batch example](examples.md#buy-for-three-brews-in-one-trip)

</details>

## SDK and session lifetime

The server uses the [MCP Python SDK 2.x](https://github.com/modelcontextprotocol/python-sdk/blob/v2.4.1/docs/migration.md). Python code uses snake_case attributes. Clients still receive the MCP wire fields `inputSchema`, `outputSchema`, `structuredContent` and `isError`. The SDK omits generated schema titles, so identify tools and arguments by name.

The HTTP runner starts the SDK’s Streamable HTTP session manager once and serves the SSE routes on the same port. Each stdio process and SSE connection has its own lifespan. Streamable HTTP requests share one outbound HTTP pool. Each tool call binds that pool explicitly because the ASGI request tasks may run outside the startup task’s context. Each call retains its own request budget. The [HTTP deletion registry](../src/brewfather_mcp/http_sessions.py) isolates pending previews in `full` mode.

- Clients using `initialize` must keep the SDK-issued `Mcp-Session-Id`. The SDK validates it before tool dispatch.
- With protocol revision `2026-07-28`, each request is independent. A deletion preview sets a random, five-minute `HttpOnly`, `SameSite=Strict` cookie scoped to `/mcp`. On HTTPS the cookie also carries the `Secure` flag. Confirmation requires both the original cookie and the single-use token. Clients that discard cookies can use SSE or stdio for deletion. Other tools need no cookies.
- The registry retains at most 128 clients and evicts expired entries on access. The five-minute confirmation window starts after the preview read. Eviction cancels a confirmation still waiting for its recheck. Losing a session, cookie or registry entry requires a new preview. Closing a TCP socket alone does not end an HTTP session.

The server checks raw arguments before SDK conversion. It reports validation locations, HTTP status codes and [known application errors](../src/brewfather_mcp/errors.py) without passing through upstream exception messages. Invalid prompt arguments return `-32602` without logging their values. Keep private data out of application error messages.

The version in `serverInfo.version` identifies the application. Installed packages read it from distribution metadata and the source-only container reads `pyproject.toml`. To check the SDK version separately, run `uv run --locked python -c "from importlib.metadata import version; print(version('mcp'))"`.

## API coverage

The server implements 32 method and path combinations from the [Brewfather v2 API](https://docs.brewfather.app/api). Multiple MCP tools can use the same endpoint. For example, planning uses recipe and inventory reads. Calculating a shopping list does not reserve stock.

| Resource | GET | POST | PATCH | DELETE |
| --- | --- | --- | --- | --- |
| Batches | List, detail, tracker, readings, latest reading | — | Status and measured values | One ID |
| Recipes | List and detail | Create or copy | Top-level changes and ingredient lists | One ID |
| Inventory | List and detail for each of four categories | Create in each category | Fields, absolute stock or adjustment | One ID per category |
| Total | 15 | 5 | 6 | 6 |

The [query models](../src/brewfather_mcp/queries.py) encode cursor, field and sort parameters together. A page contains up to 50 records. The client checks every ID for duplicates, including on the last page. A scan that needs every record requests another page after each full page. Zero-stock filtering happens locally. The [tool reference](tools.md#filtering-and-pagination) explains limits and continuation.

## Permissions and privacy

- The [local mode](../README.md#mcp-permissions) controls both the tool catalog and the HTTP methods the transport accepts. All 31 read tools advertise `readOnlyHint=true` and `destructiveHint=false`. These hints help clients display tools. The server independently enforces the local mode and Brewfather checks the API key scopes. Every client of the same process uses the same credentials.
- [HTTP access](network-deployment.md) defaults to loopback. The [HTTP policy](../src/brewfather_mcp/http_security.py) requires a static bearer token for non-loopback bindings, hosts or origins. The outer ASGI middleware verifies one Authorization header before dispatch, strips it before passing the request to MCP and returns a Bearer challenge for invalid credentials. The SDK Host and Origin checks run before routing, redirects and request body processing. Both transports also retain their own SDK checks. [Docker Compose](../docker-compose.yaml) uses the same resolved address for port publishing and policy enforcement. The container runs without root privileges or Linux capabilities.
- The HTTP runner disables access logs and filters session messages and exception details from the SDK transport logs. Tool validation errors omit raw inputs. [Debug capture](../CONTRIBUTING.md#local-response-capture) can store private responses on disk. Keep it off during routine use.
- State lives in memory. Restarting clears the cache, rate counters and pending confirmations. The upstream allowance still applies to the API key.

## HTTP limits

The server tracks a rolling [500 requests per hour](https://docs.brewfather.app/api#rate-limit) per running MCP process. Other processes sharing a key consume the same upstream allowance. On HTTP 429 the server honors `Retry-After` across sessions (60 seconds if missing or invalid). It retries a GET once for waits of up to five seconds. Longer waits are reported to the client. Writes are never automatically retried.

A single tool call has a [separate request budget](../README.md#optional-cache-and-request-settings). If it runs out, the tool reports an error instead of returning a truncated result. Reduce `limit`, use `start_after`, choose filters handled by Brewfather or increase the budget. A zero-stock search can scan many pages even with a small limit.

Identical reads share work while in progress, even with a zero cache lifetime. Only complete, validated results are stored. Cache hits and callers waiting on the same request consume no additional HTTP allowance. Sessions using one server share its in-memory cache, with at most 128 entries and 8 MiB of cache keys and JSON payloads combined. A write attempt or a 401/403 response invalidates stored reads.

Sensor readings, tracker data, deletion previews and rechecks, and source reads for copying or appending always go to Brewfather. Local debug capture also bypasses the cache.

### Cache and concurrency

```mermaid
flowchart TD
    Read["Read request"] --> Eligible{"Cache eligible?"}
    Eligible -->|No| Live["Fetch live data"]
    Eligible -->|Yes| Hit{"Fresh result?"}
    Hit -->|Yes| Copy["Return a private copy"]
    Hit -->|No| Busy{"Identical read in progress?"}
    Busy -->|Yes| Wait["Wait for its result"]
    Busy -->|No| Fetch["Fetch and validate all pages"]
    Fetch -->|Successful and cache enabled| Store["Store within cache limits"]
    Event["Write attempt or 401 / 403"] --> Clear["Invalidate cached reads"]
    classDef focus fill:#1B202D,color:#C1B75E,stroke:#C1B75E,stroke-width:2px
    class Hit focus
    classDef caution fill:#B5303B,color:#FFFFFF,stroke:#B5303B
    class Clear caution
```

- `BrewfatherClient` separates ordinary reads from live sensors and pre-write snapshots. List keys distinguish resource, response model, pagination, sorting, field projection and local zero-stock filtering. Results are published only after the entire scan and validation succeed. Detail records with a conflicting ID are rejected.
- [`ReadCache`](../src/brewfather_mcp/cache.py) keeps immutable JSON per client, using a monotonic clock and least-recently-used eviction. Each caller parses a private result. The byte limit includes UTF-8 keys and stored payloads. In-flight data and Python object overhead are additional. Expired entries cannot be served and are removed on lookup, eviction or invalidation.
- Concurrent callers share the first caller's read. A cancelled waiter leaves the owner running. If the owner is cancelled or runs out of its tool budget, a waiter can take over using its own session. Other failures reach waiting callers without being cached.
- `BrewfatherTransport` counts actual HTTP attempts. Child tasks share a per-call counter. Separate tool invocations have independent budgets and share the rolling hourly allowance. Only the caller that sends the request spends its budget. Direct Python integrations can use `with client.transport.tool_call():` to establish the same scope.
- Writes detach outstanding reads and clear the whole cache before dispatch and again on completion, including timeouts. Readers already in progress may still receive older data, but cannot repopulate the cache after invalidation. Observed 401 and 403 responses clear the cache as well.
- External changes and key revocation do not send invalidation events to this process. Until a fresh request detects a change or an entry expires, cached data can still be returned. Keep the service local. A zero lifetime disables stored reuse. See [configuration](../README.md#optional-cache-and-request-settings).

## Write safeguards

- [Write schemas](../src/brewfather_mcp/writes.py) omit protected metadata and enforce known field types. Explicit JSON `null` clears a batch measurement. Omitting it preserves the value. The string `"null"` is rejected for these arguments.
- Recipe appends fetch the current lists and preserve existing entries. Within one server process, edits and confirmed deletions of the same record share a lock. Other records can be edited concurrently. A separate process or the Brewfather app can still change a record between a read and a write. Brewfather can ignore unsupported nested fields, so verify important edits with a fresh read.
- [Deletion](../src/brewfather_mcp/deletions.py) binds one preview to one session, resource and SHA-256 digest of the canonical JSON record. The pending confirmation stores only the digest for comparison, so its size is independent of the recipe or batch contents. A newer preview supersedes the older one. Confirmation consumes the token before the recheck. An expired token or a changed record stops the operation. The check and the DELETE are separate requests, and a DELETE already sent cannot be recalled.
- A token establishes session continuity. The MCP client must obtain the user's approval. Follow the [confirmation workflow](tools.md#deleting-a-record).
- Timeouts and unexpected success responses can leave the outcome uncertain. Check the record in Brewfather before repeating any write, especially an append, a creation or a signed stock change.

---

[See performance measurements →](performance.md) · [Permissions](security.md)
