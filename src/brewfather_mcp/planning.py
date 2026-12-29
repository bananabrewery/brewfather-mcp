"""Plan recorded recipe additions without reserving or modifying stock."""

from collections import Counter
from datetime import date
from decimal import Decimal
from typing import Literal

from pydantic import BaseModel, Field

from .api import BrewfatherClient
from .ingredients import RecipeNeeds, identifying_fields, unmatched_key
from .stock import InventorySnapshot, best_before_date
from .types.inventory import InventoryCategory
from .units import UnitError, base_unit, convert_amount, ingredient_unit
from .utils import parallel


class PlannedRecipe(BaseModel):
    recipe_id: str
    name: str
    batches: int


class Requirement(BaseModel):
    category: InventoryCategory
    name: str
    attributes: dict[str, str | int]
    item_id: str | None
    unit: str
    required: Decimal
    available: Decimal
    to_buy: Decimal
    by_recipe: dict[str, Decimal]
    best_before: date | None


class Candidate(BaseModel):
    item_id: str
    name: str
    attributes: dict[str, str | int]
    available: Decimal | None
    unit: str | None
    best_before: date | None


class Review(BaseModel):
    recipe_id: str
    reason: Literal[
        "empty_recipe",
        "ambiguous",
        "conflict",
        "missing_amount",
        "incompatible_unit",
        "unknown_stock",
        "past_best_before",
    ]
    category: InventoryCategory | None = None
    ingredient: str | None = None
    amount: Decimal | None = None
    unit: str | None = None
    requested_id: str | None = None
    attributes: dict[str, str | int] = Field(default_factory=dict)
    candidates: list[Candidate] = Field(default_factory=list)


class InventoryCheck(BaseModel):
    recipes: list[PlannedRecipe]
    brewable: bool | None
    requirements: list[Requirement]
    review: list[Review]


class ShoppingList(BaseModel):
    recipes: list[PlannedRecipe]
    items: list[Requirement]
    review: list[Review]
    complete: bool


class RecipeSummary(BaseModel):
    recipe_id: str
    name: str
    short_items: int
    review_reasons: list[str]


class RecipeSearch(BaseModel):
    scanned: int
    next_start_after: str | None
    brewable: list[RecipeSummary]
    short: list[RecipeSummary]
    needs_review: list[RecipeSummary]


def _candidates(
    stock: InventorySnapshot, kind: InventoryCategory, ids: tuple[str, ...]
) -> list[Candidate]:
    result = []
    for item_id in ids:
        item = stock.by_id[kind, item_id]
        result.append(
            Candidate(
                item_id=item_id,
                name=item.name,
                attributes=identifying_fields(kind, item),
                available=item.inventory,
                unit=ingredient_unit(kind, item.unit),
                best_before=best_before_date(item.best_before),
            )
        )
    return result


def evaluate(
    stock: InventorySnapshot,
    recipes: list[RecipeNeeds],
    counts: dict[str, int],
    today: date,
    *,
    include_candidates: bool = True,
) -> InventoryCheck:
    """Sum demand by stock identity first. Deduct each balance exactly once."""
    lines: dict[tuple, Requirement] = {}
    reviews: list[Review] = []
    planned = []
    for recipe in recipes:
        copies = counts[recipe.id]
        planned.append(
            PlannedRecipe(recipe_id=recipe.id, name=recipe.name, batches=copies)
        )
        additions = list(recipe.additions())
        if not additions:
            reviews.append(Review(recipe_id=recipe.id, reason="empty_recipe"))
        for kind, item in additions:
            match = stock.index.match(kind, item)
            source = ingredient_unit(kind, item.unit)
            amount = None if item.amount is None else item.amount * copies

            def flag(reason):
                reviews.append(
                    Review(
                        reason=reason,
                        recipe_id=recipe.id,
                        category=kind,
                        ingredient=item.name,
                        requested_id=item.id,
                        attributes=identifying_fields(kind, item),
                        amount=amount,
                        unit=source,
                        candidates=_candidates(stock, kind, match.candidate_ids)
                        if include_candidates
                        else [],
                    )
                )

            if amount is None:
                flag("missing_amount")
                continue
            if match.status in ("ambiguous", "conflict"):
                flag(match.status)
                continue

            if match.status == "missing":
                # Combine equivalent units using the first addition's unit.
                try:
                    key = ("missing", unmatched_key(kind, item), base_unit(source))
                    unit = lines[key].unit if key in lines else source
                except UnitError:
                    flag("incompatible_unit")
                    continue
                available = Decimal(0)
                item_id, best, identity = None, None, item
            else:
                item_id = match.candidate_ids[0]
                identity = stock.by_id[kind, item_id]
                key = (kind, item_id)
                if match.required is None or match.inventory_unit is None:
                    flag("incompatible_unit")
                    continue
                if match.available is None:
                    flag("unknown_stock")
                    continue
                unit, available = match.inventory_unit, match.available
                best = best_before_date(identity.best_before)
                if best and best < today and available > 0:
                    flag("past_best_before")

            if key not in lines:
                lines[key] = Requirement(
                    category=kind,
                    name=identity.name,
                    attributes=identifying_fields(kind, identity),
                    item_id=item_id,
                    unit=unit,
                    required=0,
                    available=available,
                    to_buy=0,
                    by_recipe={},
                    best_before=best,
                )
            line = lines[key]
            # Sum in g or ml before converting to the display unit. Rounding
            # each addition to oz or lb can create a fictitious shortage.
            required = convert_amount(amount, source, base_unit(unit))
            line.required += required
            line.by_recipe[recipe.id] = (
                line.by_recipe.get(recipe.id, Decimal(0)) + required
            )

    for line in lines.values():
        base = base_unit(line.unit)
        if base != line.unit:
            line.required = convert_amount(line.required, base, line.unit)
            line.by_recipe = {
                key: convert_amount(qty, base, line.unit)
                for key, qty in line.by_recipe.items()
            }
        # A negative ledger balance means no usable stock. Do not purchase
        # extra to pay back a historical inventory discrepancy.
        line.to_buy = max(Decimal(0), line.required - max(Decimal(0), line.available))
    short = any(row.to_buy > 0 for row in lines.values())
    return InventoryCheck(
        recipes=planned,
        brewable=False if short else None if reviews else True,
        requirements=list(lines.values()),
        review=reviews,
    )


async def _snapshot(
    client: BrewfatherClient, recipes: list[RecipeNeeds]
) -> InventorySnapshot:
    kinds = (kind for recipe in recipes for kind, _ in recipe.additions())
    return await InventorySnapshot.load(client, kinds, positive_only=False)


async def plan(client: BrewfatherClient, recipe_ids: list[str]) -> InventoryCheck:
    counts = Counter(recipe_ids)
    unique = list(counts)

    recipes = []
    for offset in range(0, len(unique), 4):
        recipes.extend(
            await parallel(
                client.get_recipe_needs(key) for key in unique[offset : offset + 4]
            )
        )
    return evaluate(await _snapshot(client, recipes), recipes, counts, date.today())


async def search(
    client: BrewfatherClient, limit: int, start_after: str | None
) -> RecipeSearch:
    # Each candidate is an alternative. A shared inventory snapshot is reused
    # without consuming one recipe's ingredients for the next candidate.
    recipes = await client.list_recipe_needs(limit, start_after)
    stock = await _snapshot(client, recipes)
    today = date.today()
    result = RecipeSearch(
        scanned=len(recipes),
        next_start_after=recipes[-1].id if len(recipes) == limit else None,
        brewable=[],
        short=[],
        needs_review=[],
    )
    for recipe in recipes:
        # Summaries only return reason codes. Defer lot details until a full check.
        check = evaluate(
            stock, [recipe], {recipe.id: 1}, today, include_candidates=False
        )
        group = (
            result.brewable
            if check.brewable
            else result.short
            if check.brewable is False
            else result.needs_review
        )
        group.append(
            RecipeSummary(
                recipe_id=recipe.id,
                name=recipe.name,
                short_items=sum(row.to_buy > 0 for row in check.requirements),
                review_reasons=sorted({issue.reason for issue in check.review}),
            )
        )
    return result
