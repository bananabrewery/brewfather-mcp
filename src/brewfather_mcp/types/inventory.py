# Modified by Banana Brewery from brewfather/brewfather-mcp. See NOTICE.
from enum import StrEnum, auto
from typing import Annotated

from pydantic import BaseModel, BeforeValidator, Field

from ..utils import convert_timestamp_to_iso8601

InventoryDate = Annotated[str | None, BeforeValidator(convert_timestamp_to_iso8601)]

class InventoryCategory(StrEnum):
    FERMENTABLES = auto()
    HOPS = auto()
    MISCS = auto()
    YEASTS = auto()

class InventoryItem(BaseModel):
    id: str | None = Field(alias="_id")
    inventory: float | None = None
    best_before_date: InventoryDate = Field(alias="bestBeforeDate", default=None)
    manufacturing_date: InventoryDate = Field(alias="manufacturingDate", default=None)
