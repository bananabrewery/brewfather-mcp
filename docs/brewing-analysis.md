# Brewing analysis

Use this guide to understand how the server calculates a result. The [tool reference](tools.md) covers arguments and permissions. The [worked examples](examples.md) show how to interpret the results.

[← Documentation](README.md) · [Ingredient matching](#ingredient-matching) · [Recipe analysis](#recipe-analysis) · [Fermentation](#fermentation-analysis) · [History](#brewing-history)

## Ingredient matching

Two hop lots can share a name and differ in harvest year. The server checks identity first, then calculates quantities for the selected lot.

```mermaid
flowchart TD
    Item["Recipe addition"] --> ID{"Explicit ID?"}
    ID -->|Yes| Check{"ID, name and known attributes agree?"}
    Check -->|Yes| Selected["Match by ID"]
    Check -->|No| Named{"Same name in category?"}
    ID -->|No| Candidates{"Compatible name matches?"}
    Candidates -->|One| Unique["Match by name"]
    Candidates -->|Several| Review["Ambiguous · review lots"]
    Candidates -->|None| Named
    Named -->|Yes| Conflict["Conflict · review identity"]
    Named -->|No| Missing["Missing"]
    Selected --> Units["Check quantity, units and balance"]
    Unique --> Units
    classDef focus fill:#1B202D,color:#C1B75E,stroke:#C1B75E,stroke-width:2px
    class Units focus
```

<details>
<summary>Python example · Match 1,200 mg of salt against stock in grams</summary>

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

Here the required quantity is 1.2 g and the available stock is 2 g. Decimal quantities serialize as strings.

</details>

`match_recipe(recipe)` returns one result per addition, retaining repeated additions. The [planning tools](tools.md#planning-and-inventory-reports) aggregate quantities and deduct shared balances once per plan. They leave ambiguous lots for review and never change stock.

| Status | Meaning |
| --- | --- |
| `id` | The supplied ID, normalized name and known identifying attributes agree within one category. |
| `name` | An addition without an ID has one compatible name candidate. |
| `ambiguous` | Multiple candidates remain. No lot is selected. |
| `conflict` | Explicit ID or known attributes conflict with the inventory. No silent relinking occurs. |
| `missing` | No candidate appears in the supplied category. |

Name comparison normalizes Unicode, case and whitespace. Punctuation and accents remain significant. Only attributes supplied on both sides can rule out a candidate. An ID or name match alone does not establish sufficient stock. Missing inventory stays unknown, zero and negative balances remain distinct, and missing quantities or incompatible units leave `required` unset with an explicit `issue`.

Fermentables use kg and hops use g. Yeasts and miscellaneous ingredients use their configured units. `convert_amount` supports mg, g, kg, oz and lb by mass, and ml and l by volume. Mass factors follow [NIST conversion tables](https://nvlpubs.nist.gov/nistpubs/Legacy/SP/nistspecialpublication1020-1.pdf#page=17). Packages, items, drops, billion cells and measures without a specified volume convention compare only to the same unit. The code never assumes density, package size or an imperial versus US convention.

### Shared stock and shortages

> [!TIP]
> Two IPAs at 65 g of Citra each plus a pale ale at 40 g need 170 g. With 80 g in stock, buy **90 g**. [Walk through the shopping list](examples.md#buy-for-three-brews-in-one-trip).

For each matched inventory item, multiply every addition by the number of batches and sum the demand across recipes. The server sums compatible masses in grams and volumes in milliliters before converting back to the inventory unit. This avoids rounding errors from repeated conversions.

- **To buy** = `max(0, total required − max(0, available))`. The plan never changes the recorded balance.
- **Missing ingredient** means the full requirement is needed if its amount and unit are known. An existing item with unknown stock needs review.
- **Best-before dates** trigger a review when a matched lot has a positive balance and a date in the past. That balance still enters the arithmetic. Review flagged lots before buying.
- **Valuation** multiplies each positive balance by its price per inventory unit. A zero price is valid. Missing units or invalid prices leave the full value unknown.

## Recipe analysis

The five [recipe tools](tools.md#recipe-analysis) read selected fields from the [Brewfather v2 API](https://docs.brewfather.app/api). They share the same recipe projection and cache. Comparing two recipes fetches both concurrently. Inventory pricing and substitutions use paginated snapshots within the usual request budget. A failed request stops the calculation.

- **Diagnostics** report missing or nonpositive volume and amounts, empty recipes, missing units, negative times, efficiency outside 35–100%, invalid alpha percentages, FG above OG and boil additions longer than the boil. Style checks use only the saved OG, FG, ABV, IBU and color bounds that are present. An empty issue list cannot validate missing style data.
- **Comparison** uses the saved volumes, minutes, percentages, SG, IBU and SRM. An unavailable metric has no delta. Ingredient identity includes category, ID, normalized name and identifying attributes. Compatible mass and volume units are converted before comparison. Unchanged repetitions cancel out before changed quantities are paired. An explicit `timeUnit` takes precedence. Without it, `timeIsDays` or dry hopping implies days and other additions use minutes. Durations are compared in minutes. Different schedules, temperatures or alpha percentages appear as removals and additions.
- **Scaling** multiplies each recorded amount by target liters divided by saved liters. Times and temperatures stay unchanged. A missing amount, negative amount or absent unit leaves the scaled amount unknown. Review fractional packages, items and drops. Check the original issue list before using the preview.
- **Cost** uses the selected source exclusively. The default uses [`costPerAmount`](https://docs.brewfather.app/api/types) on each recipe addition. Inventory pricing requires a unique compatible match and converts each quantity to the inventory unit. The calculation charges the full quantity even when stock is zero or already paid for. A recorded zero price is valid. Zero additions are skipped. No priced demand or incomplete pricing leaves the total unknown. Pricing assumes one currency and excludes labor, energy, shipping and packaging costs outside the ingredient list.
- **Alternatives** use the original addition, its unambiguous inventory match and optional `candidate_names` (up to 50). The optional `substitutes` field may be absent. Lists and names separated by commas, semicolons or newlines are supported. Names are matched exactly after normalization. The original linked record, nonpositive balances, incompatible units and past best-before dates are excluded. Candidates covering the addition rank first, followed by same-name lots and earlier known dates. Use `limit` from 1 to 50, default 10. For boil hops with valid positive alpha percentages, the estimate preserves alpha acid mass by multiplying the original grams by original alpha divided by candidate alpha. Other replacements use equal quantities in compatible units as a starting point for review. These are candidates, with no guarantee of equivalent bitterness, flavor or potency.

## Fermentation analysis

[Compare two sensors with identical final readings and different gaps →](examples.md#check-a-fermentation-with-missing-readings)

[Analyze a batch](tools.md#fermentation-analysis) using the live [readings](https://docs.brewfather.app/api/types) and a cacheable batch projection. Each call fetches fresh history. Optional time bounds are inclusive. Output timestamps are Unix milliseconds.

- Group by reading type and the first available identity in the order `deviceId`, `id`, `name`. Identical names without identifiers may refer to different devices. Unidentified readings of the same type share a group. Only manual entries can establish stability without an identity.
- Sort by time and collapse identical simultaneous values per metric. Exclude conflicting simultaneous values, nonfinite numbers, SG outside 0.1–1.9 and pH outside 0–14. Trends cover the entire filtered interval. Daily averages use endpoint change divided by elapsed days. One sample has no rate.
- Calculate [apparent attenuation](https://beersmith.com/blog/2010/09/07/apparent-and-real-attenuation-for-beer-brewers-part-1/) as `100 × (measuredOg − latest SG) / (measuredOg − 1)`. The measured OG must be greater than 1 and at most 1.9. A recipe estimate never supplies the original measurement. For the target, take the first valid SG from [`estimatedFg`](https://docs.brewfather.app/api/types), legacy batch `fg` and `recipe.fg`. The output identifies the field in `target_fg_source`. With no valid target, both the source and the signed difference are null.
- Stability uses the latest valid SG and the closest sample at or before the window boundary. Require at least three distinct timestamps spanning the full window, no invalid or conflicting SG in that interval, no excessive gap and a recent last reading. Both `window_hours` and `max_gap_hours` accept 1–720 hours. Compare maximum minus minimum SG to `sg_tolerance` (0–0.1 inclusive). The defaults are 48 hours, 12 hours and 0.001 SG.
- Alerts are review heuristics. They count adjacent SG rises over 0.003, absolute SG jumps of at least 0.010 and temperature jumps of at least 3 °C. The two jump tests require at most one hour between readings. Alerts also report stale or gapped SG, invalid or conflicting values, unidentified sensors and latest SG above measured OG. Each alert includes a count and its latest timestamp.

## Brewing history

[History and comparisons](tools.md#brewing-history) use [batch fields](https://docs.brewfather.app/api/types#batch-object) with `batches.read`. Targets come from the saved batch and its embedded recipe. Editing the current recipe in the library cannot retroactively change the selected targets.

- **Eligibility.** The default query requests `Completed`. With `include_archived`, the server reads all statuses and keeps `Completed` and `Archived`. Archived status alone does not establish that a brew was finished. Both require at least one valid measurement below. `compare_batches` accepts any two distinct batch IDs, including unfinished batches, and reports their statuses.
- **Filters.** The first applicable exclusion wins in this order — status, recipe ID, missing date when bounded, outside date range, no measurements. Thus `scanned` equals the sum of exclusions and `overall.batches`. The recipe ID comes from `recipeId` when present, otherwise `recipe._id`. Missing IDs never match a specific recipe. Check the recorded ID when comparing recipe versions.
- **Time.** Brew dates are UTC calendar days from `brewDate` in Unix milliseconds. Optional dates are inclusive. Unknown dates count in `undated_included` only for an unbounded query. Nonempty periods appear oldest first. `recent` contains up to five dated batches, newest first, with descending ID breaking timestamp ties.
- **Statistics.** Each batch gets equal weight. For each metric, `measured_mean` uses all valid measurements. The signed and absolute mean deviations use only measurements with a valid target from that batch. The signed difference is measured minus target. `measured_change` compares the second batch to the first, regardless of date. Percentage differences are percentage points. No samples gives a zero count and null values. `measured_volume_l` sums known fermenter volumes. The measured count of `batch_size_l` tells you how many batches contributed to that total.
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

---

[Worked examples →](examples.md) · [Tool reference](tools.md)
