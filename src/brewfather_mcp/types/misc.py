# Modified by Banana Brewery from brewfather/brewfather-mcp. See NOTICE.
from typing import List

from pydantic import BaseModel, Field, RootModel

from .base import Measurement, ReadEnum, VersionedModel
from .inventory import BatchStock, InventoryDate, InventoryItem


class MiscUse(ReadEnum):
    MASH = "Mash"
    BOIL = "Boil"
    PRIMARY = "Primary"
    SECONDARY = "Secondary"
    BOTTLING = "Bottling"
    STEEP = "Steep"
    SPARGE = "Sparge"
    FLAMEOUT = "Flameout"


class MiscType(ReadEnum):
    WATER_AGENT = "Water Agent"
    FINING = "Fining"
    OTHER = "Other"
    SPICE = "Spice"
    HERB = "Herb"
    FLAVOR = "Flavor"


class MiscBase(BaseModel):
    """
    Core misc fields present in all contexts.
    """
    name: str
    type: MiscType | str | None = None

    model_config = {
        "populate_by_name": True,
    }


class Misc(MiscBase, InventoryItem):
    """
    Represents a misc item from inventory list context.
    """
    unit: str | None = None
    use: MiscUse | None = None
    notes: str | None = None

    model_config = {
        "populate_by_name": True,
    }


class MiscDetail(Misc, VersionedModel):
    """
    Extended misc model with all additional properties from inventory detail context.
    """
    # Usage parameters
    amount: Measurement | None = None
    cost_per_amount: Measurement | None = Field(alias="costPerAmount", default=None)
    time_unit: str | None = Field(alias="timeUnit", default=None)
    use: MiscUse | None = None
    time: Measurement | None = None
    time_is_days: bool = Field(alias="timeIsDays", default=False)
    amount_per_l: float | None = Field(alias="amountPerL", default=None)
    concentration: float | None = None
    
    # Water chemistry
    water_adjustment: bool = Field(alias="waterAdjustment", default=False)
    
    # Documentation
    use_for: str | None = Field(alias="useFor", default=None)
    substitutes: str | None = None
    user_notes: str | None = Field(alias="userNotes", default=None)
    

    # System fields
    hidden: bool = False
    

    model_config = {
        "populate_by_name": True,
    }


class RecipeMisc(MiscBase):
    """Miscellaneous ingredient in a recipe context"""
    amount: Measurement | None = None
    use: MiscUse | None = None
    unit: str | None = None
    
    # Timing
    time_unit: str | None = Field(alias="timeUnit", default=None)
    time: Measurement | None = None
    time_is_days: bool = Field(alias="timeIsDays", default=False)
    
    # Measurements
    amount_per_l: float | None = Field(alias="amountPerL", default=None)
    concentration: float | None = None
    
    # Water chemistry
    water_adjustment: bool = Field(alias="waterAdjustment", default=False)
    
    # Documentation
    use_for: str | None = Field(alias="useFor", default=None)
    notes: str | None = None
    substitutes: str | None = None
    user_notes: str | None = Field(alias="userNotes", default=None)
    
    # Dates
    best_before_date: InventoryDate = Field(alias="bestBeforeDate", default=None)
    manufacturing_date: InventoryDate = Field(alias="manufacturingDate", default=None)
    
    # Optional inventory link
    inventory: Measurement | None = None
    hidden: bool = False
    
    # ID may be null for custom recipe entries
    id: str | None = Field(alias="_id", default=None)

    model_config = {
        "populate_by_name": True,
    }


class BatchMisc(RecipeMisc, BatchStock):
    """Ingredient addition with batch inventory tracking."""

    model_config = {
        "populate_by_name": True,
    }


class MiscList(RootModel[List[Misc]]):
    """A collection of miscellaneous items."""
    pass
