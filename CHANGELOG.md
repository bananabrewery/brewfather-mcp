# Changelog

## Unreleased

- Migrated the MCP Python SDK from 1.30.0 to 2.4.1. The server keeps all 52 tools, 13 structured results, five prompts and three permission modes. Generated schema titles may disappear.
- Kept the stdio and SSE connection settings. Added regression tests for both protocol paths, deletion isolation, HTTP host and origin checks, and structured results.
- Preserved actionable validation, rate limit and request budget errors while keeping upstream exception details out of tool responses and routine logs.

## 1.0.1 (2026-12-30)

- Added direct links to both [Docker setup files](README.md#quick-start) and clarified how to save the environment template.
- Automated publication of the Python packages, standalone Compose files and tested Linux AMD64 and ARM64 images. One `SHA256SUMS` file covers all four downloadable assets.
- Updated the Docker base image to Python 3.15 slim and added Gitleaks to CI.

## 1.0.0 (2026-12-30)

Banana Brewery’s first public release includes 52 MCP tools and five prompts. The default `readwrite` mode exposes 46 tools. [Choose a mode](README.md#mcp-permissions) before connecting your client.

**Migration notes.** Existing clients can keep the original tool names and credential variables. Reconnect after switching servers. Review automations that send `null` to `update_batch`, replace ingredient lists or parse formatted text. Use [field selection](docs/tools.md#filtering-and-pagination) for machine-readable records.

## What this edition adds

This comparison uses the [original MCP registrations at `cc9188a`](https://github.com/brewfather/brewfather-mcp/blob/cc9188a471ba300d29a28917b5885cbad6940a4a/src/brewfather_mcp/server.py) and [Banana Brewery at `bc1d5d0`](https://github.com/bananabrewery/brewfather-mcp/tree/bc1d5d0ade9817b556254c961a5a8d53d1c691c6). It counts what an MCP client can call. For example, the original Python client could fetch a batch’s readings, while its MCP tools exposed the latest reading and a summary. This edition also exposes the underlying readings.

### 30 new tools

All **14 new read tools** work in `readonly`. Thirteen return structured MCP results alongside JSON text. `get_batch_readings` returns JSON text with device-specific fields.

| Workflow | Added tools | What the server does |
| --- | --- | --- |
| [Plan a brew](docs/tools.md#planning-and-inventory-reports) | `find_brewable_recipes`, `check_recipe_inventory`, `generate_shopping_list` | Checks alternatives independently, combines repeated recipes and reports exact shortages by recipe. |
| [Review stock](docs/tools.md#planning-and-inventory-reports) | `inventory_expiration_report`, `inventory_valuation` | Separates past, upcoming and unknown dates. Reports known stock value and identifies unpriced items. |
| [Refine a recipe](docs/tools.md#recipe-analysis) | `analyze_recipe`, `compare_recipes`, `scale_recipe` | Checks saved style ranges and boil schedules, compares equivalent units and previews new quantities without editing the recipe. |
| [Price and substitute](docs/tools.md#recipe-analysis) | `estimate_recipe_cost`, `suggest_ingredient_substitutions` | Uses recipe or inventory prices, ranks available alternatives and estimates equal alpha acid mass for boil hops when possible. |
| [Monitor fermentation](docs/tools.md#fermentation-analysis) | `get_batch_readings`, `analyze_fermentation` | Filters history and calculates gravity, temperature and pH trends, apparent attenuation and stability for each source. |
| [Review results](docs/tools.md#brewing-history) | `compare_batches`, `analyze_brewing_history` | Compares actuals with saved targets for OG, FG, ABV, brewhouse efficiency, mash efficiency and fermenter volume. |

The other **16 new tools** change data. Ten are available in `readwrite` and `full`. The six deletion tools require `full` and the appropriate API scopes.

| Workflow | Added tools | Safeguards |
| --- | --- | --- |
| [Create, copy and edit recipes](docs/tools.md#recipes) | `create_recipe`, `update_recipe` | Copy with overrides, append to fresh ingredient lists or explicitly authorize replacement. Local recipe edits run one at a time. |
| [Add inventory records](docs/tools.md#ingredients-and-stock) | `create_fermentable`, `create_hop`, `create_yeast`, `create_misc` | Validate input, omit protected metadata and return the new ID. |
| [Edit inventory records](docs/tools.md#ingredients-and-stock) | `update_fermentable`, `update_hop`, `update_yeast`, `update_misc` | Change selected fields and optionally set stock or adjust it by a signed amount in the same request. |
| [Delete a record](docs/tools.md#deleting-a-record) | `delete_recipe`, `delete_batch`, `delete_fermentable`, `delete_hop`, `delete_yeast`, `delete_misc` | Preview the record, confirm in the same session with a single-use token valid for five minutes and recheck the record before deletion. |

### Four new prompts

Use [the prompt picker](docs/tools.md#brewing-assistant-prompts) to run a guided review in a compatible client. `recommend_next_brew` ranks saved recipes, `plan_brew_day` prepares a checklist and shopping list, `review_fermentation` explains sensor evidence and `review_brewing_performance` suggests a measurable experiment. The original `suggest_beer_styles` prompt remains available. All five guide the client to use read tools and flag uncertainty.

### Improvements to the original tools

All original argument names remain available. **18 of the 22 original tools accept additional options.** If you have existing automations, check the [permission mode](README.md#mcp-permissions), the stricter validation rules and the meaning of `null` before enabling writes.

| Area | Changes in this edition |
| --- | --- |
| [Six lists and six detail views](docs/tools.md#filtering-and-pagination) | Page and sort lists, request full JSON or select nested fields, filter batches by status and find positive, negative or zero stock. Select fields on detail reads too. Missing or repeated page IDs stop the scan. |
| [Inventory summary](docs/tools.md#filtering-and-pagination) | Choose a limit per category. Categories load concurrently, pages load in order and the summary distinguishes an unavailable category from an empty one. |
| [Four stock updates](docs/tools.md#ingredients-and-stock) | Keep using absolute quantities or send a signed `inventory_adjust`. The server rejects conflicting inputs. |
| [Batch updates](docs/tools.md#batches) | Validate status and numeric ranges for measurements in Brewfather units. Omit a measurement to preserve it or explicitly send JSON `null` to clear it. |
| [Batch and recipe details](docs/tools.md#brewing-history) | Distinguish measurements from labeled targets, show percentage-point differences and preserve zero values. Display fractional durations, legacy day flags, temperature units, water adjustments and ingredient units consistently. |
| [Latest reading and summary](docs/tools.md#batch-readings) | Handle missing readings, preserve device battery values and filter summaries by time, device and type. Sort samples chronologically and suppress unreliable trends across mixed devices or conflicting timestamps. |
| Brew Tracker | Handle unnamed trackers, empty stages, paused and completed steps. Preserve fractional minutes and zero values. Show the position index separately from elapsed time. |

### Reliability, deployment and testing

- **Ingredient matching.** A reusable [inventory index](docs/brewing-analysis.md#ingredient-matching) checks IDs, normalized names and identifying attributes. It distinguishes ambiguous lots, conflicting IDs, missing quantities and unknown stock. Decimal arithmetic and compatible mass and volume conversions keep shopping totals consistent.
- **Brewfather API support.** The [v2 endpoint table](docs/architecture.md#api-coverage) maps 32 method and path combinations. Updated Pydantic models handle optional fields, cleared lists, new enum values and older timestamps. Input validation rejects unknown top-level arguments and malformed IDs. The client checks write responses before reporting success.
- **Requests and caching.** The server reuses HTTP connections, shares concurrent reads and caches validated results within [configurable limits](README.md#optional-cache-and-request-settings). Writes invalidate cached data. Live readings and pre-write checks stay fresh. [Request budgets and rate limiting](docs/architecture.md#http-limits) cover pagination, retries and parallel calls. Writes are never retried automatically.
- **Local control.** The server enforces permissions during tool registration and again before HTTP requests. [Compose](docker-compose.yaml) runs as a non-root user, drops Linux capabilities and publishes only on loopback. The SSE runner keeps Host and Origin checks enabled. Routine logs omit access URLs and raw validation inputs.
- **Diagnostics.** [Opt-in captures](CONTRIBUTING.md#local-response-capture) keep each GET response in a separate file. The field analysis script inspects every row, including batch-local additions. Git and Docker ignore local secrets and response captures.
- **Release checks.** The [test suite](tests/) uses synthetic data, real MCP sessions and a stdio subprocess. [CI](.github/workflows/python-app.yml) enforces 100% statement and branch coverage under `src/`, checks Ruff, builds the wheel, validates Compose, tests SSE in an isolated container and audits locked dependencies. [Dependabot](.github/dependabot.yml) monitors Python packages, Docker and GitHub Actions.

For request counts, timing and memory measurements, see [Performance](docs/performance.md). For the rules behind the reports, see [Brewing analysis](docs/brewing-analysis.md).
