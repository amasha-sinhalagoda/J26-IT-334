from __future__ import annotations

import hashlib
import json
from functools import lru_cache
from pathlib import Path
from typing import Any

import joblib
import numpy as np
import pandas as pd

from app.core.config import settings
from app.schemas.landslide import ExpandedLandslideFeatures, LandslideFeatures


RESEARCH_WARNING = (
    "Research model without independent external validation; do not use it "
    "as an autonomous evacuation or public-alert decision."
)
ATTRIBUTION_WARNING = (
    "SHAP values describe this model's feature attribution, not physical causality. "
    "Human-related road and drainage inputs are exposure proxies and do not prove "
    "road cuts, road damage, or blocked drainage."
)


class ModelArtifactError(RuntimeError):
    """Raised when a model package is absent, corrupt, or incompatible."""


def file_sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


class LandslideModelService:
    def __init__(self, bundle_path: Path) -> None:
        self.bundle_path = bundle_path.resolve()
        package_dir = self.bundle_path.parent
        required = {
            "bundle": self.bundle_path,
            "manifest": package_dir / "manifest.json",
            "schema": package_dir / "feature_schema.json",
            "metadata": package_dir / "model_metadata.json",
        }
        missing = [name for name, path in required.items() if not path.is_file()]
        if missing:
            raise ModelArtifactError(f"Missing model package files: {', '.join(missing)}")

        manifest = json.loads(required["manifest"].read_text(encoding="utf-8"))
        expected_hash = manifest.get("files", {}).get(self.bundle_path.name)
        if not expected_hash or file_sha256(self.bundle_path) != expected_hash:
            raise ModelArtifactError("Model bundle checksum verification failed.")

        self.feature_schema = json.loads(required["schema"].read_text(encoding="utf-8"))
        self.metadata = json.loads(required["metadata"].read_text(encoding="utf-8"))
        try:
            self.bundle: dict[str, Any] = joblib.load(self.bundle_path)
        except Exception as exc:
            raise ModelArtifactError("Model bundle could not be loaded.") from exc

        self.features = list(self.bundle.get("features", []))
        schema_features = self.feature_schema.get("strict_feature_order", [])
        if self.features != schema_features:
            raise ModelArtifactError("Bundle features do not match feature_schema.json.")
        if self.bundle.get("model_name") != self.metadata.get("model_name"):
            raise ModelArtifactError("Model identity differs between bundle and metadata.")
        if self.bundle.get("model_version") != self.metadata.get("model_version"):
            raise ModelArtifactError("Model version differs between bundle and metadata.")
        threshold = float(self.bundle.get("threshold", np.nan))
        if not np.isfinite(threshold) or not 0 < threshold < 1:
            raise ModelArtifactError("Bundle contains an invalid decision threshold.")
        self.threshold = threshold
        self.ranges = {
            feature["name"]: (feature["training_min"], feature["training_max"])
            for feature in self.feature_schema.get("features", [])
        }
        self._explainer: Any | None = None

    @property
    def identity(self) -> dict[str, str]:
        return {
            "name": str(self.bundle["model_name"]),
            "version": str(self.bundle["model_version"]),
        }

    def _feature_values(
        self, features: LandslideFeatures | ExpandedLandslideFeatures
    ) -> dict[str, float]:
        values = features.model_dump()
        supplied = set(values)
        expected = set(self.features)
        if supplied != expected:
            missing = sorted(expected - supplied)
            extra = sorted(supplied - expected)
            raise ModelArtifactError(
                f"Feature contract differs from loaded model; missing={missing}, extra={extra}."
            )
        return values

    def predict(
        self, features: LandslideFeatures | ExpandedLandslideFeatures
    ) -> dict[str, Any]:
        values = self._feature_values(features)
        frame = pd.DataFrame([[values[name] for name in self.features]], columns=self.features)
        raw_probability = float(self.bundle["model"].predict_proba(frame)[0, 1])
        clipped = np.clip(raw_probability, 1e-6, 1 - 1e-6)
        logit = np.array([[np.log(clipped / (1 - clipped))]])
        calibrated_probability = float(self.bundle["calibrator"].predict_proba(logit)[0, 1])
        if not np.isfinite(raw_probability) or not np.isfinite(calibrated_probability):
            raise ModelArtifactError("Model returned a non-finite probability.")

        out_of_range = [
            name
            for name, value in values.items()
            if name in self.ranges and not self.ranges[name][0] <= value <= self.ranges[name][1]
        ]
        warnings = [RESEARCH_WARNING]
        if out_of_range:
            warnings.append(
                "One or more inputs are outside the training range; the prediction may be unreliable."
            )
        return {
            "model": self.identity,
            "raw_probability": raw_probability,
            "calibrated_probability": calibrated_probability,
            "development_threshold": self.threshold,
            "risk_detected": calibrated_probability >= self.threshold,
            "out_of_range_features": out_of_range,
            "warnings": warnings,
        }

    def explain(
        self, features: LandslideFeatures | ExpandedLandslideFeatures
    ) -> dict[str, Any]:
        prediction = self.predict(features)
        values = self._feature_values(features)
        frame = pd.DataFrame([[values[name] for name in self.features]], columns=self.features)
        if self._explainer is None:
            try:
                import shap

                self._explainer = shap.TreeExplainer(self.bundle["model"])
            except Exception as exc:
                raise ModelArtifactError("TreeSHAP explainer could not be initialized.") from exc
        try:
            explanation = self._explainer(frame)
            shap_values = np.asarray(explanation.values[0], dtype=float)
            baseline = float(np.asarray(explanation.base_values).reshape(-1)[0])
        except Exception as exc:
            raise ModelArtifactError("TreeSHAP could not explain the prediction.") from exc
        if shap_values.shape != (len(self.features),) or not np.isfinite(shap_values).all():
            raise ModelArtifactError("TreeSHAP returned invalid feature contributions.")

        model_output = baseline + float(shap_values.sum())
        raw_score = float(self.bundle["model"].predict(frame, raw_score=True)[0])
        if not np.isclose(model_output, raw_score, rtol=1e-5, atol=1e-6):
            raise ModelArtifactError("TreeSHAP contributions failed the additivity check.")
        absolute_total = float(np.abs(shap_values).sum())
        configured_groups = self.bundle.get("feature_groups", {})
        feature_groups = {
            feature: group
            for group, members in configured_groups.items()
            for feature in members
        }
        for feature in self.features:
            feature_groups.setdefault(feature, "environmental.soil")
        factors = []
        environmental_signed = 0.0
        human_signed = 0.0
        environmental_absolute = 0.0
        human_absolute = 0.0
        for feature, shap_value in zip(self.features, shap_values, strict=True):
            group = feature_groups[feature]
            if group.startswith("human_induced."):
                human_signed += float(shap_value)
                human_absolute += abs(float(shap_value))
            else:
                environmental_signed += float(shap_value)
                environmental_absolute += abs(float(shap_value))
            factors.append(
                {
                    "feature": feature,
                    "group": group,
                    "value": float(values[feature]),
                    "shap_value": float(shap_value),
                    "absolute_share": float(abs(shap_value) / absolute_total) if absolute_total else 0.0,
                    "direction": "increased_risk" if shap_value > 0 else "decreased_risk" if shap_value < 0 else "neutral",
                }
            )
        factors.sort(key=lambda item: item["absolute_share"], reverse=True)
        return {
            **prediction,
            "explanation_method": str(
                self.bundle.get("explanation_method", "TreeSHAP")
            ),
            "explanation_scope": (
                "environmental_and_human_proxies"
                if any(group.startswith("human_induced.") for group in feature_groups.values())
                else "environmental_soil_only"
            ),
            "baseline_log_odds": baseline,
            "model_output_log_odds": model_output,
            "factor_attribution": {
                "environmental_signed_total": environmental_signed,
                "human_induced_signed_total": human_signed,
                "environmental_absolute_share": (
                    environmental_absolute / absolute_total if absolute_total else 0.0
                ),
                "human_induced_absolute_share": (
                    human_absolute / absolute_total if absolute_total else 0.0
                ),
            },
            "factors": factors,
            "explanation_warning": ATTRIBUTION_WARNING,
        }


@lru_cache(maxsize=1)
def get_landslide_service() -> LandslideModelService:
    return LandslideModelService(settings.model_path)
