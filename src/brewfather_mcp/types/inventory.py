# Modified by Banana Brewery from brewfather/brewfather-mcp. See NOTICE.
from enum import StrEnum, auto
from typing import Annotated

from pydantic import BaseModel, BeforeValidator, Field

from ..utils import convert_timestamp_to_iso8601
from .base import Measurement

InventoryDate = Annotated[str | None, BeforeValidator(convert_timestamp_to_iso8601)]


class InventoryCategory(StrEnum):
    FERMENTABLES = auto()
    HOPS = auto()
    MISCS = auto()
    YEASTS = auto()


class InventoryItem(BaseModel):
    id: str | None = Field(alias="_id")
    inventory: Measurement | None = None
    best_before_date: InventoryDate = Field(alias="bestBeforeDate", default=None)
    manufacturing_date: InventoryDate = Field(alias="manufacturingDate", default=None)


class BatchStock(BaseModel):
    """Inventory metadata returned on batch additions. These are read-only fields."""

    checked: bool | int | float = False
    not_in_recipe: bool = Field(alias="notInRecipe", default=False)
    removed_from_inventory: bool = Field(alias="removedFromInventory", default=False)
    removed_amount: Measurement = Field(alias="removedAmount", default=0.0)
    removed_unit: str | None = Field(alias="removedUnit", default=None)
    inventory_unit: str | None = Field(alias="inventoryUnit", default=None)
    display_amount: Measurement = Field(alias="displayAmount", default=0.0)
    total_cost: Measurement = Field(alias="totalCost", default=0.0)
    cost_per_amount: Measurement | None = Field(alias="costPerAmount", default=None)
