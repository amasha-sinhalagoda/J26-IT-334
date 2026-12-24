from datetime import date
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


class ExpandedLandslideFeatures(LandslideFeatures):
    elevation_m: FiniteFloat
    slope_deg: FiniteFloat
    terrain_flat: FiniteFloat
    aspect_sin: FiniteFloat
    aspect_cos: FiniteFloat
    rain_1d_mm: FiniteFloat
    rain_3d_mm: FiniteFloat
    rain_7d_mm: FiniteFloat
    rain_14d_mm: FiniteFloat
    rain_30d_mm: FiniteFloat
    max_daily_rain_7d_mm: FiniteFloat
    rainfall_days_7d: FiniteFloat
    road_nearest_m: FiniteFloat
    road_density_250m_km_per_km2: FiniteFloat
    road_density_500m_km_per_km2: FiniteFloat
    drainage_nearest_m: FiniteFloat
    drainage_density_250m_km_per_km2: FiniteFloat
    drainage_density_500m_km_per_km2: FiniteFloat


class LandslidePredictionRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    latitude: FiniteFloat = Field(ge=-90, le=90)
    longitude: FiniteFloat = Field(ge=-180, le=180)
    features: LandslideFeatures | ExpandedLandslideFeatures


class LandslideAssessmentRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    latitude: FiniteFloat = Field(ge=-90, le=90)
    longitude: FiniteFloat = Field(ge=-180, le=180)
    assessment_date: date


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


class FactorContribution(BaseModel):
    feature: str
    group: str
    value: float
    shap_value: float
    absolute_share: float = Field(ge=0, le=1)
    direction: str


class FactorGroupAttribution(BaseModel):
    environmental_signed_total: float
    human_induced_signed_total: float
    environmental_absolute_share: float = Field(ge=0, le=1)
    human_induced_absolute_share: float = Field(ge=0, le=1)


class LandslideExplanationResponse(LandslidePredictionResponse):
    explanation_method: str
    explanation_scope: str
    baseline_log_odds: float
    model_output_log_odds: float
    factor_attribution: FactorGroupAttribution
    factors: list[FactorContribution]
    explanation_warning: str


class LandslideAssessmentResponse(LandslideExplanationResponse):
    assessment_id: UUID
    prediction_id: UUID
    latitude: float
    longitude: float
    assessment_date: date
    generated_features: dict[str, float]
    feature_sources: dict[str, str]
    feature_warnings: list[str]
