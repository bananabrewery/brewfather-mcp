# Phase 10

The [MCP reference](../README.md#mcp-reference) lists the current 52 tools. Of these, 31 are available in read-only mode, 15 more allow changes and 6 require a separate deletion preview and confirmation. The server also provides [five prompts](#brewing-assistant-prompts). The [phase 9 review](phase-9.md) records the earlier API audit.

| Phase | Scope | Status |
| --- | --- | --- |
| 10.1 | Ingredient matching and unit conversion | Implemented |
| 10.2 | [Inventory planning and reports](../README.md#planning-and-inventory-reports) | Implemented |
| 10.3 | [Recipe analysis](#recipe-analysis) | Implemented |
| 10.4 | [Fermentation analysis](#fermentation-analysis) | Implemented |
| 10.5 | [Brewing history and performance statistics](#brewing-history) | Implemented |
| 10.6 | [Brewing assistant prompts and recommendations](#brewing-assistant-prompts) | Implemented |
| 10.7 | Read caching and request budgets | Implemented |

## Consolidation review

This review started from `e1139f7` with 400 passing tests. The review preserved the existing tool names and permission modes. Phases 10.5 and 10.6 subsequently added two read tools and four prompts. No new dependency, credential, service or database is required. Existing clients should send the documented argument names. In particular, a misspelled read filter now fails before any HTTP request.

| Area | Behavior covered by regression tests |
| --- | --- |
| Deletion | A newer preview in the same session cancels an earlier confirmation waiting on its second GET. This does not cancel a DELETE already sent. |
| Cache | Raw field projections and typed detail reads have separate entries, even if they request the same URL. |
| Ingredients | The comparison recognizes equivalent durations, including a legacy day flag. Search returns review reasons without expanding every candidate lot. The detailed stock check still lists all candidates. |
| Batch measurements | The detail view and fermentation report share the same target selection. Missing measurements stay separate from estimated values. |
| Readings | Duplicate timestamps cannot manufacture a trend. A conflicting value rejects the entire timestamp for that metric. The summary distinguishes devices, IDs and display names even if the labels happen to match. |
| Documentation | Mode counts and registered tool names are checked against the README. |

### Final review of phases 10.5 and 10.6

The review started at `67e7b92` with 436 passing tests. It keeps the same 52 tools, five prompts, permissions and dependency lock.

- The batch detail and historical comparison share the ABV target order and prefer the recorded recipe ID. A missing measurement shows the target label. Recipe and ingredient detail views now honor legacy `timeIsDays` for fermentables and hops.
- Invalid booleans in numeric sensor fields or batch measurements raise a validation error. An invalid historical observation stays out of that metric. Blank sensor identifiers fall through to the next identity field. The readings summary checks ties at the display boundary before reporting a trend.
- Inventory timestamps in seconds, milliseconds or objects with `seconds` or `_seconds` use UTC across details and reports. ISO dates keep their original calendar day. Malformed dates are unknown.
- Failed batch comparisons cancel outstanding sibling requests before returning. A deletion recheck detects changes in nested JSON types even when Python would consider a number and a boolean equal.

## Remaining work

**Verification before release**

- Run [local checks](../README.md#verification) on the candidate and verify the corresponding GitHub Actions run on the intended remote. Check open issues, pull requests and dependency alerts. A local workflow check cannot establish the state of GitHub-hosted CI.
- With an authorized read-only account, check a recipe against the app, compare inventory prices, units and optional best-before dates, and try a batch with a known sensor and measured OG. Confirm which optional fields each account and device supplies. The automated suite uses synthetic data.
- After deployment, reconnect the client, verify the expected [tool count](../README.md#mcp-permissions) and use the [connection check](../README.md#check-the-connection). Do not use a production write or deletion as a smoke test.

**Operational limits** include local-only SSE access, per-process cache and request accounting, and non-atomic upstream reads and writes. The batch history endpoint returns all readings before local filtering. The [deployment notes](phase-9.md#verification-and-limits) describe these constraints.

## Recipe analysis

The five [recipe tools](../README.md#recipe-analysis) read selected fields from the [Brewfather v2 API](https://docs.brewfather.app/api). They share the same recipe projection and cache. Comparing two recipes fetches both concurrently. Inventory pricing and substitutions use paginated snapshots within the usual request budget. A failed request stops the calculation.

- **Diagnostics** report missing or nonpositive volume and amounts, empty recipes, missing units, negative times, efficiency outside 35–100%, invalid alpha percentages, FG above OG and boil additions longer than the boil. Style checks use only the saved OG, FG, ABV, IBU and color bounds that are present. An empty issue list cannot validate missing style data.
- **Comparison** uses the saved volumes, minutes, percentages, SG, IBU and SRM. An unavailable metric has no delta. Ingredient identity includes category, ID, normalized name and identifying attributes. Compatible mass and volume units are converted before comparison. Unchanged repetitions cancel out before changed quantities are paired. An explicit `timeUnit` takes precedence. Without it, `timeIsDays` or dry hopping implies days and other additions use minutes. Durations are compared in minutes. Different schedules, temperatures or alpha percentages appear as removals and additions.
- **Scaling** multiplies each recorded amount by target liters divided by saved liters. Times and temperatures stay unchanged. A missing amount, negative amount or absent unit leaves the scaled amount unknown. Review fractional packages, items and drops. Check the original issue list before using the preview.
- **Cost** uses the selected source exclusively. The default uses [`costPerAmount`](https://docs.brewfather.app/api/types) on each recipe addition. Inventory pricing requires a unique compatible match and converts each quantity to the inventory unit. The calculation charges the full quantity even when stock is zero or already paid for. A recorded zero price is valid. Zero additions are skipped. No priced demand or incomplete pricing leaves the total unknown. Pricing assumes one currency and excludes labor, energy, shipping and packaging costs outside the ingredient list.
- **Alternatives** use the original addition, its unambiguous inventory match and optional `candidate_names` (up to 50). The optional `substitutes` field may be absent. Lists and names separated by commas, semicolons or newlines are supported. Names are matched exactly after normalization. The original linked record, nonpositive balances, incompatible units and past best-before dates are excluded. Candidates covering the addition rank first, followed by same-name lots and earlier known dates. Use `limit` from 1 to 50, default 10. For boil hops with valid positive alpha percentages, the estimate preserves alpha acid mass by multiplying the original grams by original alpha divided by candidate alpha. Other replacements use equal quantities in compatible units as a starting point for review. These are candidates, with no guarantee of equivalent bitterness, flavor or potency.

## Fermentation analysis

[Analyze a batch](../README.md#fermentation-analysis) using the live [readings](https://docs.brewfather.app/api/types) and a cacheable batch projection. Each call fetches fresh history. Optional time bounds are inclusive. Output timestamps are Unix milliseconds.

- Group by reading type and the first available identity in the order `deviceId`, `id`, `name`. Identical names without identifiers may refer to different devices. Unidentified readings of the same type share a group. Only manual entries can establish stability without an identity.
- Sort by time and collapse identical simultaneous values per metric. Exclude conflicting simultaneous values, nonfinite numbers, SG outside 0.1–1.9 and pH outside 0–14. Trends cover the entire filtered interval. Daily averages use endpoint change divided by elapsed days. One sample has no rate.
- Calculate [apparent attenuation](https://beersmith.com/blog/2010/09/07/apparent-and-real-attenuation-for-beer-brewers-part-1/) as `100 × (measuredOg − latest SG) / (measuredOg − 1)`. The measured OG must be greater than 1 and at most 1.9. A recipe estimate never supplies the original measurement. For the target, take the first valid SG from [`estimatedFg`](https://docs.brewfather.app/api/types), legacy batch `fg` and `recipe.fg`. The output identifies the field in `target_fg_source`. With no valid target, both the source and the signed difference are null.
- Stability uses the latest valid SG and the closest sample at or before the window boundary. Require at least three distinct timestamps spanning the full window, no invalid or conflicting SG in that interval, no excessive gap and a recent last reading. Both `window_hours` and `max_gap_hours` accept 1–720 hours. Compare maximum minus minimum SG to `sg_tolerance` (0–0.1 inclusive). The defaults are 48 hours, 12 hours and 0.001 SG.
- Alerts are review heuristics. They count adjacent SG rises over 0.003, absolute SG jumps of at least 0.010 and temperature jumps of at least 3 °C. The two jump tests require at most one hour between readings. Alerts also report stale or gapped SG, invalid or conflicting values, unidentified sensors and latest SG above measured OG. Each alert includes a count and its latest timestamp.

## Brewing history

[History and comparisons](../README.md#brewing-history) use [batch fields](https://docs.brewfather.app/api/types#batch-object) with `batches.read`. Targets come from the saved batch and its embedded recipe. Editing the current recipe in the library cannot retroactively change the selected targets.

- **Eligibility.** The default query requests `Completed`. With `include_archived`, the server reads all statuses and keeps `Completed` and `Archived`. Archived status alone does not establish that a brew was finished. Both require at least one valid measurement below. `compare_batches` accepts any two distinct batch IDs, including unfinished batches, and reports their statuses.
- **Filters.** The first applicable exclusion wins in this order — status, recipe ID, missing date when bounded, outside date range, no measurements. Thus `scanned` equals the sum of exclusions and `overall.batches`. The ID comes from `recipeId` when present, otherwise `recipe._id`. Missing IDs never match a specific recipe. Check the recorded ID when comparing recipe versions.
- **Time.** Brew dates are UTC calendar days from `brewDate` in Unix milliseconds. Optional dates are inclusive. Unknown dates count in `undated_included` only for an unbounded query. Nonempty periods appear oldest first. `recent` contains up to five dated batches, newest first, with descending ID breaking timestamp ties.
- **Statistics.** Each batch gets equal weight. For each metric, `measured_mean` uses all valid measurements. The signed and absolute mean deviations use only measurements with a valid target from that batch. The signed difference is measured minus target. `measured_change` compares the second batch to the first, regardless of date. Percentage differences are percentage points. No samples gives a zero count and null values. `measured_volume_l` sums known fermenter volumes. Its denominator is the measured count of `batch_size_l`.
- **Reads.** Comparisons fetch both projections concurrently. History scans [batch list pages](https://docs.brewfather.app/api#get-batches) without per-batch detail calls. Date, grouping and recipe choices reuse a validated scan for the same status selection while cached. Every full page of 50 requires a follow-up request. A failed scan never publishes a partial report.

| Metric | Measurement | Target in priority order |
| --- | --- | --- |
| `og_sg` | `measuredOg` | `estimatedOg`, `og`, `recipe.og` |
| `fg_sg` | `measuredFg` | `estimatedFg`, `fg`, `recipe.fg` |
| `abv_pct` | `measuredAbv` | `estimatedAbv`, `abv`, `recipe.abv` |
| `efficiency_pct` | `measuredEfficiency` | `recipe.efficiency` |
| `mash_efficiency_pct` | `measuredMashEfficiency` | `recipe.mashEfficiency` |
| `batch_size_l` | `measuredBatchSize` | `recipe.batchSize` |

Measurements and targets accept finite JSON numbers only. The report uses 0.1–1.9 for specific gravity, 0–100 for percentages and nonnegative liters. Invalid fields are treated as missing individually. Recorded zeros in range count. A target never supplies a missing measurement.

## Brewing assistant prompts

The [five prompts](../README.md#brewing-assistant-prompts) are available in all modes. They render instructions for the MCP client without making network calls or starting another model. The client decides which tools to invoke. The server still enforces the configured permissions and request limits for each call.

- `recommend_next_brew` prioritizes saved recipes, flags incomplete searches and asks for lot-level checks. `suggest_beer_styles` explores broader possibilities.
- `plan_brew_day` separates individual brew schedules from combined shopping quantities. It asks for substitution candidates and highlights incomplete stock checks.
- `review_brewing_performance` uses monthly summaries and suggests comparing recent batches of the same known recipe. It asks for one testable change or better measurements when evidence is sparse.
- `review_fermentation` asks for a separate review per source, including gaps and uncertainty.

IDs and the optional count are validated before interpolation. The prompts direct the client to treat returned text as data, use read tools and seek separate explicit approval for any later change. These instructions guide the client. Only the server mode and API scopes enforce access.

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

Here the required quantity is 1.2 g and the available stock is 2 g. Decimal quantities serialize as strings. `match_recipe(recipe)` returns one result per addition, retaining repeated additions. The [planning tools](../README.md#planning-and-inventory-reports) aggregate quantities and deduct shared balances once per plan. They leave ambiguous lots for review and never change stock.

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

Run `PYTHONPATH=src uv run --locked python scripts/benchmark_phase10.py` from the repository root. CI checks request counts, ingredient identities and calculation results. Timings are informational. The script uses dummy credentials, simulated HTTP and in-memory records.

| Workload | Local observation |
| --- | --- |
| Seven inventory summaries with four categories and two pages each | 56 requests with caching disabled, 8 with a 30-second lifetime |
| 1,000 exact-name matches against a prebuilt 1,000-item index | All matched the intended ID |
| One stream of 20,000 readings with SG, pH and temperature | Median 89.89 ms before, 50.48 ms after. Peak traced allocations fell from 9.78 to 4.08 MiB. |
| 100 checks with two ambiguous additions and 100 same-name lots | Median 77.97 ms before, 31.46 ms after. The search omits candidate details. |
| 900 completed batches with six metrics, grouped by month | Median 22.43 ms before, 18.05 ms after. Peak traced allocations fell from 4.07 to 1.97 MiB. |

The sensor and ingredient measurements use `e1139f7` as the baseline. The history measurement compares `67e7b92` with the final review. History now uses slotted data classes for individual observations and validates the public result at the report boundary. All measurements used macOS and Python 3.13. Each median covers five runs on prebuilt inputs. Python allocation tracing runs separately. The baseline expanded candidate details during search and grouped readings into sets for every timestamp. The new implementation sorts once per stream, then scans each metric in time order. These figures exclude HTTP, MCP transport and input parsing. Runtime varies by machine and dataset.

## Verification

The phase 10 suite contains 450 passing tests with 100% statement and branch coverage under `src/`. The [verification commands](../README.md#verification) cover branch and statement coverage, lint, packaging, a dependency audit and an isolated SSE container. The tests exercise stdio and in-memory MCP sessions, malformed records, permission failures, concurrent previews, paginated reads, stock changes, partial estimates, sensor histories, statistical denominators, UTC boundaries and prompt rendering. GitHub-hosted CI and live account behavior are separate checks.
