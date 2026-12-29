# Brewfather MCP Server

Connect an MCP client to Brewfather to create and edit recipes, [plan brews and purchases](#planning-and-inventory-reports), manage inventory, inspect batches and sensor data, and update batch measurements.

The [phase 10 review](docs/phase-10.md) covers the implemented tools, prompts, verification and limitations. See the [MCP reference](#mcp-reference) for examples and the [verification commands](#verification) for local checks.

## Quick start

Choose one mode. Run all shell commands from the repository root in a macOS or Linux terminal.

| Use case | Requirements | Client connection |
| --- | --- | --- |
| [Local development](#local-http-with-uv) | [uv](https://docs.astral.sh/uv/) | SSE at `http://127.0.0.1:8000/sse` |
| [Background service](#docker-compose) | Docker with Compose v2 | SSE at `http://127.0.0.1:8765/sse` |
| [Client-managed process](#stdio-with-a-desktop-client) | uv and an MCP client with stdio support | The client launches the server directly |

### Configure Brewfather

Complete these steps once for local HTTP, Docker Compose or stdio.

1. Follow Brewfather’s [Create API Keys guide](https://docs.brewfather.app/api#create-api-keys) to get your User ID and API Key. Choose read-only permissions if you only plan to query data.
2. From the repository root, copy [`.env.example`](.env.example) to `.env`. The `-n` flag preserves an existing `.env`.

   ```bash
   cp -n .env.example .env
   ```

3. Open `.env` in your editor, fill in the credentials and choose a permission mode. Keep real credentials out of `.env.example`.

   ```dotenv
   BREWFATHER_API_USER_ID=your-api-user-id
   BREWFATHER_API_KEY=your-api-key
   BREWFATHER_MCP_MODE=readwrite
   ```

Keep `.env` private. Local Python processes load it at startup. Compose passes its values into the container at creation time. The image does not contain your credentials.

> **Keep HTTP access local.** The SSE endpoint has no client authentication. Any connected client can use the permissions granted to the configured Brewfather key. The commands below restrict access to the host machine.

### MCP permissions

`BREWFATHER_MCP_MODE` limits which tools are registered and which HTTP methods the server may send. It applies to stdio and SSE. The [Brewfather API key scopes](https://docs.brewfather.app/api#scopes) still apply.

| Mode | Available tools | Behavior |
| --- | ---: | --- |
| `readonly` | 31 | Read tools only. Use this for analysis. |
| `readwrite` (default) | 46 | Read data, create and edit recipes and ingredients, and update batches and stock. Deletion is blocked. |
| `full` | 52 | Adds six [two-step deletion tools](#deleting-a-record). |

For all read tools, use `recipes.read`, `batches.read` and `inventory.read`. Grant `recipes.write` for recipe changes, `inventory.write` for ingredient and stock changes, and `batches.write` for batch updates. Copying recipes and appending ingredients also require `recipes.read`. Only enable delete scopes for resources you intend to delete. An invalid mode prevents startup.

After changing the mode, restart the local process or run `docker compose up -d --force-recreate`. Reconnect your MCP client to refresh its tool list.

### Optional cache and request settings

Existing `.env` files work unchanged. The defaults below apply to stdio and SSE. To override them, add the variables to `.env` and restart the process or recreate the Compose container.

| Variable | Default | Accepted values | Effect |
| --- | ---: | --- | --- |
| `BREWFATHER_MCP_CACHE_TTL_SECONDS` | 30 | 0–3600 | Seconds to reuse identical recipe, batch and inventory reads. Set to 0 for fresh sequential reads. |
| `BREWFATHER_MCP_REQUEST_BUDGET` | 20 | 1–500 | Maximum HTTP attempts per tool invocation, including pages, retries and parallel categories. |

Use whole numbers. Invalid settings prevent startup. Keep at least 8 attempts for the default inventory summary with four full categories, plus headroom for retries. Copying, appending and confirming deletion can each require two requests.

Changes made in the Brewfather app or a different process may take up to the configured interval to appear. If you frequently edit in the app while using the MCP, consider a shorter interval or 0. See [HTTP limits](#http-limits) for cache exclusions and quota behavior.

### Local HTTP with uv

Use uv 0.14.0 to match CI. The project selects Python 3.13 via `.python-version`. uv manages the virtual environment in `.venv` and installs the dependencies pinned in `uv.lock`. No manual activation is needed.

```bash
uv sync --locked
uv run --locked python src/http_runner.py --host 127.0.0.1 --port 8000
```

Leave this terminal open. In your MCP client, choose **SSE** and enter `http://127.0.0.1:8000/sse`. [Check the connection](#check-the-connection) from another terminal.

Disconnect the client and press **Ctrl+C** to stop. The runner listens on loopback by default and gives open connections five seconds to finish on shutdown. Restart the server after changing the code or `.env`.

### Docker Compose

Start Docker Desktop or the Docker daemon. You only need Docker, Compose and the configured `.env` file for this mode.

```bash
docker compose up -d --build
docker compose ps
```

Choose **SSE** in your MCP client and enter `http://127.0.0.1:8765/sse`. Compose publishes the port on loopback only. The process listens on all interfaces inside the container. Use the loopback URL above so the SDK accepts the HTTP Host and Origin. The container runs in the background with the `unless-stopped` restart policy.

| Task | Command |
| --- | --- |
| Follow logs (Ctrl+C exits the log viewer) | `docker compose logs -f --tail=100 brewfather-mcp` |
| Stop and keep the container | `docker compose stop` |
| Start the stopped container | `docker compose start` |
| Apply changes to `.env` | `docker compose up -d --force-recreate` |
| Rebuild after code or dependency changes | `docker compose up -d --build` |
| Stop and remove the container and Compose network | `docker compose down` |

### Check the connection

Run the command for your mode in a second terminal.

```bash
# Local HTTP
curl -iN http://127.0.0.1:8000/sse

# Docker Compose
curl -iN http://127.0.0.1:8765/sse
```

Expect HTTP `200`, a `text/event-stream` content type and an `event: endpoint` message. The stream stays open until you press **Ctrl+C**. Each connection gets its own session URL. Configure the client with the original `/sse` URL.

To test MCP, ask your client to run `list_inventory_categories`. This returns a static list without contacting Brewfather. To check API access, run `list_hops` with `{"limit": 1}`. This reads inventory without changing it.

### Stdio with a desktop client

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

## MCP reference

The server exposes up to 52 tools and five [brewing assistant prompts](#brewing-assistant-prompts). The server rejects unknown top-level arguments on all tools, including misspelled filters. Nested Brewfather fields inside recipe and inventory writes remain extensible.

### Read tools

| Purpose | Tools |
| --- | --- |
| [Recipe planning](#planning-and-inventory-reports) | `check_recipe_inventory`, `find_brewable_recipes`, `generate_shopping_list` |
| [Inventory reports](#planning-and-inventory-reports) | `inventory_expiration_report`, `inventory_valuation` |
| Inventory overview | `list_inventory_categories`, `inventory_summary` |
| Fermentables | `list_fermentables`, `get_fermentable_detail(identifier)` |
| Hops | `list_hops`, `get_hop_detail(identifier)` |
| Yeasts | `list_yeasts`, `get_yeast_detail(identifier)` |
| Miscellaneous supplies | `list_misc_items`, `get_misc_detail(item_id)` |
| [Recipe analysis](#recipe-analysis) | `analyze_recipe`, `compare_recipes`, `scale_recipe`, `estimate_recipe_cost`, `suggest_ingredient_substitutions` |
| [Fermentation analysis](#fermentation-analysis) | `analyze_fermentation` |
| [Brewing history](#brewing-history) | `analyze_brewing_history`, `compare_batches` |
| Recipes | `list_recipes`, `get_recipe_detail(recipe_id)` |
| Batches | `list_batches`, `get_batch_detail(batch_id)` |
| Brewing progress | `get_batch_brewtracker(batch_id)` |
| Sensor readings | `get_batch_readings(batch_id)`, `get_batch_last_reading(batch_id)`, `get_batch_readings_summary(batch_id, limit=10)` |

### Planning and inventory reports

All five tools work in `readonly` mode. They only read data. They never reserve stock, deduct ingredients or place orders. The recipe tools require `recipes.read` and `inventory.read`. The two reports only require `inventory.read`. Each tool returns structured MCP data and the same JSON as text. Decimal quantities and prices are strings.

Use IDs from `list_recipes` in place of `ipa` and `pale`.

| Tool | Example arguments | Result |
| --- | --- | --- |
| `find_brewable_recipes` | `{"limit":50}` | Checks each recipe independently. Returns `brewable`, `short` and `needs_review` groups. |
| `check_recipe_inventory` | `{"recipe_id":"ipa","batches":2}` | Compares 1–100 batches at the saved recipe size. Defaults to one. Each requirement shows `required`, `available`, `to_buy` and `unit`. |
| `generate_shopping_list` | `{"recipe_ids":["ipa","pale","ipa"]}` | Combines 1–100 recipe IDs and lists shortages with a `by_recipe` breakdown. Repeat an ID for each extra batch. |
| `inventory_expiration_report` | `{"category":"hops","days":30,"as_of":"2026-12-29"}` | Lists stock past its best-before date and through the inclusive cutoff, oldest first. Defaults to today on the server and 30 days. Use 0–3650 days. |
| `inventory_valuation` | `{"category":"fermentables"}` | Shows the known value by category and any unpriced items. |

**Choosing a recipe.** Search scans 50 recipes by default, up to 100 per call. Pass `next_start_after` as `start_after` to continue. A full page can be followed by an empty one. Two recipes can each be brewable using the same stock. Check the combined shopping list before planning both.

**Reading a stock check.** `brewable` is `true` for sufficient recorded stock, `false` for a known shortage and `null` if review is the only issue. Always inspect `review`, even when a shortage is known. Ambiguous lots, conflicting IDs, incompatible units, unknown quantities and empty recipes need review. A past best-before date also triggers review. That stock still counts in the calculation. Missing dates do not establish freshness.

**Buying ingredients.** The server adds up all additions and batches, then subtracts the stock for each matched item once. For example, two IPAs using 65 g of Citra each and a pale ale using 40 g need 170 g. With 50 g on hand, buy 120 g before rounding to pack sizes. A negative balance counts as zero usable stock. An ingredient absent from the recorded inventory has `item_id: null` and its full requirement appears on the list if the unit and amount are known. An existing item with unknown stock goes to `review`. If `complete` is `false`, resolve the flagged items before buying. See [matching rules and conversions](docs/phase-10.md#ingredient-matching).

**Reading the reports.** Both cover only positive balances. Omit `category` for all stock or choose `fermentables`, `hops`, `yeasts` or `miscs`. The [best-before date](https://docs.brewfather.app/inventory/hops) may be unavailable from the API. Missing or invalid dates appear in `unknown_dates`. Numeric inventory timestamps use UTC in reports and details. ISO dates keep their recorded calendar day. `later_count` covers dates beyond the window. Valuation multiplies each quantity by [`costPerAmount`](https://docs.brewfather.app/api/types) in the item's unit. It assumes one currency and leaves `currency` unset (`null`). An explicit zero price is valid. Missing or invalid costs and missing units leave `total_value` at `null`. Use `known_value` for the priced portion.

**Request budget.** Checks and shopping lists fetch each distinct recipe once. Search reads ingredients directly from recipe list pages. Planning scans all [inventory pages](https://docs.brewfather.app/api) in the categories used, including zero and negative balances. Each full page of 50 requires another request to establish the end. Large plans can exceed the [default 20 attempts](#optional-cache-and-request-settings). A failed scan returns an error. When combining recipes, keep them in one call so that shared stock is only deducted once.

### Recipe analysis

These five tools work in `readonly` mode and require `recipes.read`. Substitutions and inventory pricing also need `inventory.read`. Use IDs from `list_recipes`. All results include structured MCP data and JSON text. Decimal amounts and prices are strings.

| Tool | Example arguments | Result |
| --- | --- | --- |
| `analyze_recipe` | `{"recipe_id":"ipa"}` | Metrics, indexed additions and potential issues, including discrepancies with any saved style ranges. |
| `compare_recipes` | `{"recipe_id":"ipa","other_recipe_id":"ipa-v2"}` | Compares recorded batch sizes, metrics and ingredients. Deltas are the second value minus the first. |
| `scale_recipe` | `{"recipe_id":"ipa","target_batch_size_l":15}` | Previews proportional amounts for a target volume of at least 0.5 L. Preserves timings and temperatures. |
| `estimate_recipe_cost` | `{"recipe_id":"ipa","price_source":"inventory"}` | Ingredient costs per addition, category and liter. Defaults to saved `recipe` prices. |
| `suggest_ingredient_substitutions` | `{"recipe_id":"ipa","category":"hops","ingredient_index":0,"candidate_names":["Cascade"]}` | Searches positive stock for other lots, listed substitutes and optional named candidates. |

Start with `analyze_recipe` to find the zero-based index **within each category**. For example, the first boil addition and a dry hop of the same variety may have different indexes. Substitutions cover one addition at a time. Review flavor, potency and availability for the rest of the recipe. No tool saves a scaled recipe, replaces an ingredient or deducts inventory.

Scaling 20 L to 15 L turns 40 g into 30 g. A fractional pack is flagged for review. Equipment losses, yeast requirements and hop utilization may change. The preview does not recalculate IBU. For costs, `known_cost` covers priced lines only. Missing or ambiguous prices leave `total_cost` and `cost_per_liter` at `null`. See [calculation details](docs/phase-10.md#recipe-analysis).

### Fermentation analysis

Use `analyze_fermentation` with `batches.read` in any mode. Get the batch ID from `list_batches`. The tool reads the sensor history and the batch reference values. It returns one stream per source with gravity, temperature and pH trends, apparent attenuation, differences from target FG, stability and alerts.

```json
{"batch_id":"batch-1","window_hours":48,"max_gap_hours":12,"sg_tolerance":0.001}
```

The example shows the defaults. Use the optional [reading filters](#batch-readings) `device_id`, `reading_type`, `start_time` and `end_time`. For historical analysis, set `end_time` to the desired reference time, such as `2026-12-29T12:00:00Z`. The default is now. No matches produce an empty `streams` list.

In `get_batch_detail`, an OG, FG or ABV value labeled `(target)` is an estimate displayed when a measurement is missing. ABV, attenuation and efficiency differences are in percentage points (`pp`). The signed `sg_above_target` is the latest valid SG minus the target FG. Check `target_fg_source` to see which field supplied the target. Missing measured OG leaves apparent attenuation unknown.

Read `stability.stable` together with `stability.reason`. A value of `true` means the SG range stayed within tolerance over the window. A value of `false` means the range exceeded tolerance. A value of `null` means there is insufficient reliable evidence. Stable readings alone cannot confirm that fermentation is complete. See [window rules and anomaly thresholds](docs/phase-10.md#fermentation-analysis).

### Brewing history

Both tools require [`batches.read`](https://docs.brewfather.app/api#batches) and work in all modes. Use IDs from `list_batches`. Results are available as structured MCP data and JSON text.

| Tool | Example arguments | Result |
| --- | --- | --- |
| `analyze_brewing_history` | `{"recipe_id":"ipa","start_date":"2025-01-01","end_date":"2025-12-31","group_by":"month","include_archived":false}` | Overall and chronological statistics, exclusions and the five most recent dated batches. |
| `compare_batches` | `{"batch_id":"batch-1","other_batch_id":"batch-2"}` | Measurements, targets, their sources and deviations for two distinct batches in any status. `measured_change` is the second measurement minus the first. |

Start with `{}` for annual statistics across completed batches with measurements. Set `group_by` to `month`, `year` or `none`. Use `include_archived: true` to also consider archived batches. Date bounds apply to the brew day in UTC and include both endpoints. Without bounds, undated batches contribute only to the overall figures. Recipe filtering uses the recorded ID. A matching name alone cannot identify a recipe.

Each metric reports its own `measured_count` and `paired_count`. A missing target still allows a measurement into the average. Only complete pairs contribute to deviations. For example, efficiencies of 70% and 74% against a 72% target yield a mean signed deviation of zero and a mean absolute deviation of two percentage points. Missing evidence yields `null`. Volume totals cover measured liters only.

The server reads selected fields in pages of 50. Date and recipe filters apply locally. A request failure or exhausted [budget](#optional-cache-and-request-settings) stops the report. See the [history rules](docs/phase-10.md#brewing-history) for units, exclusions and cache behavior.

### Brewing assistant prompts

Open the prompt picker in an MCP client that supports prompts, or use `prompts/list` and `prompts/get`. Prompt arguments are strings. Replace the example IDs with your own. The client follows the instructions and can request the named read tools. Rendering a prompt makes no Brewfather requests. Use `readonly` to enforce read access at the server.

| Prompt | Example arguments | Guidance |
| --- | --- | --- |
| `suggest_beer_styles` | `{}` | Suggest BJCP styles from available ingredients and explain what is missing. |
| `recommend_next_brew` | `{}` | Rank up to three saved recipes by stock, shortages and best-before dates. |
| `plan_brew_day` | `{"recipe_id":"ipa","batches":"2"}` | Prepare a timed checklist per batch, a combined shopping list and possible substitutions. The optional count defaults to one and accepts 1–100. |
| `review_brewing_performance` | `{"recipe_id":"ipa"}` | Review monthly deviations and suggest a measurable experiment. Omit the recipe ID for a general review. |
| `review_fermentation` | `{"batch_id":"batch-1"}` | Interpret each sensor independently and identify readings that need checking. |

The first prompt uses `inventory.read`. Choosing or planning a recipe also needs `recipes.read`. The two review prompts use `batches.read`. Recommendations depend on your client and the available records. Check unknown stock and unresolved matches before buying. Any changes require a separate request and explicit approval.

### Filtering and pagination

The four ingredient lists, `list_recipes` and `list_batches` accept these options. Without field selection the tools keep their formatted text output.

| Option | Behavior |
| --- | --- |
| `limit`, `start_after` | Return up to 100 matches by default, fetching up to 50 records per request. Pass the last returned ID with the same filters and ordering to continue. |
| `order_by`, `order_by_direction` | Choose a field and `asc` or `desc`. Brewfather defaults to `_id` ascending. Positive and negative stock filters can override the sort order. |
| `include` | Request extra fields as a list or comma-separated names. Nested names such as `recipe.mash` are supported. Returns JSON with the default fields and selected data. |
| `complete` | Set to `true` for full records as JSON. Use a small limit for large records. Mutually exclusive with `include`. |

Use the exact resource ID, without URL paths or query parameters. IDs accept letters A–Z and a–z, digits, underscores and hyphens. When a list page contains a missing or repeated ID, the server stops with an error to avoid silently returning duplicates.

The six ingredient, recipe and batch detail tools also accept `include` for a JSON response with selected fields. Omit it for the regular formatted detail.

- `list_batches` accepts `status`. Valid values are `Planning`, `Brewing`, `Fermenting`, `Conditioning`, `Completed` and `Archived`.
- Ingredient lists default to positive stock. Use `inventory_exists=false` for all recorded items, `inventory_negative=true` for negative stock or `inventory_zero=true` for exact zero. The zero filter scans pages locally until enough matches are found or the list ends. Missing stock is excluded.
- `inventory_summary(limit=100)` returns positive stock with a separate limit for each category. It fetches up to four categories concurrently, one page at a time per category. It flags categories that failed or reached the limit. Authentication, rate-limit and request-budget errors stop the summary. Use the individual lists to continue paging. Stock uses kg for fermentables, grams for hops and the configured unit for yeast and miscellaneous items.

Example MCP arguments for `list_batches` to get the five most recent fermenting batches with their fermentation profiles.

```json
{
  "status": "Fermenting",
  "order_by": "brewDate",
  "order_by_direction": "desc",
  "limit": 5,
  "include": ["recipe.fermentation"]
}
```

### Batch readings

`get_batch_readings` returns all matching readings as JSON, including device-specific fields. `get_batch_readings_summary` summarizes the latest ten by default. Both tools accept the following optional filters. Brewfather sends the full history in one request. The MCP applies the filters locally, then returns the latest `limit` matches in chronological order.

- `start_time` and `end_time` are inclusive Unix milliseconds or ISO 8601 timestamps with a timezone.
- `device_id` matches either `deviceId` or `id`. `reading_type` matches the source field `type`.
- Summary trends require at least three distinct timestamps from a single identifiable device or manual source. Each metric needs at least two valid samples. The conflict check includes every reading tied at the first displayed timestamp, even if the limit hides one of them. Blank device identifiers are ignored. If the summary includes multiple devices, narrow the filters first.
- Summary trends only compare the first and last valid values. A change of up to 0.002 SG or 0.5 °C in either direction is labeled stable. Use [fermentation analysis](#fermentation-analysis) for time windows, gaps and variation across all samples.
- For a single latest reading, use `get_batch_last_reading` to avoid downloading the history.

Example arguments for `get_batch_readings` or `get_batch_readings_summary`.

```json
{
  "batch_id": "your-batch-id",
  "start_time": "2026-01-01T00:00:00Z",
  "reading_type": "iSpindel",
  "limit": 25
}
```

### HTTP limits

The server tracks a rolling [500 requests per hour](https://docs.brewfather.app/api#rate-limit) per running MCP process. Other processes sharing a key consume the same upstream allowance. On HTTP 429 the server honors `Retry-After` across sessions (60 seconds if missing or invalid). It retries a GET once for waits of up to five seconds. Longer waits are reported to the client. Writes are never automatically retried.

A single tool call has a [separate request budget](#optional-cache-and-request-settings). If it runs out, the tool reports an error instead of returning a truncated result. Reduce `limit`, use `start_after`, narrow the filters or increase the budget. A zero-stock search can scan many pages even with a small limit.

Identical reads share work while in progress, even with a zero cache lifetime. Only complete, validated results are stored. Cache hits and callers waiting on the same request consume no additional HTTP allowance. Sessions using one server share its in-memory cache, with at most 128 entries and 8 MiB of JSON payloads. A write attempt or a 401/403 response invalidates stored reads.

Sensor readings, tracker data, deletion previews and rechecks, and source reads for copying or appending always go to Brewfather. Local debug capture also bypasses the cache.

### Write tools

These calls change data in Brewfather. Check the target ID and values before approving a write. Use the documented argument names. Unknown top-level tool arguments are rejected. Send JSON booleans for `confirm` and `replace_ingredients`. Use JSON `null` to clear measurements. A quoted `"null"` is rejected.

#### Recipes

`create_recipe` accepts a `recipe` object with a name and optional [Brewfather recipe fields](https://docs.brewfather.app/api/types#recipe-object). It returns the new ID as JSON. For an independent copy, also supply `source_recipe_id`. The provided top-level fields override the source. Brewfather assigns new identifiers and manages version history.

```json
{
  "recipe": {
    "name": "House Pale Ale",
    "type": "All Grain",
    "batchSize": 20,
    "boilTime": 60,
    "efficiency": 72
  }
}
```

`update_recipe` edits the working recipe. Omitted fields stay unchanged. Use `changes` for top-level values. To clear an optional field such as the author, send `{"recipe_id":"your-recipe-id","changes":{"author":null}}`. Brewfather replaces nested objects and arrays in full. Supply complete nested objects when editing them.

To **add** ingredients, use `append_ingredients`. This example adds 30 g of Citra for three days while preserving existing hops.

```json
{
  "recipe_id": "your-recipe-id",
  "append_ingredients": {
    "hops": [
      {"name": "Citra", "type": "Pellet", "alpha": 12, "amount": 30, "use": "Dry Hop", "time": 3, "timeUnit": "days"}
    ]
  }
}
```

The MCP reads the current recipe and writes the combined lists. Avoid simultaneous edits in the app or another server during this operation. To **replace or clear** any of `fermentables`, `hops`, `yeasts` or `miscs`, pass the whole list in `changes` and set `replace_ingredients` to `true`. An empty list removes all entries in that category. Each category can be appended to or replaced in a single call, never both.

#### Ingredients and stock

| Ingredient | Create | Edit fields | Change stock | Stock unit |
| --- | --- | --- | --- | --- |
| Fermentable | `create_fermentable` | `update_fermentable` | `update_fermentable_inventory` | kg |
| Hop | `create_hop` | `update_hop` | `update_hop_inventory` | g |
| Yeast | `create_yeast` | `update_yeast` | `update_yeast_inventory` | Check the item's unit |
| Miscellaneous | `create_misc` | `update_misc` | `update_misc_inventory` | Check the item's unit |

Create tools take an `item` object and return the new ID. Edit tools take `item_id` and `changes`. Send Brewfather field names and numbers without unit suffixes. Root fields starting with `_` and server timestamps are excluded from writes.

Example arguments for `create_hop` and then `update_hop`, using the ID from the first call.

```json
{"item":{"name":"Cascade","type":"Pellet","alpha":5.5,"origin":"US","inventory":100}}
```

```json
{"item_id":"your-hop-id","changes":{"alpha":5.8,"year":2026,"inventory_adjust":50}}
```

For stock-only tools, supply exactly one of `inventory_amount` (new absolute level, including zero) or `inventory_adjust` (signed change). For example, `update_hop_inventory` with `{"item_id":"your-hop-id","inventory_adjust":-35}` deducts 35 g. In a combined edit, use `changes.inventory` for the absolute level or `changes.inventory_adjust` for the adjustment.

If a write times out or returns an unexpected success response, check Brewfather before repeating it. Repeating a creation, append or stock adjustment can apply the change twice.

#### Batches

For `update_batch`, supply `batch_id` and only fields you want to change. **An explicit JSON `null` clears that measurement.** Omitted fields are left unchanged. For example, `{"batch_id":"your-batch-id","measuredFg":null}` removes the final gravity measurement. Status cannot be cleared.

| Fields | Accepted values |
| --- | --- |
| `status` | Same six states as `list_batches` |
| `measuredMashPh` | 0–14 |
| `measuredFirstWortGravity`, `measuredPreBoilGravity`, `measuredPostBoilGravity`, `measuredOg`, `measuredFg` | 0.1–1.9 SG |
| `measuredBoilSize`, `measuredKettleSize`, `measuredFermenterTopUp`, `measuredBatchSize`, `measuredBottlingSize` | Liters, zero or greater |
| `carbonationTemp` | −50 to 100 °C |

### Deleting a record

Keep `BREWFATHER_MCP_MODE=readwrite` to disable deletion. To enable it, set `BREWFATHER_MCP_MODE=full` in `.env`, restart the server and reconnect. Grant the relevant [Brewfather scopes](https://docs.brewfather.app/api#scopes). A write scope alone cannot delete records. The server needs read access to preview and recheck the target.

| Tools | ID argument | Required scopes |
| --- | --- | --- |
| `delete_recipe` | `recipe_id` | `recipes.read` and `recipes.delete` |
| `delete_batch` | `batch_id` | `batches.read` and `batches.delete` |
| `delete_fermentable`, `delete_hop`, `delete_yeast`, `delete_misc` | `item_id` | `inventory.read` and `inventory.delete` |

**Require manual approval in your MCP client for every confirmation call.** The server checks that the same session obtained a preview. It cannot verify who approved the second call. Delete tools remove an entire record. To mark an ingredient as out of stock, set `inventory_amount` to zero instead.

1. Call the tool with the ID alone. For example, preview a recipe with `delete_recipe` and `{"recipe_id":"your-recipe-id"}`. The result includes `status: confirmation_required`, a preview and a single-use token. Nothing has been deleted.
2. Check the type, ID and name with the user. To cancel, stop here. A new preview replaces the previous token and cancels an older confirmation still waiting for its recheck. A DELETE already sent cannot be recalled. Disconnecting or waiting five minutes also invalidates it.
3. Only after explicit user approval, call the same tool in the same MCP session with the same ID and the returned token.

```json
{
  "recipe_id": "your-recipe-id",
  "confirm": true,
  "confirmation_token": "token-from-the-preview"
}
```

The server reads the record again and cancels if it changed. The comparison ignores JSON object key order and distinguishes booleans from numbers, including inside nested lists. The recheck and deletion are separate API requests, so avoid concurrent edits. A valid confirmation consumes the token even if the request fails. The MCP never automatically retries a DELETE. If the outcome is uncertain, check Brewfather before starting again.

## Development

### Verification

Run the following checks from the repository root. Tests set dummy credentials, disable loading `.env` and use synthetic Brewfather responses. They include an actual stdio subprocess, in-memory MCP sessions, and a regression suite for the three permission modes.

```bash
uv sync --locked
uv run --locked ruff check
PYTHONPATH=src uv run --locked python scripts/benchmark_phase10.py
uv run --locked pytest -q -W error --cov=src --cov-branch --cov-report=term-missing --cov-fail-under=100
uv build --wheel
uv audit --locked
```

CI requires 100% statement and branch coverage under `src/`. Tests check the tool counts in each permission mode against this README. Add tests for both valid inputs and rejected values when changing a schema. Coverage alone cannot verify every combination of inputs.

The audit needs internet access to check published advisories. CI also checks Compose and starts an isolated SSE server in Docker. To repeat the Docker check locally without publishing ports, run the following commands.

```bash
docker build -t brewfather-mcp:ci .
docker run --rm --network none -i brewfather-mcp:ci python - < scripts/smoke_sse.py
```

The [phase 10 overview](docs/phase-10.md) describes the ingredient index, safe unit conversions, cache behavior and reproducible performance checks. The [planning tools](#planning-and-inventory-reports) use that index. Run `uv run --locked pytest -q tests/test_inventory_tools.py tests/test_analysis.py tests/test_history.py` to exercise them with simulated Brewfather responses.

See the [phase 9 review](docs/phase-9.md) for the API coverage, results, performance measurements and remaining limitations.

### Local response capture

To capture API responses locally, append `--debug` to the stdio command or start the local HTTP server with debug enabled.

```bash
BREWFATHER_MCP_DEBUG=1 uv run --locked python src/http_runner.py --host 127.0.0.1 --port 8000
```

Each captured GET response gets its own file under `debug/`, including separate pages. These files can contain private data. For an inventory of field names, run `bash scripts/analyze_ingredient_attributes.sh` with `jq` installed. Git ignores this directory. Stop the process and start it normally to disable capture.

## Troubleshooting

| Symptom | What to check |
| --- | --- |
| Missing credentials at startup | Check both values in the repository's `.env`. Restart the local process or recreate the container. |
| Brewfather returns 401 or 403 | Verify the API User ID, key and permissions. Locally, exported shell variables take precedence over `.env`. |
| Connection refused or 404 | Check the port, the `/sse` suffix and the SSE transport. For Docker, inspect `docker compose ps` and the logs. |
| Tool missing after an update | Rebuild Compose with `docker compose up -d --build` or restart the local runner. Reconnect the client and check its permission mode. |
| Request budget exhausted | Check the number of recipe IDs, categories, pages and retries. See [request settings](#optional-cache-and-request-settings) before raising the limit. |
| Historical gravity appears stale | Supply the historical `end_time` with its timezone and check the sensor interval against `max_gap_hours`. |
| Port already in use | Change the local `--port` or the host port in Compose, e.g. `127.0.0.1:8766:8765`. Run `docker compose up -d` after editing Compose and update your client URL. |
| Installation builds `cryptography` from source | Some platforms, including Intel Macs, may need a Rust toolchain, a C compiler and OpenSSL development files. Docker Compose is also supported. |
| An editable install cannot import `brewfather_mcp` | Python can skip hidden `.pth` files on macOS. Use the source commands above, or `uv run --locked --no-editable brewfather-mcp` from the repository root for stdio. |
| SSE rejects the Host or Origin | Connect directly via the documented loopback address. Avoid LAN addresses and custom proxy hostnames. |
| Desktop client cannot start the process | Check both absolute paths and confirm the directory ends in `/src`. |

## License

[Apache License 2.0](LICENSE)
