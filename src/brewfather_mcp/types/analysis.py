"""Small v2 projections shared between analysis tools."""

from decimal import Decimal
from typing import Annotated

from pydantic import BaseModel, ConfigDict, Field

from ..ingredients import Ingredient, RecipeNeeds
from .base import Measurement
from .inventory import InventoryCategory
from .recipe import RecipeStyleDetail

Number = Annotated[Decimal, Field(allow_inf_nan=False)]


class Addition(Ingredient):
    # Report negative amounts as data issues without allowing them into planning.
    amount: Number | None = None
    use: str | None = None
    time: Number | None = None
    time_unit: str | None = Field(default=None, alias="timeUnit")
    time_is_days: bool | None = Field(default=None, alias="timeIsDays")
    temp: Number | None = None
    alpha: Number | None = None
    cost: object = Field(default=None, alias="costPerAmount")
    substitutes: str | list[str] | None = None


class AnalysisRecipe(RecipeNeeds):
    batch_size: Number | None = Field(default=None, alias="batchSize")
    boil_time: Number | None = Field(default=None, alias="boilTime")
    efficiency: Number | None = None
    og: Number | None = None
    fg: Number | None = None
    abv: Number | None = None
    ibu: Number | None = None
    color: Number | None = None
    style: RecipeStyleDetail | None = None
    fermentables: list[Addition] = Field(default_factory=list)
    hops: list[Addition] = Field(default_factory=list)
    miscs: list[Addition] = Field(default_factory=list)
    yeasts: list[Addition] = Field(default_factory=list)

    def indexed(self):
        for kind in InventoryCategory:
            for index, item in enumerate(getattr(self, kind)):
                yield kind, index, item


class GravityReference(BaseModel):
    model_config = ConfigDict(allow_inf_nan=False)
    fg: Measurement | None = None


class BatchReference(GravityReference):
    id: str = Field(alias="_id")
    measured_og: Measurement | None = Field(default=None, alias="measuredOg")
    estimated_fg: Measurement | None = Field(default=None, alias="estimatedFg")
    recipe: GravityReference | None = None
