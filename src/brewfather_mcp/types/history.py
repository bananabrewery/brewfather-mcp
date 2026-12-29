"""Small batch projection for historical analysis and side-by-side comparisons."""

from typing import Annotated

from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    ValidationError,
    ValidatorFunctionWrapHandler,
    WrapValidator,
)


def _optional(value, handler: ValidatorFunctionWrapHandler):
    """An invalid observation only excludes that field from statistics."""
    try:
        return handler(value)
    except ValidationError:
        return None


Percentage = Annotated[float, Field(ge=0, le=100), WrapValidator(_optional)]
Gravity = Annotated[float, Field(ge=0.1, le=1.9), WrapValidator(_optional)]
Liters = Annotated[float, Field(ge=0), WrapValidator(_optional)]
BrewDate = Annotated[int, Field(ge=0, le=253402300799999), WrapValidator(_optional)]


class RecipeTargets(BaseModel):
    model_config = ConfigDict(strict=True, allow_inf_nan=False)
    id: str | None = Field(None, alias="_id")
    name: str | None = None
    og: Gravity | None = None
    fg: Gravity | None = None
    abv: Percentage | None = None
    efficiency: Percentage | None = None
    mash_efficiency: Percentage | None = Field(None, alias="mashEfficiency")
    batch_size: Liters | None = Field(None, alias="batchSize")


class HistoricalBatch(BaseModel):
    model_config = ConfigDict(strict=True, allow_inf_nan=False)
    id: str = Field(alias="_id")
    name: str | None = None
    status: str
    brew_date: BrewDate | None = Field(None, alias="brewDate")
    recipe_id: str | None = Field(None, alias="recipeId")
    recipe: RecipeTargets | None = None
    measured_og: Gravity | None = Field(None, alias="measuredOg")
    measured_fg: Gravity | None = Field(None, alias="measuredFg")
    measured_abv: Percentage | None = Field(None, alias="measuredAbv")
    measured_efficiency: Percentage | None = Field(None, alias="measuredEfficiency")
    measured_mash_efficiency: Percentage | None = Field(
        None, alias="measuredMashEfficiency"
    )
    measured_batch_size: Liters | None = Field(None, alias="measuredBatchSize")
    estimated_og: Gravity | None = Field(None, alias="estimatedOg")
    estimated_fg: Gravity | None = Field(None, alias="estimatedFg")
    estimated_abv: Percentage | None = Field(None, alias="estimatedAbv")
    og: Gravity | None = None
    fg: Gravity | None = None
    abv: Percentage | None = None


HISTORY_FIELDS = ",".join(
    [
        field.alias or name
        for name, field in HistoricalBatch.model_fields.items()
        if name not in {"id", "name", "status", "brew_date", "recipe"}
    ]
    + [
        f"recipe.{field.alias or name}"
        for name, field in RecipeTargets.model_fields.items()
        if name != "name"
    ]
)
