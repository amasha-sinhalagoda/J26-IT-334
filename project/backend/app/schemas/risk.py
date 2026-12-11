from datetime import datetime
from enum import StrEnum

from pydantic import BaseModel, Field


class AlertLevel(StrEnum):
    LOW = "low"
    WATCH = "watch"
    WARNING = "warning"
    EVACUATE = "evacuate"


class RiskAssessment(BaseModel):
    area_id: str
    assessed_at: datetime
    flood_risk: float = Field(ge=0, le=1)
    landslide_probability: float = Field(ge=0, le=1)
    population_exposure: int = Field(ge=0)
    confidence: float = Field(ge=0, le=1)
    explanation: list[str] = Field(default_factory=list)


class AlertDecision(BaseModel):
    area_id: str
    level: AlertLevel
    reasons: list[str]
    decided_at: datetime
