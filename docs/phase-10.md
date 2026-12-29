# Phase 10.1 and 10.7 review

The scope is the read and calculation infrastructure for future tools, plus verification of this delivery. The 39 existing tool names, permission modes and response formats remain in place. No new API key, external service or database is required.

## Read and write behavior

- `BrewfatherClient` separates ordinary reads from live sensors and pre-write snapshots. List keys distinguish resource, response model, pagination, sorting, field projection and local zero-stock filtering. Results are published only after the entire scan and validation succeed. Detail records with a conflicting ID are rejected.
- `ReadCache` keeps immutable JSON per client, using a monotonic clock and least-recently-used eviction. Each caller parses a private result. The byte limit covers stored payloads. In-flight data and Python object overhead are additional. Expired entries cannot be served and are removed on lookup, eviction or invalidation.
- Concurrent callers share the first caller's read. A cancelled waiter leaves the owner running. If the owner is cancelled or runs out of its tool budget, a waiter can take over using its own session. Other failures reach waiting callers without being cached.
- `BrewfatherTransport` counts actual HTTP attempts. Child tasks share a per-call counter. Separate tool invocations have independent budgets and share the rolling hourly allowance. The caller that sends a request pays for it. Direct Python integrations can use `with client.transport.tool_call():` to establish the same scope.
- Writes detach outstanding reads and clear the whole cache before dispatch and again on completion, including timeouts. Readers already in progress may still receive older data, but cannot repopulate the cache after invalidation. Observed 401 and 403 responses clear the cache as well.
- External changes and key revocation do not send invalidation events to this process. Until a fresh request detects a change or an entry expires, cached data can still be returned. Keep the service local. A zero lifetime disables stored reuse. See [configuration](../README.md#optional-cache-and-request-settings).

## Ingredient matching

`IngredientIndex` works on a supplied inventory snapshot. It accepts raw [Brewfather records](https://docs.brewfather.app/api/types) or typed models. Build it once and reuse it across recipes. Supply all relevant pages and include identifying fields such as `supplier`, `origin`, `year`, `laboratory`, `productId`, `form` and `unit`. An incomplete snapshot limits what the index can identify.

```python
from brewfather_mcp.ingredients import IngredientIndex
from brewfather_mcp.types import InventoryCategory

index = IngredientIndex({
    InventoryCategory.MISCS: [
        {"_id": "salt", "name": "Salt", "unit": "g", "inventory": 2}
    ]
})
match = index.match(InventoryCategory.MISCS, {"name": "Salt", "unit": "mg", "amount": 1200})
print(match.model_dump_json())
```

Here the required quantity is 1.2 g and the available stock is 2 g. Decimal quantities serialize as strings. `match_recipe(recipe)` returns one result per addition, retaining repeated additions. Totals, allocation across lots, shopping lists and stock updates are outside this phase.

| Status | Meaning |
| --- | --- |
| `id` | The supplied ID, normalized name and known identifying attributes agree within one category. |
| `name` | An addition without an ID has one compatible name candidate. |
| `ambiguous` | Multiple candidates remain. No lot is selected. |
| `conflict` | Explicit ID or known attributes conflict with the inventory. No silent relinking occurs. |
| `missing` | No candidate appears in the supplied category. |

Name comparison normalizes Unicode, case and whitespace. Punctuation and accents remain significant. Only attributes supplied on both sides can rule out a candidate. An ID or name match alone does not establish sufficient stock. Missing inventory stays unknown, zero and negative balances remain distinct, and missing quantities or incompatible units leave `required` unset with an explicit `issue`.

Fermentables use kg and hops use g. Yeasts and miscellaneous ingredients use their configured units. `convert_amount` supports mg, g, kg, oz and lb by mass, and ml and l by volume. Mass factors follow [NIST conversion tables](https://nvlpubs.nist.gov/nistpubs/Legacy/SP/nistspecialpublication1020-1.pdf#page=17). Packages, items, drops, billion cells and measures without a specified volume convention compare only to the same unit. The code never assumes density, package size or an imperial versus US convention.

## Reproducing the measurements

Run `PYTHONPATH=src uv run --locked python scripts/benchmark_phase10.py` from the repository root. The script uses dummy credentials, mocked HTTP and an in-memory inventory. CI checks request counts and match identities. Timings are informational.

| Workload | Local observation |
| --- | --- |
| Seven summaries of four categories with 100 items each, 50 items per page and 20 ms simulated latency per request | 56 requests with storage disabled, 8 with a 30-second lifetime |
| Median of the six repeated summaries | 49.64 ms without storage, 1.33 ms with cached results |
| 1,000 exact-name matches against a prebuilt 1,000-item index, median of seven runs | 13.92 ms |

The measurements cover summary data retrieval and formatting per category, excluding MCP network transport. They do not predict production latency. Matching uses category and ID or name indexes. More same-name lots increase work for that name.

## Verification results

A clean local checkout passed 274 tests with no skips and 96.86% combined statement and branch coverage. The cache, unit conversion and ingredient index modules each reached 100% in this suite. Ruff, wheel construction, Compose validation, actionlint and the isolated SSE container check passed. The dependency audit found no known advisories across 41 dependencies. GitHub-hosted CI still requires a push.

See [verification commands](../README.md#verification) for the full suite. Tests include parallel readers, cancellation, overlapping writes, ambiguous responses, permission failures, budget isolation, real MCP sessions, malformed records and ambiguous ingredients. Use [the phase 9 review](phase-9.md) for deployment limits, concurrent edits and the upstream API coverage.
