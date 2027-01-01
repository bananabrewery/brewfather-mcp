# Worked examples

[← Documentation](README.md) · [Guided prompts](prompts.md) · [Tool reference](tools.md)

These conversations use **invented records** and [read-only access](security.md). Each answer illustrates how an assistant might summarize a tool result. Expand the details for the underlying arguments or selected response fields. Find your own IDs with `list_recipes` and `list_batches`.

[Weekend plans](#choose-a-recipe-for-this-weekend) · [Shopping](#buy-for-three-brews-in-one-trip) · [Scaling](#price-a-smaller-batch-and-consider-a-replacement) · [Fermentation](#check-a-fermentation-with-missing-readings) · [History](#investigate-a-recurring-efficiency-miss)

## Choose a recipe for this weekend

> **You** · What can I brew with what I have? Favor hops with a best-before date in the next 30 days. Show me anything I need to check in the freezer.

**🌾 Assistant** · I'd start with the **House IPA**. It uses 65 g of the 80 g Citra lot due in 12 days. The rest of the ingredients are in stock.

| Alternative | Result | What to check |
| --- | --- | --- |
| House IPA | ✅ Enough stock | Check the Citra bag before brewing. |
| Pale Ale | ✅ Enough stock | Uses 40 g from that same bag. |
| Cascade Bitter | ⚠️ Review | Two Cascade lots match. Check the harvest year and lot ID. |

These are separate choices. Brewing both of the first two recipes would leave you **25 g short**.

<details>
<summary>How the assistant checks availability</summary>

Start with [`recommend_next_brew`](prompts.md#recommend_next_brew). Use `find_brewable_recipes` and pass `next_start_after` as `start_after` to continue if more recipes are available. Compare dated lots with `inventory_expiration_report`, then check `review` on `check_recipe_inventory` for each finalist. A past date still contributes to the quantity calculation. An absent date leaves freshness unknown.

If none of the recipes fit, try [`suggest_beer_styles`](prompts.md#suggest_beer_styles).

</details>

## Buy for three brews in one trip

> **You** · Make that two batches of House IPA and one Pale Ale. Combine the shopping list and leave my stock unchanged.

**🛒 Assistant** · Buy **90 g of Citra**. If your shop sells 50 g packs, two packs leave **10 g** after all three brews.

![Two IPAs use 65 g each and the pale ale uses 40 g. Of 170 g required, 80 g are in stock and 90 g are missing.](assets/examples/citra.svg)

| Plan | Citra needed | Available | Buy |
| --- | ---: | ---: | ---: |
| One IPA | 65 g | 80 g | 0 g |
| One IPA and one pale ale | 105 g | 80 g | 25 g |
| Two IPAs and one pale ale | 170 g | 80 g | **90 g** |

✅ No unresolved matches in this example. The tool leaves inventory unchanged. Pack rounding is the assistant's suggestion.

<details>
<summary>View the shopping list request and selected response fields</summary>

For the IPA schedule, start with [`plan_brew_day`](prompts.md#plan_brew_day). Pass all batches in a single [`generate_shopping_list`](tools.md#planning-and-inventory-reports) call. Each repeated ID adds a batch.

```json
{"recipe_ids":["ipa","pale","ipa"]}
```

**Selected result fields** · Decimal quantities are strings.

```json
{
  "items": [
    {
      "name": "Citra",
      "unit": "g",
      "required": "170",
      "available": "80",
      "to_buy": "90",
      "by_recipe": {"ipa": "130", "pale": "40"}
    }
  ],
  "review": [],
  "complete": true
}
```

If `complete` is false, resolve `review` before ordering. [How shared stock works](brewing-analysis.md#shared-stock-and-shortages)

</details>

## Price a smaller batch and consider a replacement

> **You** · Preview my 20 L IPA at 15 L. Flag fractional packs, price the saved recipe and suggest a replacement for the first boil hop.

**🍺 Assistant** · The smaller batch uses **75%** of each recorded amount. The saved recipe stays at 20 L.

| Addition | Saved 20 L | Preview 15 L |
| --- | ---: | ---: |
| Pale malt | 5 kg | 3.75 kg |
| First boil hop | 20 g | 15 g |
| Yeast | 1 pack | ⚠️ 0.75 packs |

The saved batch costs **32.00**, or **1.60 per liter**, assuming complete prices in a single currency. Check the yeast pitch rate before opening a pack.

For the **saved** boil addition, 20 g at 12% alpha and 30 g at 8% supply the same alpha acid mass. Check bitterness and aroma before substituting.

<details>
<summary>View the three separate read operations</summary>

| Tool | Example arguments |
| --- | --- |
| `scale_recipe` | `{"recipe_id":"ipa","target_batch_size_l":15}` |
| `estimate_recipe_cost` | `{"recipe_id":"ipa","price_source":"inventory"}` |
| `suggest_ingredient_substitutions` | `{"recipe_id":"ipa","category":"hops","ingredient_index":0,"candidate_names":["Cascade"]}` |

Find the zero-based hop index with `analyze_recipe` first. If any price is missing, report the known subtotal and the gaps. A preview never changes which recipe the pricing tool reads. [Calculation rules](brewing-analysis.md#recipe-analysis)

</details>

## Check a fermentation with missing readings

> **You** · Has my House IPA held steady for 48 hours? Check each device separately.

**🧪 Assistant** · Sensor A is **within tolerance**. Sensor B has a **24-hour gap**, so I can't establish stability for that device.

![Sensor A measured 1.013, then 1.012 four times at 12-hour intervals. The range is 0.001 SG.](assets/examples/gravity.svg)

| Batch 042 · House IPA | Sensor A | Sensor B |
| --- | ---: | ---: |
| Measured OG | 1.060 | 1.060 |
| Latest SG | 1.012 | 1.012 |
| Target FG | 1.012 | 1.012 |
| Apparent attenuation | 80% | 80% |
| Longest gap | 12 h | 24 h |
| Stability | ✅ Within tolerance | ⚠️ Insufficient evidence |

> [!WARNING]
> Stable readings alone cannot confirm that fermentation is complete. Check the timestamps and take a manual reading if needed.

<details>
<summary>Compare the two stability results</summary>

Use [`review_fermentation`](prompts.md#review_fermentation) or call `analyze_fermentation` with these settings.

```json
{"batch_id":"batch-042","window_hours":48,"max_gap_hours":12,"sg_tolerance":0.001}
```

**Selected fields from `streams`** · Both series end now. Removing the middle reading leaves B without reliable coverage.

```json
[
  {"source":"A","stability":{"stable":true,"reason":"within_tolerance","range_sg":0.001}},
  {"source":"B","stability":{"stable":null,"reason":"gap","largest_gap_hours":24}}
]
```

Use `get_batch_readings` filtered by device to inspect the timestamps. [Stability rules and alerts](brewing-analysis.md#fermentation-analysis)

</details>

## Investigate a recurring efficiency miss

> **You** · Did my IPA batches hit their brewhouse efficiency targets in March?

**📊 Assistant** · The monthly average hit the target, but **both batches missed it by two percentage points**.

| Batch | Measured | Target | Difference |
| --- | ---: | ---: | ---: |
| IPA #041 | 70% | 72% | −2 pp |
| IPA #042 | 74% | 72% | +2 pp |

Two batches had both a measurement and a target. Their signed deviations cancel out. Their mean **absolute** deviation is 2 pp. I'd compare measured volumes and gravity for these two batches before changing the recipe.

<details>
<summary>Reproduce the comparison</summary>

Start with `review_brewing_performance` for the recipe. Check `paired_count` for efficiency. The report covers the full filtered period, while `recent` shows up to five dated batches. Pass two IDs to `compare_batches`, older first. Record one process change and compare again after the next brew. [History filters and statistics](brewing-analysis.md#brewing-history)

</details>

---

[Try a guided prompt →](prompts.md) · [Browse the tools](tools.md)
