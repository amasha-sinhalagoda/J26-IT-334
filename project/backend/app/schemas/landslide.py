from typing import Annotated
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field


FiniteFloat = Annotated[float, Field(allow_inf_nan=False)]


class LandslideFeatures(BaseModel):
    model_config = ConfigDict(extra="forbid")

    soil_clay_0_30: FiniteFloat
    soil_sand_0_30: FiniteFloat
    soil_silt_0_30: FiniteFloat
    soil_oc_0_30: FiniteFloat
    soil_ph_0_30: FiniteFloat
    soil_bd_0_30: FiniteFloat
    soil_awc_0_30: FiniteFloat
    soil_clay_gradient: FiniteFloat
    soil_cec_0_30: FiniteFloat
    soil_clay_60_100: FiniteFloat


class LandslidePredictionRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    latitude: FiniteFloat = Field(ge=-90, le=90)
    longitude: FiniteFloat = Field(ge=-180, le=180)
    features: LandslideFeatures


class ModelIdentity(BaseModel):
    name: str
    version: str


class LandslidePredictionResponse(BaseModel):
    request_id: UUID
    component: str = "landslide"
    model: ModelIdentity
    raw_probability: float = Field(ge=0, le=1)
    calibrated_probability: float = Field(ge=0, le=1)
    development_threshold: float = Field(ge=0, le=1)
    risk_detected: bool
    out_of_range_features: list[str]
    warnings: list[str]


class LandslideModelInfo(BaseModel):
    model: ModelIdentity
    feature_names: list[str]
    development_threshold: float
    intended_use: str
    production_ready: bool = False
