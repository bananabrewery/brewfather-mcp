"""Read-only comparisons, scaling previews, costing and ingredient alternatives."""

import re
from collections import defaultdict, deque
from datetime import date
from decimal import Decimal
from itertools import zip_longest
from typing import Literal

from pydantic import BaseModel

from .api import BrewfatherClient
from .errors import InvalidData
from .ingredients import identifying_fields, normalize_name, unmatched_key
from .stock import InventorySnapshot, best_before_date, unit_price
from .types.analysis import Addition, AnalysisRecipe
from .types.inventory import InventoryCategory
from .units import (
    UnitError,
    addition_time_unit,
    base_unit,
    convert_amount,
    ingredient_unit,
)

METRICS = ("batch_size", "boil_time", "efficiency", "og", "fg", "abv", "ibu", "color")


class Line(BaseModel):
    category: InventoryCategory
    index: int
    name: str
    item_id: str | None
    attributes: dict[str, str | int]
    amount: Decimal | None
    unit: str | None
    use: str | None
    time: Decimal | None
    time_unit: str | None
    temp_c: Decimal | None
    alpha_percent: Decimal | None


def line(kind: InventoryCategory, index: int, item: Addition) -> Line:
    return Line(
        category=kind,
        index=index,
        name=item.name,
        item_id=item.id,
        attributes=identifying_fields(kind, item),
        amount=item.amount,
        unit=ingredient_unit(kind, item.unit),
        use=item.use,
        time=item.time,
        time_unit=addition_time_unit(item.time_unit, item.use, item.time_is_days)
        if item.time is not None
        else None,
        temp_c=item.temp,
        alpha_percent=item.alpha,
    )


class Issue(BaseModel):
    field: str
    reason: str
    minimum: float | None = None
    maximum: float | None = None


class RecipeReport(BaseModel):
    recipe_id: str
    name: str
    style: str | None
    metrics: dict[str, Decimal | None]
    additions: list[Line]
    issues: list[Issue]


def analyze(recipe: AnalysisRecipe) -> RecipeReport:
    issues = []
    additions = [line(*args) for args in recipe.indexed()]

    def flag(field, reason):
        issues.append(Issue(field=field, reason=reason))

    if not recipe.batch_size or recipe.batch_size < 0:
        flag("batch_size", "missing_or_invalid_volume")
    if recipe.og is not None and recipe.fg is not None and recipe.fg > recipe.og:
        flag("fg", "above_og")
    if recipe.efficiency is not None and not 35 <= recipe.efficiency <= 100:
        flag("efficiency", "outside_efficiency_range")
    if recipe.boil_time is not None and recipe.boil_time < 0:
        flag("boil_time", "negative_time")
    if not additions:
        flag("ingredients", "empty_recipe")
    for field in ("og", "fg", "abv", "ibu", "color"):
        value = getattr(recipe, field)
        low = getattr(recipe.style, f"{field}_min", None)
        high = getattr(recipe.style, f"{field}_max", None)
        if value is not None and (
            (low is not None and value < Decimal(str(low)))
            or (high is not None and value > Decimal(str(high)))
        ):
            issues.append(
                Issue(
                    field=field, reason="outside_saved_style", minimum=low, maximum=high
                )
            )
    for row in additions:
        path = f"{row.category}[{row.index}]"
        if row.amount is None or row.amount <= 0:
            flag(path, "missing_or_nonpositive_amount")
        if not row.unit:
            flag(path, "missing_unit")
        if row.time is not None and row.time < 0:
            flag(path, "negative_time")
        if row.use == "Boil" and row.time is not None and recipe.boil_time is not None:
            minutes = row.time * (1440 if row.time_unit in ("day", "days") else 1)
            if minutes > recipe.boil_time:
                flag(path, "longer_than_boil")
        if row.alpha_percent is not None and not 0 <= row.alpha_percent <= 100:
            flag(path, "invalid_alpha")
    return RecipeReport(
        recipe_id=recipe.id,
        name=recipe.name,
        style=getattr(recipe.style, "name", None),
        metrics={field: getattr(recipe, field) for field in METRICS},
        additions=additions,
        issues=issues,
    )


class Difference(BaseModel):
    before: Line | None
    after: Line | None


class Comparison(BaseModel):
    recipe_ids: list[str]
    names: list[str]
    styles: list[str | None]
    metrics: dict[str, list[Decimal | None]]
    delta: dict[str, Decimal | None]
    changes: list[Difference]


def _group(recipe: AnalysisRecipe):
    groups = defaultdict(list)
    for kind, index, item in recipe.indexed():
        row = line(kind, index, item)
        # Compare equivalent units, keeping the original quantities in the response.
        try:
            unit = base_unit(row.unit)
        except UnitError:
            unit = row.unit
        key = (
            unmatched_key(kind, item),
            unit,
            row.use,
            row.time * 1440 if row.time_unit in ("day", "days") else row.time,
            "min" if row.time_unit in ("day", "days") else row.time_unit,
            row.temp_c,
            row.alpha_percent,
        )
        amount = row.amount
        if amount is not None and unit != row.unit:
            amount = convert_amount(amount, row.unit, unit)
        groups[key].append((amount, row))
    return groups


def compare(left: AnalysisRecipe, right: AnalysisRecipe) -> Comparison:
    before, after = _group(left), _group(right)
    changes = []
    for key in dict.fromkeys([*before, *after]):
        # Match unchanged repeated additions first, regardless of API ordering.
        remaining = defaultdict(deque)
        for amount, row in after[key]:
            remaining[amount].append(row)
        removed = []
        for amount, row in before[key]:
            if remaining[amount]:
                remaining[amount].popleft()
            else:
                removed.append(row)
        added = sorted(
            (row for group in remaining.values() for row in group),
            key=lambda row: row.index,
        )
        changes.extend(
            Difference(before=a, after=b) for a, b in zip_longest(removed, added)
        )
    recipes = [left, right]
    metrics = {field: [getattr(r, field) for r in recipes] for field in METRICS}
    return Comparison(
        recipe_ids=[r.id for r in recipes],
        names=[r.name for r in recipes],
        styles=[getattr(r.style, "name", None) for r in recipes],
        metrics=metrics,
        delta={
            k: b - a if a is not None and b is not None else None
            for k, (a, b) in metrics.items()
        },
        changes=changes,
    )


class ScaledLine(BaseModel):
    original: Line
    scaled_amount: Decimal | None
    review: str | None


class ScalingPreview(BaseModel):
    recipe_id: str
    original_l: Decimal
    target_l: Decimal
    factor: Decimal
    additions: list[ScaledLine]
    issues: list[Issue]
    note: str = "Linear preview only. Recheck equipment losses, utilization, yeast and pack sizes."


def scale(recipe: AnalysisRecipe, target: Decimal) -> ScalingPreview:
    if not recipe.batch_size or recipe.batch_size < 0:
        raise InvalidData("A positive recipe batchSize is required for scaling")
    report = analyze(recipe)
    additions = []
    for row in report.additions:
        scaled = None
        review = None
        if row.amount is None or row.amount < 0 or not row.unit:
            review = "unknown_quantity_or_unit"
        else:
            scaled = row.amount * target / recipe.batch_size
            if (
                row.unit in ("items", "pkg", "drops")
                and scaled != scaled.to_integral_value()
            ):
                review = "fractional_count"
        additions.append(ScaledLine(original=row, scaled_amount=scaled, review=review))
    return ScalingPreview(
        recipe_id=recipe.id,
        original_l=recipe.batch_size,
        target_l=target,
        factor=target / recipe.batch_size,
        additions=additions,
        issues=report.issues,
    )


PriceSource = Literal["recipe", "inventory"]


class CostLine(BaseModel):
    addition: Line
    inventory_id: str | None = None
    priced_quantity: Decimal | None = None
    price_unit: str | None = None
    unit_price: Decimal | None = None
    cost: Decimal | None = None
    reason: str | None = None


class CostReport(BaseModel):
    recipe_id: str
    price_source: PriceSource
    currency: str | None = None
    lines: list[CostLine]
    known_cost: Decimal
    total_cost: Decimal | None
    cost_per_liter: Decimal | None
    by_category: dict[InventoryCategory, Decimal]


async def estimate(
    client: BrewfatherClient, recipe: AnalysisRecipe, price_source: PriceSource
) -> CostReport:
    stock = None
    if price_source == "inventory":
        stock = await InventorySnapshot.load(
            client,
            (
                kind
                for kind, item in recipe.additions()
                if item.amount and item.amount > 0
            ),
            positive_only=False,
            analysis=True,
        )
    lines = []
    totals = dict.fromkeys(InventoryCategory, Decimal(0))
    for kind, index, item in recipe.indexed():
        if item.amount == 0:
            continue
        row = CostLine(addition=line(kind, index, item))
        lines.append(row)
        if item.amount is None or item.amount < 0:
            row.reason = "missing_or_invalid_amount"
            continue
        price = item.cost
        row.price_unit = row.addition.unit
        row.priced_quantity = item.amount
        if stock is not None:
            match = stock.index.match(kind, item)
            if match.status not in ("id", "name") or match.issue:
                row.reason = match.issue or match.status
                row.priced_quantity = None
                continue
            row.inventory_id = match.candidate_ids[0]
            row.price_unit = match.inventory_unit
            row.priced_quantity = match.required
            price = stock.by_id[kind, row.inventory_id].cost
        row.unit_price, row.reason = unit_price(price, row.price_unit)
        if row.unit_price is not None:
            row.cost = row.unit_price * row.priced_quantity
            totals[kind] += row.cost
    known = sum(totals.values(), Decimal(0))
    total = known if lines and all(row.cost is not None for row in lines) else None
    return CostReport(
        recipe_id=recipe.id,
        price_source=price_source,
        lines=lines,
        known_cost=known,
        total_cost=total,
        by_category=totals,
        cost_per_liter=total / recipe.batch_size
        if total is not None and recipe.batch_size and recipe.batch_size > 0
        else None,
    )


class Alternative(BaseModel):
    item_id: str
    name: str
    basis: Literal["same_name", "listed", "requested"]
    attributes: dict[str, str | int]
    available: Decimal
    unit: str
    required: Decimal
    sufficient_for_addition: bool
    best_before: date | None
    alpha_percent: Decimal | None
    adjustment: Literal["same_quantity", "equal_alpha_mass"]


class SubstitutionReport(BaseModel):
    recipe_id: str
    original: Line
    alternatives: list[Alternative]
    eligible_count: int
    note: str = (
        "Review each candidate for flavor, potency and suitability. Quantities cover this addition "
        "only. Equal alpha mass does not guarantee equal bitterness."
    )


def _names(value: object) -> set[str]:
    parts = re.split(r"[,;\n]", value) if isinstance(value, str) else value
    if not isinstance(parts, list):
        return set()
    return {
        normalize_name(name) for name in parts if isinstance(name, str) and name.strip()
    }


async def substitutes(
    client: BrewfatherClient,
    recipe: AnalysisRecipe,
    category: InventoryCategory,
    index: int,
    candidates: list[str],
    limit: int,
) -> SubstitutionReport:
    items = getattr(recipe, category)
    if index >= len(items):
        raise InvalidData("No addition at this zero-based ingredient index")
    item = items[index]
    original = line(category, index, item)
    if not item.amount or item.amount < 0 or not original.unit:
        raise InvalidData("The addition needs a positive amount and unit")
    stock = await InventorySnapshot.load(
        client, [category], positive_only=False, analysis=True
    )
    match = stock.index.match(category, item)
    listed = _names(item.substitutes)
    exclude = item.id
    if match.status in ("id", "name"):
        exclude = match.candidate_ids[0]
        listed.update(_names(stock.by_id[category, exclude].substitutes))
    requested = _names(candidates)
    original_name = normalize_name(item.name)
    today = date.today()
    alternatives = []
    for candidate in stock.rows[category]:
        if (
            candidate.id == exclude
            or not candidate.inventory
            or candidate.inventory <= 0
        ):
            continue
        name = normalize_name(candidate.name)
        if name == original_name:
            basis = "same_name"
        elif name in listed:
            basis = "listed"
        elif name in requested:
            basis = "requested"
        else:
            continue
        best = best_before_date(candidate.best_before)
        if best and best < today:
            continue
        unit = ingredient_unit(category, candidate.unit)
        try:
            required = convert_amount(item.amount, original.unit, unit)
        except UnitError:
            continue
        alpha = candidate.alpha
        adjustment = "same_quantity"
        if (
            category == InventoryCategory.HOPS
            and item.use == "Boil"
            and item.alpha
            and 0 < item.alpha <= 100
            and alpha
            and 0 < alpha <= 100
        ):
            required = required * item.alpha / alpha
            adjustment = "equal_alpha_mass"
        alternatives.append(
            Alternative(
                item_id=candidate.id,
                name=candidate.name,
                basis=basis,
                attributes=identifying_fields(category, candidate),
                available=candidate.inventory,
                unit=unit,
                required=required,
                sufficient_for_addition=candidate.inventory >= required,
                best_before=best,
                alpha_percent=alpha,
                adjustment=adjustment,
            )
        )
    alternatives.sort(
        key=lambda a: (
            not a.sufficient_for_addition,
            a.basis != "same_name",
            a.best_before or date.max,
            a.name.casefold(),
            a.item_id,
        )
    )
    return SubstitutionReport(
        recipe_id=recipe.id,
        original=original,
        eligible_count=len(alternatives),
        alternatives=alternatives[:limit],
    )
