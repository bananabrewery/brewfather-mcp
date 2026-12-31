# MCP tool and prompt reference

[Setup](../README.md#quick-start) · [Examples](examples.md) · [Calculations](brewing-analysis.md) · [HTTP limits](architecture.md#http-limits)

The server provides 52 tools and five prompts. Use `tools/list` to see the schemas available in your session. Replace example IDs with IDs from your own lists. Each JSON example contains the arguments for one call.

| Local mode | Available operations | Required API scopes |
| --- | --- | --- |
| `readonly` | 31 [read tools](#read-tools) | The read scopes for the data you request |
| `readwrite` | Reads plus 15 [write tools](#write-tools) | The relevant write scope and any reads described below |
| `full` | Reads, writes and six [deletion tools](#deleting-a-record) | Both read and delete scopes for the resource |

[Configure permissions](../README.md#mcp-permissions) separately from your Brewfather key. The server rejects unknown top-level arguments, including misspelled filters. Nested Brewfather fields inside recipe and inventory writes remain extensible.

Use JSON integers for limits and JSON booleans for filters. For example, send `{"limit":10,"inventory_exists":false}`. Calendar filters such as `as_of`, `start_date` and `end_date` require `YYYY-MM-DD`. [Sensor time filters](#batch-readings) accept Unix milliseconds or timestamps with a timezone.

## Read tools

[Inventory](#inventory) · [Recipes and batches](#recipes-and-batches) · [Filters](#filtering-and-pagination) · [Planning](#planning-and-inventory-reports) · [Recipe analysis](#recipe-analysis) · [Readings](#batch-readings) · [Fermentation](#fermentation-analysis) · [History](#brewing-history) · [Prompts](#brewing-assistant-prompts)

### Inventory

All inventory reads require `inventory.read` except the local category list. See [filters](#filtering-and-pagination) for optional arguments shared by lists and details.

| Tool | Example arguments | Result |
| --- | --- | --- |
| `list_inventory_categories` | `{}` | Four categories, without an API call. |
| `inventory_summary` | `{"limit":25}` | Up to 25 positive balances per category. |
| `list_fermentables` | `{"inventory_zero":true}` | Fermentables with exactly zero stock. |
| `get_fermentable_detail` | `{"identifier":"malt-1"}` | Details including supplier and available kilograms. |
| `list_hops` | `{"include":["year","origin"]}` | Hops with harvest year and origin as JSON. |
| `get_hop_detail` | `{"identifier":"hop-1"}` | Hop properties and available grams. |
| `list_yeasts` | `{"inventory_exists":false}` | Yeasts regardless of stock level. |
| `get_yeast_detail` | `{"identifier":"yeast-1"}` | Yeast properties and temperature range. |
| `list_misc_items` | `{"inventory_negative":true}` | Miscellaneous items with negative balances. |
| `get_misc_detail` | `{"item_id":"misc-1","include":"unit"}` | Selected fields including the item's unit. |

### Recipes and batches

Recipe reads require `recipes.read`. Batch, tracker and reading tools require `batches.read`. The tracker reports stage and step positions, timings and pause status when available.

| Tool | Example arguments | Result |
| --- | --- | --- |
| `list_recipes` | `{"limit":10,"order_by":"name","order_by_direction":"asc"}` | Ten recipes in name order. |
| `get_recipe_detail` | `{"recipe_id":"ipa"}` | Formatted recipe, ingredients, schedule and equipment. |
| `list_batches` | `{"status":"Fermenting","limit":5}` | Up to five fermenting batches. |
| `get_batch_detail` | `{"batch_id":"batch-1"}` | Batch schedule, measurements, targets and embedded recipe. |
| `get_batch_brewtracker` | `{"batch_id":"batch-1"}` | Brew-day progress and step guidance. |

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

**Buying ingredients.** The server adds up all additions and batches, then subtracts the stock for each matched item once. For example, two IPAs using 65 g of Citra each and a pale ale using 40 g need 170 g. With 50 g on hand, buy 120 g before rounding to pack sizes. A negative balance counts as zero usable stock. An ingredient absent from the recorded inventory has `item_id: null` and its full requirement appears on the list if the unit and amount are known. An existing item with unknown stock goes to `review`. If `complete` is `false`, resolve the flagged items before buying. See [matching rules and conversions](brewing-analysis.md#ingredient-matching).

**Reading the reports.** Both cover only positive balances. Omit `category` for all stock or choose `fermentables`, `hops`, `yeasts` or `miscs`. The [best-before date](https://docs.brewfather.app/inventory/hops) may be unavailable from the API. Missing or invalid dates appear in `unknown_dates`. Numeric inventory timestamps use UTC in reports and details. ISO dates keep their recorded calendar day. `later_count` covers dates beyond the window. Valuation multiplies each quantity by [`costPerAmount`](https://docs.brewfather.app/api/types) in the item's unit. It assumes one currency and leaves `currency` unset (`null`). An explicit zero price is valid. Missing or invalid costs and missing units leave `total_value` at `null`. Use `known_value` for the priced portion.

**Request budget.** Checks and shopping lists fetch each distinct recipe once. Search reads ingredients directly from recipe list pages. Planning scans all [inventory pages](https://docs.brewfather.app/api) in the categories used, including zero and negative balances. Each full page of 50 requires another request to establish the end. Large plans can exceed the [default 20 attempts](../README.md#optional-cache-and-request-settings). A failed scan returns an error. When combining recipes, keep them in one call so that shared stock is only deducted once.

### Recipe analysis

These five tools work in `readonly` mode and require `recipes.read`. Substitutions and inventory pricing also need `inventory.read`. Use IDs from `list_recipes`. All results include structured MCP data and JSON text. Decimal amounts and prices are strings.

| Tool | Example arguments | Result |
| --- | --- | --- |
| `analyze_recipe` | `{"recipe_id":"ipa"}` | Metrics, indexed additions and potential issues, including discrepancies with any saved style ranges. |
| `compare_recipes` | `{"recipe_id":"ipa","other_recipe_id":"ipa-v2"}` | Compares recorded batch sizes, metrics and ingredients. Deltas are the second value minus the first. |
| `scale_recipe` | `{"recipe_id":"ipa","target_batch_size_l":15}` | Previews proportional amounts for a target volume of at least 0.5 L. Preserves timings and temperatures. |
| `estimate_recipe_cost` | `{"recipe_id":"ipa","price_source":"inventory"}` | Ingredient costs per addition, category and liter. Defaults to saved `recipe` prices. |
| `suggest_ingredient_substitutions` | `{"recipe_id":"ipa","category":"hops","ingredient_index":0,"candidate_names":["Cascade"]}` | Searches positive stock for other lots, listed substitutes and optional named candidates. |

Start with `analyze_recipe` to find the zero-based index **within each category**. For example, the first boil addition and a dry hop of the same variety may have different indexes. Substitutions cover one addition at a time. Use `fermentables`, `hops`, `yeasts` or `miscs` as the category. Supply up to 50 `candidate_names` and a `limit` of 1–50 results (default 10). Review flavor, potency and availability for the rest of the recipe. No tool saves a scaled recipe, replaces an ingredient or deducts inventory.

Scaling 20 L to 15 L turns 40 g into 30 g. A fractional pack is flagged for review. Equipment losses, yeast requirements and hop utilization may change. The preview does not recalculate IBU. For costs, `known_cost` covers priced lines only. Missing or ambiguous prices leave `total_cost` and `cost_per_liter` at `null`. See [calculation details](brewing-analysis.md#recipe-analysis).

### Batch readings

`get_batch_readings` returns all matching readings as JSON, including device-specific fields. `get_batch_readings_summary` summarizes the latest ten by default. Both tools accept the following optional filters. Brewfather sends the full history in one request. The MCP applies the filters locally, then returns the latest `limit` matches in chronological order.

- `start_time` and `end_time` are inclusive Unix milliseconds or ISO 8601 timestamps with a timezone.
- `device_id` matches either `deviceId` or `id`. `reading_type` matches the source field `type`.
- Summary trends require at least three distinct timestamps from a single identifiable device or manual source. Each metric needs at least two valid samples. The conflict check includes every reading tied at the first displayed timestamp, even if the limit hides one of them. Blank device identifiers are ignored. If the summary includes multiple devices, narrow the filters first.
- Summary trends only compare the first and last valid values. A change of up to 0.002 SG or 0.5 °C in either direction is labeled stable. Use [fermentation analysis](#fermentation-analysis) for time windows, gaps and variation across all samples.
- For a single latest reading, use `get_batch_last_reading` to avoid downloading the history.

| Tool | Example arguments | Result |
| --- | --- | --- |
| `get_batch_last_reading` | `{"batch_id":"batch-1"}` | Latest reading, or a message when no reading exists. |
| `get_batch_readings` | `{"batch_id":"batch-1","device_id":"meter-1","limit":25}` | JSON readings from one device. |
| `get_batch_readings_summary` | `{"batch_id":"batch-1","limit":10}` | Recent observations and trends when available. |

To filter by date, pass these arguments to `get_batch_readings` or `get_batch_readings_summary`.

```json
{
  "batch_id": "your-batch-id",
  "start_time": "2026-01-01T00:00:00Z",
  "reading_type": "iSpindel",
  "limit": 25
}
```

### Fermentation analysis

Use `analyze_fermentation` with `batches.read` in any mode. Get the batch ID from `list_batches`. The tool reads the sensor history and the batch reference values. It returns one stream per source with gravity, temperature and pH trends, apparent attenuation, differences from target FG, stability and alerts.

| Tool | Example arguments | Result |
| --- | --- | --- |
| `analyze_fermentation` | `{"batch_id":"batch-1","window_hours":48,"max_gap_hours":12,"sg_tolerance":0.001}` | Per-source stability, trends, attenuation and alerts. |

The example shows the defaults. Both hour settings accept 1–720. The SG tolerance accepts 0–0.1. Use the optional [reading filters](#batch-readings) `device_id`, `reading_type`, `start_time` and `end_time`. For historical analysis, set `end_time` to the desired reference time, such as `2026-12-29T12:00:00Z`. The default is now. No matches produce an empty `streams` list.

In `get_batch_detail`, an OG, FG or ABV value labeled `(target)` is an estimate displayed when a measurement is missing. ABV, attenuation and efficiency differences are in percentage points (`pp`). The signed `sg_above_target` is the latest valid SG minus the target FG. Check `target_fg_source` to see which field supplied the target. Missing measured OG leaves apparent attenuation unknown.

Read `stability.stable` together with `stability.reason`. A value of `true` means the SG range stayed within tolerance over the window. A value of `false` means the range exceeded tolerance. A value of `null` means there is insufficient reliable evidence. Stable readings alone cannot confirm that fermentation is complete. See [window rules and anomaly thresholds](brewing-analysis.md#fermentation-analysis).

### Brewing history

Both tools require [`batches.read`](https://docs.brewfather.app/api#batches) and work in all modes. Use IDs from `list_batches`. Results are available as structured MCP data and JSON text.

| Tool | Example arguments | Result |
| --- | --- | --- |
| `analyze_brewing_history` | `{"recipe_id":"ipa","start_date":"2025-01-01","end_date":"2025-12-31","group_by":"month","include_archived":false}` | Overall and chronological statistics, exclusions and the five most recent dated batches. |
| `compare_batches` | `{"batch_id":"batch-1","other_batch_id":"batch-2"}` | Measurements, targets, their sources and deviations for two distinct batches in any status. `measured_change` is the second measurement minus the first. |

Start with `{}` for annual statistics across completed batches with measurements. Set `group_by` to `month`, `year` or `none`. Use `include_archived: true` to also consider archived batches. Date bounds apply to the brew day in UTC and include both endpoints. Without bounds, undated batches contribute only to the overall figures. Recipe filtering uses the recorded ID. A matching name alone cannot identify a recipe.

Each metric reports its own `measured_count` and `paired_count`. A missing target still allows a measurement into the average. Only complete pairs contribute to deviations. For example, efficiencies of 70% and 74% against a 72% target yield a mean signed deviation of zero and a mean absolute deviation of two percentage points. Missing evidence yields `null`. Volume totals cover measured liters only.

The server reads selected fields in pages of 50. Date and recipe filters apply locally. A request failure or exhausted [budget](../README.md#optional-cache-and-request-settings) stops the report. See the [history rules](brewing-analysis.md#brewing-history) for units, exclusions and cache behavior.

### Brewing assistant prompts

Open the prompt picker in an MCP client that supports prompts, or use `prompts/list` and `prompts/get`. Prompt arguments are strings. Replace the example IDs with your own. The client follows the instructions and can request the named read tools. Rendering a prompt makes no Brewfather requests. Use `readonly` to enforce read access at the server.

| Prompt | Example arguments | Guidance |
| --- | --- | --- |
| `suggest_beer_styles` | `{}` | Suggest BJCP styles from available ingredients and explain what is missing. |
| `recommend_next_brew` | `{}` | Rank up to three saved recipes by stock, shortages and best-before dates. |
| `plan_brew_day` | `{"recipe_id":"ipa","batches":"2"}` | Prepare a timed checklist per batch, a combined shopping list and possible substitutions. The optional count defaults to one and accepts 1–100. |
| `review_brewing_performance` | `{"recipe_id":"ipa"}` | Review monthly deviations and suggest a measurable experiment. Omit the recipe ID for a general review. |
| `review_fermentation` | `{"batch_id":"batch-1"}` | Interpret each sensor independently and identify readings that need checking. |

The style prompt uses `inventory.read`. Choosing or planning a recipe needs both `inventory.read` and `recipes.read`. The two review prompts use `batches.read`. Recommendations depend on your client and the available records. Check unknown stock and unresolved matches before buying. Any changes require a separate request and explicit approval.

## Write tools

These calls change data in Brewfather. Check the target ID and values before approving a write. Use the documented argument names. Unknown top-level tool arguments are rejected. Send JSON booleans for `confirm` and `replace_ingredients`. Use JSON `null` to clear measurements. A quoted `"null"` is rejected.

### Recipes

Both tools require `recipes.write`. Copying a recipe or appending ingredients also requires `recipes.read`.

| Tool | Example arguments | Effect |
| --- | --- | --- |
| `create_recipe` | `{"source_recipe_id":"ipa","recipe":{"name":"IPA trial"}}` | Copy the source with a new name. Omit `source_recipe_id` to start from scratch. |
| `update_recipe` | `{"recipe_id":"ipa","changes":{"boilTime":60}}` | Set the boil time to 60 minutes. |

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

### Ingredients and stock

These tools require `inventory.write`. Use kilograms for fermentables, grams for hops and the configured stock unit for yeasts and miscellaneous supplies.

| Tool | Example arguments | Effect |
| --- | --- | --- |
| `create_fermentable` | `{"item":{"name":"Pale malt","type":"Grain","inventory":5}}` | Add malt with 5 kg in stock. |
| `update_fermentable` | `{"item_id":"malt-1","changes":{"supplier":"Example Maltings"}}` | Edit supplier. |
| `update_fermentable_inventory` | `{"item_id":"malt-1","inventory_adjust":-0.5}` | Subtract 500 g. |
| `create_hop` | `{"item":{"name":"Cascade","type":"Pellet","alpha":5.5,"inventory":100}}` | Add 100 g of Cascade. |
| `update_hop` | `{"item_id":"hop-1","changes":{"alpha":5.8,"year":2026,"inventory_adjust":50}}` | Edit a lot and add 50 g. |
| `update_hop_inventory` | `{"item_id":"hop-1","inventory_adjust":-35}` | Subtract 35 g. |
| `create_yeast` | `{"item":{"name":"House ale","type":"Ale","unit":"pkg","inventory":2}}` | Add two packs of yeast. |
| `update_yeast` | `{"item_id":"yeast-1","changes":{"attenuation":78}}` | Set attenuation to 78%. |
| `update_yeast_inventory` | `{"item_id":"yeast-1","inventory_amount":1}` | Set the balance to one configured unit. |
| `create_misc` | `{"item":{"name":"Gypsum","type":"Water Agent","unit":"g","inventory":100}}` | Add 100 g of gypsum. |
| `update_misc` | `{"item_id":"misc-1","changes":{"notes":"For mash water"}}` | Edit notes. |
| `update_misc_inventory` | `{"item_id":"misc-1","inventory_amount":0}` | Set the balance to zero. |

Create tools take an `item` object and return the new ID. Edit tools take `item_id` and `changes`. Send Brewfather field names and numbers without unit suffixes. Stock values also accept finite decimal strings such as `"-0.5"`. Digit separators, booleans and values such as `"5kg"` are rejected before the request. Root fields starting with `_` and server timestamps are excluded from writes.

For stock-only tools, supply exactly one of `inventory_amount` (new absolute level, including zero) or `inventory_adjust` (signed change). For example, `update_hop_inventory` with `{"item_id":"your-hop-id","inventory_adjust":-35}` deducts 35 g. In a combined edit, use `changes.inventory` for the absolute level or `changes.inventory_adjust` for the adjustment.

If a write times out or returns an unexpected success response, check Brewfather before repeating it. Repeating a creation, append or stock adjustment can apply the change twice.

### Batches

Requires `batches.write`.

| Tool | Example arguments | Effect |
| --- | --- | --- |
| `update_batch` | `{"batch_id":"batch-1","status":"Fermenting","measuredOg":1.052}` | Change status and record the measured original gravity. |

For `update_batch`, supply `batch_id` and only fields you want to change. **An explicit JSON `null` clears that measurement.** Omitted fields are left unchanged. For example, `{"batch_id":"your-batch-id","measuredFg":null}` removes the final gravity measurement. Status cannot be cleared.

| Fields | Accepted values |
| --- | --- |
| `status` | Same six states as `list_batches` |
| `measuredMashPh` | 0–14 |
| `measuredFirstWortGravity`, `measuredPreBoilGravity`, `measuredPostBoilGravity`, `measuredOg`, `measuredFg` | 0.1–1.9 SG |
| `measuredBoilSize`, `measuredKettleSize`, `measuredFermenterTopUp`, `measuredBatchSize`, `measuredBottlingSize` | Liters, zero or greater |
| `carbonationTemp` | −50 to 100 °C |

## Deleting a record

Keep `BREWFATHER_MCP_MODE=readwrite` to disable deletion. To enable it, set `BREWFATHER_MCP_MODE=full` in `.env`, restart the server and reconnect. Grant the relevant [Brewfather scopes](https://docs.brewfather.app/api#scopes). A write scope alone cannot delete records. The server needs read access to preview and recheck the target.

| Tool | Preview arguments | Required scopes |
| --- | --- | --- |
| `delete_recipe` | `{"recipe_id":"ipa"}` | `recipes.read` and `recipes.delete` |
| `delete_batch` | `{"batch_id":"batch-1"}` | `batches.read` and `batches.delete` |
| `delete_fermentable` | `{"item_id":"malt-1"}` | `inventory.read` and `inventory.delete` |
| `delete_hop` | `{"item_id":"hop-1"}` | `inventory.read` and `inventory.delete` |
| `delete_yeast` | `{"item_id":"yeast-1"}` | `inventory.read` and `inventory.delete` |
| `delete_misc` | `{"item_id":"misc-1"}` | `inventory.read` and `inventory.delete` |

**Require manual approval in your MCP client for every confirmation call.** The server checks that the same session obtained a preview. It cannot verify who approved the second call. Delete tools remove an entire record. To mark an ingredient as out of stock, set `inventory_amount` to zero instead.

1. Call the tool with the ID alone. For example, preview a recipe with `delete_recipe` and `{"recipe_id":"your-recipe-id"}`. The result includes `status: confirmation_required`, a preview and a single-use token. Nothing has been deleted.
2. Check the type, ID and name with the user. To cancel, stop here. A new preview replaces the previous token and cancels an older confirmation still waiting for its recheck. A DELETE already sent cannot be recalled. The token expires after five minutes. Over Streamable HTTP, preserve the [session ID or preview cookie](architecture.md#sdk-and-session-lifetime) for the next call.
3. Only after explicit user approval, call the same tool in the same MCP session with the same ID and the returned token.

```json
{
  "recipe_id": "your-recipe-id",
  "confirm": true,
  "confirmation_token": "token-from-the-preview"
}
```

The server reads the record again and cancels if it changed. The comparison ignores JSON object key order and distinguishes booleans from numbers, including inside nested lists. The recheck and deletion are separate API requests, so avoid concurrent edits. A valid confirmation consumes the token even if the request fails. The MCP never automatically retries a DELETE. If the outcome is uncertain, check Brewfather before starting again.
