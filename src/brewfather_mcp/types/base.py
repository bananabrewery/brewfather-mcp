# Modified by Banana Brewery from brewfather/brewfather-mcp. See NOTICE.
from datetime import datetime
from decimal import Decimal
from enum import StrEnum
from typing import Annotated

from pydantic import BaseModel, BeforeValidator, Field, FiniteFloat


def numeric_input(value):
    """Keep numeric strings from older devices, but never turn true into 1.0 SG."""
    if isinstance(value, bool):
        raise ValueError("A boolean is not a measurement")
    if isinstance(value, str) and "_" in value:
        raise ValueError("Numeric strings cannot contain digit separators")
    return value


Measurement = Annotated[FiniteFloat, BeforeValidator(numeric_input)]
Quantity = Annotated[Decimal, Field(allow_inf_nan=False), BeforeValidator(numeric_input)]


class ReadEnum(StrEnum):
    """Preserve new API values without rejecting the entire response."""
    @classmethod
    def _missing_(cls, value):
        if isinstance(value, str):
            member = str.__new__(cls, value)
            member._name_ = None
            member._value_ = value
            return member
        return None


class Tag(BaseModel):
    display: str | None = None
    value: str | None = None

    def __str__(self):
        return self.display or self.value or ""


class Timestamp(BaseModel):
    """Represents a timestamp with seconds and nanoseconds."""

    seconds: int = Field(alias="_seconds")
    nanoseconds: int = Field(alias="_nanoseconds")

    def to_datetime(self) -> datetime:
        """Convert the timestamp to a Python datetime object."""
        return datetime.fromtimestamp(self.seconds + (self.nanoseconds / 1e9))
    
class VersionedModel(BaseModel):
    data_rev: str | None = Field(alias="_data_rev", default=None)
    created_at: str | None = Field(alias="createdAt", default=None)
    updated_at: str | None = Field(alias="updatedAt", default=None)
    # Version tracking fields found in API responses (but not always)
    version: str | None = Field(alias="_version", default=None)
    created: Timestamp | None = Field(alias="_created", default=None)
    timestamp: Timestamp | None = Field(alias="_timestamp", default=None)
    timestamp_ms: int | None = Field(alias="_timestamp_ms", default=None)
    rev: str | None = Field(alias="_rev", default=None)

class CarbonationType(ReadEnum):
    SUGAR = "Sugar"
    KEG_FORCE = "Keg (Force)"
    KEG_FORCE_QUICK = "Keg (Force Quick)"
    KEG_SUGAR = "Keg (Sugar)"
    CO2_TABS = "CO2 Tabs"

class FgFormula(ReadEnum):
    NORMAL = "normal"
    ADVANCED = "adv"

class IbuFormula(ReadEnum):
    TINSETH = "tinseth"
    RAGER = "rager"


class MashStepType(ReadEnum):
    INFUSION = "Infusion"
    TEMPERATURE = "Temperature"
    DECOCTION = "Decoction"

class FermentationStepType(ReadEnum):
    PRIMARY = "Primary"
    SECONDARY = "Secondary"
    TERTIARY = "Tertiary"
    CARBONATION = "Carbonation"
    CONDITIONING = "Conditioning"
    COLD_CRASH = "Cold Crash"


class MashStep(BaseModel):
    """Single step in a mash schedule"""
    name: str | None = None
    type: MashStepType
    step_temp: float = Field(alias="stepTemp")
    step_time: float = Field(alias="stepTime")
    ramp_time: int | None = Field(alias="rampTime", default=None)
    infuse_temp: float | None = Field(alias="infuseTemp", default=None)
    infuse_amount: float | None = Field(alias="infuseAmount", default=None)
    display_step_temp: float | None = Field(alias="displayStepTemp", default=None)

class MashSchedule(BaseModel):
    """Mash schedule with multiple steps"""
    name: str
    steps: list[MashStep]

class BoilStep(BaseModel):
    """Single step in a boil schedule"""
    name: str
    time: int

class EquipmentProfile(BaseModel):
    name: str
class EquipmentProfileDetail(EquipmentProfile):
    """Equipment profile with brewing equipment settings"""
    name: str
    batch_size: float = Field(alias="batchSize")
    efficiency: float
    mash_efficiency: float = Field(alias="mashEfficiency")
    boil_size: float = Field(alias="boilSize")
    boil_time: int = Field(alias="boilTime")
    
    # Volume settings
    bottling_volume: float = Field(alias="bottlingVolume")
    fermenter_volume: float = Field(alias="fermenterVolume")
    trub_chiller_loss: float = Field(alias="trubChillerLoss")
    post_boil_kettle_vol: float = Field(alias="postBoilKettleVol")
    boil_off_per_hr: float = Field(alias="boilOffPerHr")
    
    # Mash settings
    mash_tun_dead_space: float = Field(alias="mashTunDeadSpace")
    mash_water_max: float = Field(alias="mashWaterMax")
    mash_water_volume_limit_enabled: bool = Field(alias="mashWaterVolumeLimitEnabled")
    sparge_temperature: float = Field(alias="spargeTemperature")
    grain_temperature: float = Field(alias="grainTemperature")
    ambient_temperature: float = Field(alias="ambientTemperature")
    
    # Efficiency settings
    efficiency_type: str = Field(alias="efficiencyType")
    calc_mash_efficiency: bool = Field(alias="calcMashEfficiency")
    evaporation_rate: float = Field(alias="evaporationRate")
    
    # Hop utilization
    hop_utilization: float = Field(alias="hopUtilization")
    calc_aroma_hop_utilization: bool = Field(alias="calcAromaHopUtilization")
    aroma_hop_utilization: float = Field(alias="aromaHopUtilization")
    hopstand_temperature: float = Field(alias="hopstandTemperature")
    
    # Loss estimates
    fermenter_loss: float | None = Field(alias="fermenterLoss", default=None)
    fermenter_loss_estimate: float = Field(alias="fermenterLossEstimate")
    
    # Calculation flags
    calc_boil_volume: bool = Field(alias="calcBoilVolume")
    mash_water_formula: str | None = Field(alias="mashWaterFormula", default=None)
    sparge_water_formula: str | None = Field(alias="spargeWaterFormula", default=None)

    model_config = {
        "populate_by_name": True,
    }

class FermentationStep(BaseModel):
    """Single step in a fermentation schedule"""
    type: FermentationStepType
    name: str | None = None
    actual_ramp_time: float | None = Field(alias="actualRampTime", default=None)
    step_temp: float = Field(alias="stepTemp")
    step_time: float = Field(alias="stepTime")
    actual_time: float | None = Field(alias="actualTime", default=None)
    display_step_temp: float | None = Field(alias="displayStepTemp", default=None)
    display_pressure: float | None = Field(alias="displayPressure", default=None)
    pressure: float | None = None
    ramp: float | None = None

class FermentationSchedule(BaseModel):
    """Fermentation schedule with multiple steps"""
    name: str
    steps: list[FermentationStep]

    model_config = {
        "populate_by_name": True,
    }

class WaterProfile(BaseModel):
    """Water profile with mineral content and pH"""
    name: str | None = None
    type: str = "source"
    calcium: float | None = None
    magnesium: float | None = None
    sodium: float | None = None
    chloride: float | None = None
    sulfate: float | None = None
    bicarbonate: float | None = None
    ph: float | None = None
    hardness: float | None = None
    alkalinity: float | None = None
    residual_alkalinity: float | None = Field(alias="residualAlkalinity", default=None)

class WaterAdjustment(BaseModel):
    """Water adjustment amounts"""
    calcium: float = 0
    magnesium: float = 0
    sodium: float = 0
    chloride: float = 0
    sulfate: float = 0
    bicarbonate: float = 0
    volume: float | None = None
    calcium_chloride: float | None = Field(alias="calciumChloride", default=None)
    calcium_sulfate: float | None = Field(alias="calciumSulfate", default=None)
    magnesium_sulfate: float | None = Field(alias="magnesiumSulfate", default=None)
    sodium_chloride: float | None = Field(alias="sodiumChloride", default=None)
    sodium_bicarbonate: float | None = Field(alias="sodiumBicarbonate", default=None)

class WaterSettings(BaseModel):
    """Complete water profile and adjustment settings"""
    target: WaterProfile | None = None
    source: WaterProfile | None = None
    mash: WaterProfile | None = None
    sparge: WaterProfile | None = None
    total: WaterProfile | None = None
    mash_adjustments: WaterAdjustment | None = Field(alias="mashAdjustments", default=None)
    sparge_adjustments: WaterAdjustment | None = Field(alias="spargeAdjustments", default=None)
    total_adjustments: WaterAdjustment | None = Field(alias="totalAdjustments", default=None)
    enable_sparge_adjustments: bool | None = Field(alias="enableSpargeAdjustments", default=None)
    mash_ph: float | None = Field(alias="mashPh", default=None)
    acid_ph_adjustment: float | None = Field(alias="acidPhAdjustment", default=None)
    sparge_acid_ph_adjustment: float | None = Field(alias="spargeAcidPhAdjustment", default=None)

    model_config = {
        "populate_by_name": True,
    }
