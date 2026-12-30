"""Write schemas for Brewfather v2. Never serialize read models as PATCHes."""

import re
from typing import Annotated, Literal, TypedDict

from pydantic import (
    BeforeValidator,
    ConfigDict,
    Field,
    FiniteFloat,
    StringConstraints,
    TypeAdapter,
    with_config,
)

from .errors import InvalidData

Name = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1)]
Percent = Annotated[float, Field(ge=0, le=100)]
NonNegative = Annotated[float, Field(ge=0)]
INGREDIENTS = frozenset({"fermentables", "hops", "yeasts", "miscs"})


_NUMBER = re.compile(r"[+-]?(?:[0-9]+(?:\.[0-9]*)?|\.[0-9]+)(?:[eE][+-]?[0-9]+)?")


def _stock_input(value):
    # Python accepts digit separators in numeric strings ("1_2" becomes 12).
    if isinstance(value, str) and not _NUMBER.fullmatch(value.strip()):
        raise ValueError("Expected a decimal stock quantity")
    if isinstance(value, bool) or not isinstance(value, (int, float, str)):
        raise ValueError("Stock must be a finite number without units")
    return value


# Brewfather accepts numeric strings as well as numbers for stock.
Stock = Annotated[FiniteFloat, Field(strict=False), BeforeValidator(_stock_input)]


@with_config(ConfigDict(extra="allow", strict=True, allow_inf_nan=False))
class Ingredient(TypedDict, total=False):
    """Ingredient in a recipe. Preserve nested IDs and device/app-specific fields."""
    name: Name
    type: str
    amount: NonNegative | None
    use: str | None
    unit: str | None
    time: NonNegative | None
    timeUnit: Literal["min", "day", "days"] | None
    temp: float | None
    alpha: Percent


@with_config(ConfigDict(extra="forbid", strict=True))
class Additions(TypedDict, total=False):
    fermentables: list[Ingredient]
    hops: list[Ingredient]
    yeasts: list[Ingredient]
    miscs: list[Ingredient]


@with_config(ConfigDict(extra="allow", strict=True, allow_inf_nan=False))
class RecipeFields(TypedDict, total=False):
    author: str | None
    type: Literal["All Grain", "Partial Mash", "Extract"] | None
    batchSize: Annotated[float, Field(ge=0.5)] | None
    boilSize: NonNegative | None
    boilTime: NonNegative | None
    efficiency: Annotated[float, Field(ge=35, le=100)] | None
    mashEfficiency: Percent | None
    notes: str | None
    fermentables: list[Ingredient] | None
    hops: list[Ingredient] | None
    yeasts: list[Ingredient] | None
    miscs: list[Ingredient] | None


class NewRecipe(RecipeFields):
    name: Name


class RecipeChanges(RecipeFields, total=False):
    name: Name


@with_config(ConfigDict(extra="allow", strict=True, allow_inf_nan=False))
class InventoryFields(TypedDict, total=False):
    type: str
    inventory: Stock
    unit: str | None
    use: str | None
    notes: str | None
    origin: str | None
    supplier: str | None
    alpha: Percent
    year: int | None
    form: str | None
    laboratory: str | None
    attenuation: Percent | None
    color: NonNegative


class NewItem(InventoryFields):
    name: Name


class ItemChanges(InventoryFields, total=False):
    name: Name
    inventory_adjust: Stock


_new_recipe = TypeAdapter(NewRecipe)
_recipe_changes = TypeAdapter(RecipeChanges)
_additions = TypeAdapter(Additions)
_new_item = TypeAdapter(NewItem)
_item_changes = TypeAdapter(ItemChanges)


def writable_fields(data: dict, *, recipe: bool) -> dict:
    protected = {"createdAt", "updatedAt"}
    if recipe:
        protected.add("data")
    return {k: v for k, v in data.items() if not k.startswith("_") and k not in protected}


def recipe_create(data: dict) -> dict:
    return _new_recipe.validate_python(writable_fields(data, recipe=True))


def recipe_update(changes: dict, append: dict, replace_ingredients: bool) -> tuple[dict, dict]:
    patch = _recipe_changes.validate_python(writable_fields(changes, recipe=True))
    additions = _additions.validate_python(append)
    if not patch and not additions:
        raise InvalidData("No writable recipe fields supplied")
    if INGREDIENTS.intersection(patch) and not replace_ingredients:
        raise InvalidData("Use append_ingredients to add items or replace_ingredients=true to replace lists")
    if additions.keys() & patch.keys():
        raise InvalidData("Cannot append and replace the same ingredient list")
    for group in additions.values():
        if not group or any(not item.get("name") for item in group):
            raise InvalidData("Each appended list must contain named ingredients")
    return patch, additions


def inventory_payload(data: dict, *, create: bool) -> dict:
    fields = writable_fields(data, recipe=False)
    if not fields:
        raise InvalidData("No writable inventory fields supplied")
    if "inventory_adjust" in fields and (create or "inventory" in fields):
        raise InvalidData("Use inventory_adjust only on updates and without inventory")
    return (_new_item if create else _item_changes).validate_python(fields)


def stock_change(amount: float | None, adjustment: float | None) -> dict:
    if (amount is None) == (adjustment is None):
        raise InvalidData("Supply exactly one of inventory_amount or inventory_adjust")
    if amount is not None:
        return {"inventory": amount}
    return {"inventory_adjust": adjustment}
