"""Read-only ingredient matching over a caller-supplied inventory snapshot."""

import unicodedata
from collections import defaultdict
from collections.abc import Iterable, Mapping
from decimal import Decimal
from typing import Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator

from .errors import InvalidData
from .types.base import Quantity
from .types.inventory import InventoryCategory
from .types.recipe import RecipeDetail
from .units import UnitError, convert_amount, ingredient_unit


class Ingredient(BaseModel):
    """Common projection of raw v2 records and typed recipe/inventory models."""

    model_config = ConfigDict(frozen=True, from_attributes=True, populate_by_name=True)
    id: str | None = Field(default=None, alias="_id")
    name: str = Field(min_length=1, pattern=r"\S")
    type: str | None = None
    supplier: str | None = None
    origin: str | None = None
    year: int | None = None
    laboratory: str | None = None
    product_id: str | None = Field(default=None, alias="productId")
    form: str | None = None
    unit: str | None = None
    amount: Quantity | None = Field(default=None, ge=0)
    inventory: Quantity | None = None


class StockItem(Ingredient):
    id: str = Field(alias="_id", min_length=1)
    alpha: Quantity | None = None
    substitutes: object = None
    best_before: object = Field(default=None, alias="bestBeforeDate")
    cost: object = Field(default=None, alias="costPerAmount")


class RecipeNeeds(BaseModel):
    """Only the fields requested from a recipe projection."""

    id: str = Field(alias="_id", min_length=1)
    name: str
    fermentables: list[Ingredient] = Field(default_factory=list)
    hops: list[Ingredient] = Field(default_factory=list)
    yeasts: list[Ingredient] = Field(default_factory=list)
    miscs: list[Ingredient] = Field(default_factory=list)

    @field_validator("fermentables", "hops", "yeasts", "miscs", mode="before")
    @classmethod
    def cleared_list(cls, value):
        return [] if value is None else value

    def additions(self):
        for kind in InventoryCategory:
            for item in getattr(self, kind):
                if item.amount != 0:
                    yield kind, item


class IngredientMatch(BaseModel):
    """A match expresses identity and quantity compatibility, never a stock deduction."""

    model_config = ConfigDict(frozen=True)
    category: InventoryCategory
    name: str
    status: Literal["id", "name", "missing", "ambiguous", "conflict"]
    candidate_ids: tuple[str, ...] = ()
    inventory_unit: str | None = None
    available: Decimal | None = None
    required: Decimal | None = None
    issue: Literal["missing_amount", "incompatible_unit"] | None = None


def normalize_name(value: str) -> str:
    return " ".join(unicodedata.normalize("NFKC", value).casefold().split())


_ATTRIBUTES = {
    InventoryCategory.FERMENTABLES: ("type", "supplier", "origin"),
    InventoryCategory.HOPS: ("type", "year", "origin"),
    InventoryCategory.YEASTS: ("type", "laboratory", "product_id", "form"),
    InventoryCategory.MISCS: ("type",),
}


def _compatible(
    category: InventoryCategory, left: Ingredient, right: Ingredient
) -> bool:
    for key in _ATTRIBUTES[category]:
        a, b = getattr(left, key), getattr(right, key)
        if a is not None and b is not None and normalize_name(str(a)) != normalize_name(str(b)):
            return False
    return True


class IngredientIndex:
    """Build once per inventory snapshot and reuse across multiple recipes."""

    def __init__(
        self, inventory: Mapping[InventoryCategory, Iterable[BaseModel | dict]]
    ):
        self._ids: dict[tuple[InventoryCategory, str], Ingredient] = {}
        self._names: dict[tuple[InventoryCategory, str], list[str]] = defaultdict(list)
        for category, rows in inventory.items():
            kind = InventoryCategory(category)
            for row in rows:
                item = Ingredient.model_validate(row)
                if not item.id or not item.id.strip() or (kind, item.id) in self._ids:
                    raise InvalidData(f"Missing or duplicate inventory ID in {kind}")
                self._ids[kind, item.id] = item
                self._names[kind, normalize_name(item.name)].append(item.id)

    def match(
        self, category: InventoryCategory, addition: BaseModel | dict
    ) -> IngredientMatch:
        kind = InventoryCategory(category)
        item = Ingredient.model_validate(addition)
        name = normalize_name(item.name)
        named = self._names.get((kind, name), [])
        if item.id:
            # Never silently relink an explicit ID to a different stock item.
            exact = self._ids.get((kind, item.id))
            if exact is None:
                return IngredientMatch(
                    category=kind,
                    name=item.name,
                    status="conflict" if named else "missing",
                    candidate_ids=tuple(named),
                )
            if normalize_name(exact.name) != name or not _compatible(kind, item, exact):
                return IngredientMatch(
                    category=kind,
                    name=item.name,
                    status="conflict",
                    candidate_ids=(item.id,),
                )
            ids = (item.id,)
        else:
            # With only a name, every lot is a candidate. Avoid scanning and
            # comparing every attribute of every lot for each recipe.
            if not any(getattr(item, key) is not None for key in _ATTRIBUTES[kind]):
                ids = tuple(named)
            else:
                ids = tuple(i for i in named if _compatible(kind, item, self._ids[kind, i]))
            if not ids:
                return IngredientMatch(
                    category=kind,
                    name=item.name,
                    status="conflict" if named else "missing",
                    candidate_ids=tuple(named),
                )
            if len(ids) > 1:
                return IngredientMatch(
                    category=kind, name=item.name, status="ambiguous", candidate_ids=ids
                )

        stock = self._ids[kind, ids[0]]
        target = ingredient_unit(kind, stock.unit)
        required = None
        issue = None
        if item.amount is None:
            issue = "missing_amount"
        else:
            try:
                required = convert_amount(
                    item.amount, ingredient_unit(kind, item.unit), target
                )
            except UnitError:
                issue = "incompatible_unit"
        return IngredientMatch(
            category=kind,
            name=item.name,
            status="id" if item.id else "name",
            candidate_ids=ids,
            inventory_unit=target,
            required=required,
            available=stock.inventory,
            issue=issue,
        )

    def match_recipe(self, recipe: RecipeDetail) -> list[IngredientMatch]:
        return [
            self.match(category, addition)
            for category in InventoryCategory
            for addition in getattr(recipe, category.value)
        ]


def identifying_fields(
    category: InventoryCategory, item: Ingredient
) -> dict[str, str | int]:
    """Keep distinct varieties and lots identifiable on a shopping list."""
    return {
        key: value
        for key in _ATTRIBUTES[category]
        if (value := getattr(item, key)) is not None
    }


def unmatched_key(category: InventoryCategory, item: Ingredient) -> tuple:
    """Only combine unstocked additions with the same explicit identity."""
    details = identifying_fields(category, item)
    return (
        category,
        item.id,
        normalize_name(item.name),
        tuple((key, normalize_name(str(value))) for key, value in details.items()),
    )
