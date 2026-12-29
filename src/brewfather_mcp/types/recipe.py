# Modified by Banana Brewery from brewfather/brewfather-mcp. See NOTICE.
from typing import Any, Dict

from pydantic import BaseModel, Field, RootModel, field_validator

from .base import (
    BoilStep,
    EquipmentProfile,
    EquipmentProfileDetail,
    FermentationSchedule,
    FgFormula,
    IbuFormula,
    MashSchedule,
    Measurement,
    ReadEnum,
    Tag,
    Timestamp,
    WaterSettings,
)
from .fermentable import RecipeFermentable
from .hop import RecipeHop
from .misc import RecipeMisc
from .yeast import RecipeYeast


class RecipeType(ReadEnum):
    ALL_GRAIN = "All Grain"
    EXTRACT = "Extract"
    PARTIAL_MASH = "Partial Mash"


class RecipeStyle(BaseModel):
    """Style information for a recipe"""
    name: str

class RecipeStyleDetail(RecipeStyle):
    category: str | None = None
    type: str | None = None
    ibu_min: float | None = Field(alias="ibuMin", default=None)
    ibu_max: float | None = Field(alias="ibuMax", default=None)
    abv_min: float | None = Field(alias="abvMin", default=None)
    abv_max: float | None = Field(alias="abvMax", default=None)
    og_min: float | None = Field(alias="ogMin", default=None)
    og_max: float | None = Field(alias="ogMax", default=None)
    fg_min: float | None = Field(alias="fgMin", default=None)
    fg_max: float | None = Field(alias="fgMax", default=None)
    color_min: float | None = Field(alias="colorMin", default=None)
    color_max: float | None = Field(alias="colorMax", default=None)
    style_guide: str | None = Field(alias="styleGuide", default=None)
    notes: str | None = None
    profile: str | None = None
    ingredients: str | None = None
    examples: str | None = None

class Recipe(BaseModel):
    """Base recipe model with fields from list view"""
    id: str = Field(alias="_id")
    name: str
    author: str | None = None
    type: RecipeType | None = Field(alias="type", default=None)
    equipment: EquipmentProfile | None = None
    style: RecipeStyle | None = None

    model_config = {
        "populate_by_name": True,
    }

class RecipeDetail(Recipe):
    """Detailed recipe model with all properties"""
    carbonation_temp: float | None = Field(alias="carbonationTemp", default=None)
    fg_estimated: float | None = Field(alias="fgEstimated", default=None)
    img_url: str | None = None
    priming_sugar_equiv: float | None = Field(alias="primingSugarEquiv", default=None)
    teaser: str | None = None
    # Basic properties
    batch_size: Measurement | None = Field(alias="batchSize", default=None)
    boil_size: float | None = Field(alias="boilSize", default=None)
    boil_time: float | None = Field(alias="boilTime", default=None)
    efficiency: Measurement | None = None
    mash_efficiency: Measurement | None = Field(alias="mashEfficiency", default=None)

    # Calculations
    og: Measurement | None = None
    fg: Measurement | None = None
    ibu: float | None = None
    color: float | None = None
    abv: Measurement | None = None
    og_plato: float | None = Field(alias="ogPlato", default=None)
    post_boil_gravity: float | None = Field(alias="postBoilGravity", default=None)
    pre_boil_gravity: float | None = Field(alias="preBoilGravity", default=None)
    attenuation: float | None = None

    # Recipe components
    style: RecipeStyleDetail | None = None
    fermentables: list[RecipeFermentable] = Field(default_factory=list)
    hops: list[RecipeHop] = Field(default_factory=list)
    yeasts: list[RecipeYeast] = Field(default_factory=list)
    miscs: list[RecipeMisc] = Field(default_factory=list)
    mash: MashSchedule | None = None
    water: WaterSettings | None = None
    fermentation: FermentationSchedule | None = None
    equipment: EquipmentProfile | EquipmentProfileDetail | None = None
    
    @field_validator("fermentables", "hops", "yeasts", "miscs", mode="before")
    @classmethod
    def cleared_list(cls, value):
        return [] if value is None else value

    # Process details
    boil_steps: list[BoilStep] = Field(alias="boilSteps", default_factory=list)
    mash_steps_count: int | None = Field(alias="mashStepsCount", default=None)
    boil_steps_count: int | None = Field(alias="boilStepsCount", default=None)
    
    # Metadata
    notes: str | None = None
    tags: list[Tag | str] | None = None
    public: bool | None = None
    hidden: bool = Field(default=False)
    search_tags: list[str] = Field(alias="searchTags", default_factory=list)
    version: str | None = Field(alias="_version", default=None)
    created: Timestamp | None = Field(alias="_created", default=None)
    timestamp: Timestamp | None = Field(alias="_timestamp", default=None)
    timestamp_ms: int | None = Field(alias="_timestamp_ms", default=None)
    rev: str | None = Field(alias="_rev", default=None)
    uid: str | None = Field(alias="_uid", default=None)
    ev: float | None = Field(alias="_ev", default=None)
    type_field: str = Field(alias="_type", default="recipe")
    init: bool = Field(alias="_init", default=False)
    share: str | None = Field(alias="_share", default=None)
    public_flag: bool | None = Field(alias="_public", default=None)
    
    # Additional recipe fields from API
    defaults: Dict[str, Any] | None = None
    nutrition: Dict[str, Any] | None = None
    total_gravity: float | None = Field(alias="totalGravity", default=None)
    first_wort_gravity: float | None = Field(alias="firstWortGravity", default=None)
    data: Dict[str, Any] | None = None
    
    # Additional calculations
    fermentables_total_amount: float | None = Field(alias="fermentablesTotalAmount", default=None)
    hops_total_amount: float | None = Field(alias="hopsTotalAmount", default=None)
    ibu_formula: IbuFormula | None = Field(alias="ibuFormula", default=None)
    fg_formula: FgFormula | None = Field(alias="fgFormula", default=None)
    carbonation: float | None = None
    style_conformity: bool | None = Field(alias="styleConformity", default=None)
    bu_gu_ratio: float | None = Field(alias="buGuRatio", default=None)
    rb_ratio: float | None = Field(alias="rbRatio", default=None)
    sum_dry_hop_per_liter: float | None = Field(alias="sumDryHopPerLiter", default=None)
    avg_weighted_hopstand_temp: float | None = Field(alias="avgWeightedHopstandTemp", default=None)
    diasmatic_power: float | None = Field(alias="diastaticPower", default=None)
    primary_temp: float | None = Field(alias="primaryTemp", default=None)
    fermentable_ibu: float | None = Field(alias="fermentableIbu", default=None)
    extra_gravity: float | None = Field(alias="extraGravity", default=None)
    path: str | None = None
    yeast_tolerance_exceeded_by: float | None = Field(alias="yeastToleranceExceededBy", default=None)
    manual_fg: bool | None = Field(alias="manualFg", default=None)
    hop_stand_minutes: int | None = Field(alias="hopStandMinutes", default=None)
    carbonation_style: Dict[str, Any] | None = Field(alias="carbonationStyle", default=None)

    model_config = {
        "populate_by_name": True,
    }


class RecipeList(RootModel[list[Recipe]]):
    """A collection of recipes."""
    pass
