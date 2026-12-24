from __future__ import annotations

from datetime import date, datetime, time, timezone
from typing import Any
from uuid import UUID

from geoalchemy2.elements import WKTElement
from sqlalchemy.orm import Session

from app.db.models import AssessmentLocation, AuditLog, ComponentPrediction, RiskAssessment


class LandslideAssessmentRepository:
    """Persist one completed component assessment and its append-only audit event."""

    def __init__(self, session: Session) -> None:
        self.session = session

    def save_completed(
        self,
        *,
        request_id: UUID,
        latitude: float,
        longitude: float,
        assessment_date: date,
        generated_features: dict[str, float],
        feature_sources: dict[str, str],
        feature_warnings: list[str],
        explanation: dict[str, Any],
    ) -> tuple[UUID, UUID]:
        now = datetime.now(timezone.utc)
        assessment_time = datetime.combine(assessment_date, time.min, tzinfo=timezone.utc)
        point = WKTElement(f"POINT({longitude} {latitude})", srid=4326)

        location = AssessmentLocation(
            latitude=latitude,
            longitude=longitude,
            elevation_m=generated_features.get("elevation_m"),
            geometry=point,
        )
        self.session.add(location)
        self.session.flush()

        assessment = RiskAssessment(
            location_id=location.id,
            status="completed",
            assessment_time=assessment_time,
            overall_risk_score=float(explanation["calibrated_probability"]),
            explanation={
                "component": "landslide",
                "factor_attribution": explanation["factor_attribution"],
                "explanation_warning": explanation["explanation_warning"],
                "feature_warnings": feature_warnings,
            },
            completed_at=now,
        )
        self.session.add(assessment)
        self.session.flush()

        prediction = ComponentPrediction(
            assessment_id=assessment.id,
            component="landslide",
            model_name=explanation["model"]["name"],
            model_version=explanation["model"]["version"],
            raw_probability=float(explanation["raw_probability"]),
            calibrated_probability=float(explanation["calibrated_probability"]),
            threshold=float(explanation["development_threshold"]),
            decision=bool(explanation["risk_detected"]),
            input_snapshot={
                "assessment_date": assessment_date.isoformat(),
                "features": generated_features,
                "sources": feature_sources,
                "warnings": feature_warnings,
            },
            explanation={
                "method": explanation["explanation_method"],
                "scope": explanation["explanation_scope"],
                "baseline_log_odds": explanation["baseline_log_odds"],
                "model_output_log_odds": explanation["model_output_log_odds"],
                "factor_attribution": explanation["factor_attribution"],
                "factors": explanation["factors"],
                "warning": explanation["explanation_warning"],
            },
        )
        self.session.add(prediction)
        self.session.flush()

        self.session.add(
            AuditLog(
                action="landslide.assessment.completed",
                entity_type="risk_assessment",
                entity_id=assessment.id,
                request_id=str(request_id),
                new_values={
                    "prediction_id": str(prediction.id),
                    "model": explanation["model"],
                    "calibrated_probability": explanation["calibrated_probability"],
                    "risk_detected": explanation["risk_detected"],
                },
            )
        )
        self.session.commit()
        return assessment.id, prediction.id

