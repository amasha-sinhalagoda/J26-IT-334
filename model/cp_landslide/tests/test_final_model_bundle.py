"""Smoke tests for the packaged landslide inference bundle."""

from __future__ import annotations

import json
from pathlib import Path

import joblib
import numpy as np
import pandas as pd


MODEL_DIR = Path(__file__).resolve().parents[1] / "artifacts" / "final_model" / "1.0.0"


def test_bundle_contract_and_prediction() -> None:
    bundle = joblib.load(MODEL_DIR / "model_bundle.joblib")
    request = json.loads((MODEL_DIR / "example_request.json").read_text(encoding="utf-8"))
    schema = json.loads((MODEL_DIR / "feature_schema.json").read_text(encoding="utf-8"))

    assert bundle["model_version"] == "1.0.0"
    assert bundle["features"] == schema["strict_feature_order"]
    assert list(request["features"]) == bundle["features"]
    assert 0 < bundle["threshold"] < 1

    frame = pd.DataFrame([request["features"]], columns=bundle["features"])
    raw_probability = bundle["model"].predict_proba(frame)[:, 1]
    clipped = np.clip(raw_probability, 1e-6, 1 - 1e-6)
    logits = np.log(clipped / (1 - clipped)).reshape(-1, 1)
    calibrated_probability = bundle["calibrator"].predict_proba(logits)[:, 1]

    assert np.isfinite(raw_probability).all()
    assert np.isfinite(calibrated_probability).all()
    assert 0 <= raw_probability[0] <= 1
    assert 0 <= calibrated_probability[0] <= 1


def test_manifest_covers_bundle() -> None:
    manifest = json.loads((MODEL_DIR / "manifest.json").read_text(encoding="utf-8"))
    assert manifest["model_version"] == "1.0.0"
    assert "model_bundle.joblib" in manifest["files"]
