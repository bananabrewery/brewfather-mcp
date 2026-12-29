# Phase 9 review

This historical review predates the [current tools and roadmap](phase-10.md). It was conducted on 2026-12-29 against commit `feaa894` and the [Brewfather v2 API](https://docs.brewfather.app/api), including the [response types](https://docs.brewfather.app/api/types) and [enumerations](https://docs.brewfather.app/api/enums). The review used synthetic data. No production API calls, live edits or deployments were needed.

## API coverage

All 32 documented method and path combinations have a client implementation and an MCP entry point. The MCP adds four stock shortcuts, two inventory helpers and a sensor summary. The prompt is separate from the 39 tools. The [README](../README.md#mcp-reference) maps tool names to inputs.

| Resource | GET | POST | PATCH | DELETE |
| --- | --- | --- | --- | --- |
| Batches | List, detail, tracker, readings, latest reading | — | Status and measured values | One ID |
| Recipes | List and detail | Create or copy | Top-level changes and ingredient lists | One ID |
| Inventory | List and detail for each of four categories | Create in each category | Fields, absolute stock or adjustment | One ID per category |
| Total | 15 | 5 | 6 | 6 |

## Findings and changes

| Priority | Observed behavior | Change and regression coverage |
| --- | --- | --- |
| High | FastMCP converted the string `"null"` into a cleared measurement, accepted `"yes"` for list replacement and discarded unknown top-level arguments alongside valid changes. | Check write arguments before SDK conversion. The MCP session test verifies zero HTTP calls on malformed inputs and the exact PATCH for explicit null. |
| High | A slow deletion preview could overwrite the token for a newer preview. | Only the latest preview request can issue a token. The concurrency test finishes two previews in reverse order and confirms the intended record. |
| High | The HTTP runner defaulted to all interfaces. The old SDK lacked the current loopback defaults. Logging could retain URLs, record IDs, session identifiers and validation details. | Use loopback by default, keep SDK Host and Origin checks in Docker, disable access logs and omit raw validation inputs from tool errors. Remove the shared application log. |
| High | The old lock produced 20 advisory matches in nine dependencies. A package match alone does not establish that the affected feature was reachable. | Upgrade the lock, retain MCP 1.x and its original text output contract, and run an advisory check in CI. The new lock produced zero known advisories across 41 dependencies at review time. |
| High | Unexpected 2xx responses could be reported as successful updates. Some detail routes accepted empty or malformed IDs. | Check the documented creation and update responses. Use the same ID validation across reads, writes and deletes. Ambiguous writes require verification in Brewfather. |
| Medium | A repeated page could silently satisfy the requested limit. Boolean false also matched the zero-stock filter. | Validate every returned ID, including the final page. Exclude booleans and missing stock from zero results. |
| Medium | Sparse ingredient entries, cleared ingredient arrays and fractional boil times could break a complete recipe. Partial style metadata could disappear. | Accept these shapes in display models. Render missing values without inventing quantities. Test all six list/detail pairs through real MCP sessions with simulated HTTP. |
| Medium | Trends could compare readings from different devices. A missing last reading appeared as an HTTP error. Empty tracker stages could show step 1 of 0. | Suppress mixed-source trends, handle the documented last-reading 404 and guard out-of-range tracker positions. |
| Medium | Debug mode treated `0` as enabled, overwrote pages and performed disk I/O in the event loop. The analysis script assumed nonempty arrays and inspected only the first inventory row. | Require an explicit truthy flag, use private per-response files off the event loop and aggregate keys from all rows. A failed capture leaves the API result usable. |
| Medium | Six tests depended on local response files. The runners had no statement coverage, the packaged entry point was skipped, and Docker CI only checked help text. | Use synthetic records, build a wheel, test stdio and exercise discovery and a static tool over SSE in an isolated container. CI checks the lock, Ruff, coverage, Compose and dependency advisories. |

## Performance

The inventory summary starts one task per category and still requests each category's pages in order. With 100 matching rows per category it makes eight requests, two pages of 50 per category. A local comparison used seven repetitions with one simulated 50 ms wait per category and empty responses. Median elapsed time was 204.5 ms sequentially and 53.0 ms concurrently. Production latency depends on the network and API. The regression test uses a synchronization barrier instead of asserting wall-clock timing.

## Verification and limits

The baseline had 170 passing tests, six skipped and 89% statement coverage. The final clean checkout passed 208 tests with no skips and 96.48% combined statement and branch coverage. The phase 9 CI threshold was 95% combined coverage. See [verification commands](../README.md#verification). The workflow was checked locally with actionlint. The review did not verify GitHub-hosted execution or Dependabot updates.

- **Access control.** The SSE service has no client authentication. Use only a trusted local machine, keep the Compose loopback binding and prefer a dedicated key with the minimum scopes. Require manual approval for deletion in the client. A confirmation token proves session continuity. Human consent depends on the client.
- **Concurrent edits.** Recipe appends serialize within one process. A separate process or the Brewfather app can change data between a read and a write. The same gap exists between deletion recheck and DELETE. Avoid simultaneous edits and verify uncertain outcomes before repeating writes.
- **Quotas and memory.** The rolling counter is process-local. Concurrent inventory calls may already be in flight when the first 429 arrives. Separate processes using one key share Brewfather's allowance. Zero-stock filtering may scan many pages. Batch history is downloaded in full even with a small limit.
- **Compatibility.** The write guard uses the MCP 1.x tool manager. Recheck it on SDK upgrades. Extra fields inside recipe and inventory payloads remain extensible. Brewfather may ignore unsupported nested fields. Check important edits with a subsequent read.
- **Scope.** Tests cover the documented contract with simulated HTTP. They cannot establish production account permissions, undocumented response shapes or current device behavior. A live read-only check can use the procedure in the [README](../README.md#check-the-connection).
