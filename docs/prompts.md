# Five guided prompts

[← Documentation](README.md) · [Conversations](examples.md) · [Argument reference](tools.md#brewing-assistant-prompts)

Open your client's prompt picker or use `prompts/list` and `prompts/get`. Prompt arguments are **strings**. If your client lacks a picker, paste the question into chat. The replies below use invented records. Rendering the prompt makes no API requests. The client can then call read tools.

> [!TIP]
> Use [`readonly` mode](security.md) to enforce the same boundary on the server. Replace `ipa` and `batch-042` with IDs from `list_recipes` or `list_batches`.

## suggest_beer_styles

🌾 **Find a style from your inventory** · `inventory.read` · `{}`

> Which three beer styles fit my ingredients best? Tell me what I'd have to buy for each.

**Example reply** · I’d start with American Pale Ale. You have pale malt, Cascade and an American ale yeast. For a stout, check the roasted malt first. For a wheat beer, you’d need wheat malt.

Expect style ideas grounded in available ingredients. Treat each as a starting point for a recipe. Check [lot matching](brewing-analysis.md#ingredient-matching) before relying on the quantities.

## recommend_next_brew

🍺 **Pick a saved recipe** · `inventory.read` + `recipes.read` · `{}`

> Which of my saved recipes could I brew this weekend? Favor lots approaching their best-before dates.

**Example reply** · The House IPA uses 65 g of the 80 g Citra lot due in 12 days. Pale Ale works too. Check which Cascade lot the bitter uses before counting it as a third option.

Expect up to three options with separate shortages and review flags. Check how many recipes were scanned and whether another page exists. [See the shortlist →](examples.md#choose-a-recipe-for-this-weekend)

## plan_brew_day

🛒 **Prepare a checklist** · `inventory.read` + `recipes.read`

```json
{"recipe_id":"ipa","batches":"2"}
```

> Schedule two brews of my IPA. Give me the additions for each batch and one shopping list for both.

**Example reply** · Weigh out 65 g of Citra for each brew. You have 80 g, so buy 50 g more. Keep the two portions separate for the additions on each schedule.

The optional batch count defaults to `"1"` and accepts `"1"` through `"100"`. Check amounts per batch against the combined purchase total. Use one `generate_shopping_list` call to include other recipes. [See the combined order →](examples.md#buy-for-three-brews-in-one-trip)

## review_fermentation

🧪 **Check each sensor** · `batches.read` · `{"batch_id":"batch-042"}`

> Which sensors have enough readings to judge gravity stability? Flag gaps and conflicting values.

**Example reply** · Sensor A stayed within 0.001 SG over 48 hours. Sensor B missed a reading. Its longest gap is twice the allowed 12 hours.

Look for the latest timestamp, gravity range and temperature changes per device. Confirm gaps manually before acting. [Compare two sensors →](examples.md#check-a-fermentation-with-missing-readings)

## review_brewing_performance

📊 **Compare batches over time** · `batches.read` · `{"recipe_id":"ipa"}`

> Which measurements drifted furthest from target? Suggest one change I can measure next time.

**Example reply** · Your two March batches missed efficiency by two percentage points in opposite directions. On the next brew, check the volume scale against a measured fill before comparing efficiency again.

Omit the recipe ID to include all recipes. Look for measured and paired sample counts alongside monthly deviations. [Interpret an average →](examples.md#investigate-a-recurring-efficiency-miss)

---

[Explore all 52 tools →](tools.md) · [Review permissions](security.md)
