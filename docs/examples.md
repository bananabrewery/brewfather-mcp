# Worked examples

[Configure Brewfather](../README.md#configure-brewfather) with `readonly` access and connect your MCP client. Ask the questions below in chat or select a [guided prompt](tools.md#brewing-assistant-prompts). All quantities, dates and IDs here are illustrative. Find your IDs with `list_recipes` and `list_batches`.

## Choose a recipe for this weekend

> What can I brew with what I have? Favor hops with a best-before date in the next 30 days. Show me anything I need to check in the freezer.

Start with `recommend_next_brew`. Ask for the `inventory_expiration_report` for hops and the `find_brewable_recipes` results. If the search returns `next_start_after`, use that value as `start_after` to continue through the library.

Suppose two lots of Cascade share a name and the recipe gives no year or ID. Ask for `check_recipe_inventory` on the shortlisted recipe and inspect `review`. Check the labels before counting either lot. Stock past its best-before date still contributes to the quantity calculation. A missing date leaves freshness unknown.

If none of your saved recipes fit, try `suggest_beer_styles` for ideas based on your ingredients.

## Buy for three brews in one trip

> Plan two batches of my house IPA and one pale ale. Combine the shopping list, flag uncertain quantities and leave my stock unchanged.

Use `plan_brew_day` with `{"recipe_id":"ipa","batches":"2"}` for the IPA schedule. For the shopping list, pass all three batches together to `generate_shopping_list`.

```json
{"recipe_ids":["ipa","pale","ipa"]}
```

Assume both recipes use the same Citra lot. Each IPA needs 65 g and each pale ale needs 40 g. Starting with the 80 g from the [README example](../README.md), the result depends on the plan.

| Plan | Citra needed | Available | Buy |
| --- | ---: | ---: | ---: |
| One IPA | 65 g | 80 g | 0 g |
| One IPA and one pale ale | 105 g | 80 g | 25 g |
| Two IPAs and one pale ale | 170 g | 80 g | **90 g** |

Each row is a separate plan. If the shop sells 50 g packs, two packs cover the last row with 10 g left over. Check `complete` and resolve any entries in `review` before ordering. [How shared stock works](brewing-analysis.md#shared-stock-and-shortages)

## Price a smaller batch and consider a replacement

> Preview my 20 L IPA at 15 L. Show me any fractional packages. Separately, price the saved recipe from inventory and find a replacement for the first boil hop.

- `scale_recipe` multiplies quantities by 0.75. One pack becomes 0.75 packs in the preview. Check the pitch rate before choosing how much yeast to use.
- `estimate_recipe_cost` with `price_source` set to `inventory` prices the saved 20 L recipe. Scaling a preview leaves that recipe unchanged. Ask which additions are missing prices before relying on the subtotal.
- Find the boil addition's index with `analyze_recipe`, then use `suggest_ingredient_substitutions`. Replacing 20 g at 12% alpha with hops at 8% gives 30 g for equal alpha acid mass. Check bitterness and aroma before changing the recipe.

[Recipe analysis and assumptions](brewing-analysis.md#recipe-analysis)

## Check a fermentation with missing readings

> Has gravity held steady over the last 48 hours? Show each device separately and explain any gaps.

Run `review_fermentation` for the batch. Suppose one identified sensor reports 1.013, 1.012, 1.012, 1.012 and 1.012 at 12-hour intervals ending now. The range is 0.001 SG, within the default tolerance. With measured OG of 1.060, apparent attenuation is 80%.

If the middle reading is missing, the 24-hour gap exceeds the default 12-hour maximum. Expect `stability.stable` to be `null`. Ask for `get_batch_readings` filtered to that device and check the timestamps. Even a stable series alone cannot establish that fermentation is complete.

[Stability rules and alerts](brewing-analysis.md#fermentation-analysis)

## Investigate a recurring efficiency miss

> For my house IPA, compare measured brewhouse efficiency with the saved targets by month. How often do we have both numbers? Which two batches should I inspect?

Use `review_brewing_performance` with the recipe ID. Look at `paired_count` for efficiency. If two batches measured 70% and 74% against targets of 72%, the signed deviations cancel out. The mean absolute deviation is still **2 percentage points**.

Choose two IDs from `recent` and use `compare_batches` to check their measured volumes and gravity alongside efficiency. The report covers the entire filtered period. The recent list shows up to five dated batches. Record one process change for the next brew and compare again.

[History filters and statistics](brewing-analysis.md#brewing-history)
