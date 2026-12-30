"""Small v2 projections shared between analysis tools."""

from pydantic import BaseModel, ConfigDict, Field

from ..ingredients import Ingredient, RecipeNeeds
from .base import Measurement, Quantity
from .inventory import InventoryCategory
from .recipe import RecipeStyleDetail


class Addition(Ingredient):
    # Report negative amounts as data issues without allowing them into planning.
    amount: Quantity | None = None
    use: str | None = None
    time: Quantity | None = None
    time_unit: str | None = Field(default=None, alias="timeUnit")
    time_is_days: bool | None = Field(default=None, alias="timeIsDays")
    temp: Quantity | None = None
    alpha: Quantity | None = None
    cost: object = Field(default=None, alias="costPerAmount")
    substitutes: str | list[str] | None = None


class AnalysisRecipe(RecipeNeeds):
    batch_size: Quantity | None = Field(default=None, alias="batchSize")
    boil_time: Quantity | None = Field(default=None, alias="boilTime")
    efficiency: Quantity | None = None
    og: Quantity | None = None
    fg: Quantity | None = None
    abv: Quantity | None = None
    ibu: Quantity | None = None
    color: Quantity | None = None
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
