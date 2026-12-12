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
from app.schemas.landslide import LandslideFeatures


RESEARCH_WARNING = (
    "Research model without independent external validation; do not use it "
    "as an autonomous evacuation or public-alert decision."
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

    @property
    def identity(self) -> dict[str, str]:
        return {
            "name": str(self.bundle["model_name"]),
            "version": str(self.bundle["model_version"]),
        }

    def predict(self, features: LandslideFeatures) -> dict[str, Any]:
        values = features.model_dump()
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


@lru_cache(maxsize=1)
def get_landslide_service() -> LandslideModelService:
    return LandslideModelService(settings.model_path)
