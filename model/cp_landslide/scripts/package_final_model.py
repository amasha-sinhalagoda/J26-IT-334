"""Train, calibrate, verify, and package the selected landslide model."""

from __future__ import annotations

import argparse
import hashlib
import json
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import joblib
import lightgbm
import numpy as np
import pandas as pd
import sklearn
from lightgbm import LGBMClassifier
from sklearn.metrics import average_precision_score, brier_score_loss, roc_auc_score
from sklearn.model_selection import ParameterGrid

from calibrate_and_select_threshold import (
    calibrate,
    choose_threshold,
    classification_metrics,
    fit_calibrator,
)
from train_spatial_cv import SOIL_FEATURES, validate_data


RANDOM_SEED = 42
MODEL_NAME = "idmers_landslide_soil_lightgbm"
MODEL_VERSION = "1.0.0"
PARAMETER_GRID = {
    "n_estimators": [200, 400],
    "learning_rate": [0.03],
    "num_leaves": [15, 31],
    "min_child_samples": [20],
    "subsample": [0.8],
    "colsample_bytree": [0.8],
    "reg_lambda": [1.0],
}


def parse_args() -> argparse.Namespace:
    root = Path(__file__).resolve().parents[1]
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--input", type=Path,
        default=root / "data" / "processed" / "dataset_temporal_power_terrain.csv",
    )
    parser.add_argument(
        "--output-dir", type=Path,
        default=root / "artifacts" / "final_model" / MODEL_VERSION,
    )
    parser.add_argument("--target-recall", type=float, default=0.80)
    return parser.parse_args()


def sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def build_model(parameters: dict[str, Any]) -> LGBMClassifier:
    return LGBMClassifier(
        **parameters,
        class_weight="balanced",
        verbosity=-1,
        n_jobs=-1,
        random_state=RANDOM_SEED,
    )


def spatial_oof(data: pd.DataFrame, parameters: dict[str, Any]) -> np.ndarray:
    probability = np.full(len(data), np.nan)
    for fold in sorted(data["fold"].unique()):
        train = data["fold"].ne(fold)
        test = ~train
        model = build_model(parameters)
        model.fit(data.loc[train, SOIL_FEATURES], data.loc[train, "label"])
        probability[test.to_numpy()] = model.predict_proba(data.loc[test, SOIL_FEATURES])[:, 1]
    if np.isnan(probability).any():
        raise RuntimeError("Some records did not receive an out-of-fold prediction.")
    return probability


def select_parameters(data: pd.DataFrame) -> tuple[dict[str, Any], pd.DataFrame, np.ndarray]:
    rows = []
    predictions: dict[str, np.ndarray] = {}
    labels = data["label"].to_numpy()
    for parameters in ParameterGrid(PARAMETER_GRID):
        key = json.dumps(parameters, sort_keys=True)
        probability = spatial_oof(data, parameters)
        predictions[key] = probability
        rows.append({
            "parameters": key,
            "pr_auc": average_precision_score(labels, probability),
            "roc_auc": roc_auc_score(labels, probability),
            "brier": brier_score_loss(labels, probability),
        })
    results = pd.DataFrame(rows).sort_values(
        ["pr_auc", "roc_auc", "brier"], ascending=[False, False, True]
    ).reset_index(drop=True)
    best_key = results.loc[0, "parameters"]
    return json.loads(best_key), results, predictions[best_key]


def feature_schema(data: pd.DataFrame) -> dict[str, Any]:
    descriptions = {
        "soil_clay_0_30": "Clay percentage in the 0-30 cm layer",
        "soil_sand_0_30": "Sand percentage in the 0-30 cm layer",
        "soil_silt_0_30": "Silt percentage in the 0-30 cm layer",
        "soil_oc_0_30": "Organic carbon in the 0-30 cm layer",
        "soil_ph_0_30": "Soil pH in the 0-30 cm layer",
        "soil_bd_0_30": "Bulk density in the 0-30 cm layer",
        "soil_awc_0_30": "Available water capacity in the 0-30 cm layer",
        "soil_clay_gradient": "Difference in clay content between deep and surface soil",
        "soil_cec_0_30": "Cation exchange capacity in the 0-30 cm layer",
        "soil_clay_60_100": "Clay percentage in the 60-100 cm layer",
    }
    return {
        "schema_version": "1.0",
        "strict_feature_order": SOIL_FEATURES,
        "missing_values_allowed": False,
        "additional_features_allowed": False,
        "features": [
            {
                "name": feature, "dtype": "float64", "required": True,
                "description": descriptions[feature],
                "training_min": float(data[feature].min()),
                "training_max": float(data[feature].max()),
            }
            for feature in SOIL_FEATURES
        ],
    }


def model_card(metadata: dict[str, Any], validation: dict[str, Any]) -> str:
    return f"""# ID-MERS Landslide Model Card

## Model

- Name: `{metadata['model_name']}`
- Version: `{metadata['model_version']}`
- Algorithm: LightGBM binary classifier with Platt probability calibration
- Intended region: Nuwara Eliya research area, Sri Lanka
- Decision threshold: `{metadata['development_threshold']:.6f}` calibrated probability

## Intended use

Research decision support for landslide susceptibility. The model may contribute
to a wider risk-assessment pipeline but must not independently trigger public
evacuation or emergency alerts.

## Inputs

Ten static soil properties listed in `feature_schema.json`. Feature order and
units must match the training pipeline. Missing or out-of-range inputs should be
rejected or explicitly flagged by the serving API.

## Spatial cross-validation performance

- PR-AUC: `{validation['pr_auc']:.4f}`
- ROC-AUC: `{validation['roc_auc']:.4f}`
- Brier score, raw probabilities: `{validation['brier_raw']:.4f}`
- Development-policy recall: `{validation['recall']:.4f}`
- Development-policy precision: `{validation['precision']:.4f}`
- Development-policy specificity: `{validation['specificity']:.4f}`

## Limitations

- No independent external test dataset is currently available.
- The threshold was developed from spatial out-of-fold predictions and is not a
  production safety guarantee.
- The model uses static soil properties and does not represent real-time rainfall.
- Performance varies geographically and cutting-related failures remain a known
  concern.
- Calibration fitted to cross-validation predictions is applied to a final model
  trained on all records; monitor calibration after deployment.

## Safety and monitoring

Log model version, inputs, raw probability, calibrated probability, threshold,
and decision. Monitor input ranges, alert rate, calibration, geographic drift,
false negatives, and subgroup recall. Human review and the rule-based alert
decision engine remain required.
"""


def main() -> None:
    args = parse_args()
    if not 0 < args.target_recall <= 1:
        raise ValueError("--target-recall must be in (0, 1].")
    data = pd.read_csv(args.input)
    validate_data(data)
    parameters, tuning, oof_raw = select_parameters(data)
    labels = data["label"].to_numpy()
    calibrator = fit_calibrator(labels, oof_raw)
    oof_calibrated = calibrate(calibrator, oof_raw)
    selection = choose_threshold(labels, oof_calibrated, args.target_recall)
    threshold = selection["threshold"]
    policy = classification_metrics(labels, oof_calibrated, threshold)

    final_model = build_model(parameters)
    final_model.fit(data[SOIL_FEATURES], data["label"])
    args.output_dir.mkdir(parents=True, exist_ok=True)
    bundle_path = args.output_dir / "model_bundle.joblib"
    bundle = {
        "model": final_model,
        "calibrator": calibrator,
        "features": SOIL_FEATURES,
        "threshold": threshold,
        "model_name": MODEL_NAME,
        "model_version": MODEL_VERSION,
    }
    joblib.dump(bundle, bundle_path)

    raw_full = final_model.predict_proba(data[SOIL_FEATURES])[:, 1]
    example = data.iloc[0][SOIL_FEATURES].astype(float).to_dict()
    reloaded = joblib.load(bundle_path)
    example_frame = pd.DataFrame([example], columns=reloaded["features"])
    raw_example = float(reloaded["model"].predict_proba(example_frame)[:, 1][0])
    calibrated_example = float(calibrate(reloaded["calibrator"], np.array([raw_example]))[0])

    validation = {
        "evaluation": "five-fold spatial out-of-fold development evaluation",
        "rows": len(data), "positives": int(labels.sum()),
        "pr_auc": average_precision_score(labels, oof_raw),
        "roc_auc": roc_auc_score(labels, oof_raw),
        "brier_raw": brier_score_loss(labels, oof_raw),
        "brier_calibrated": brier_score_loss(labels, oof_calibrated),
        **policy,
    }
    metadata = {
        "created_at_utc": datetime.now(timezone.utc).isoformat(),
        "model_name": MODEL_NAME, "model_version": MODEL_VERSION,
        "algorithm": "LightGBM", "random_seed": RANDOM_SEED,
        "features": SOIL_FEATURES, "parameters": parameters,
        "target_recall": args.target_recall,
        "development_threshold": threshold,
        "calibration": {
            "method": "Platt logistic calibration fitted on spatial OOF predictions",
            "intercept": float(calibrator.intercept_[0]),
            "coefficient": float(calibrator.coef_[0, 0]),
        },
        "training_data_sha256": sha256(args.input),
        "dependencies": {
            "python_compatibility": ">=3.11,<3.14",
            "lightgbm": lightgbm.__version__, "scikit_learn": sklearn.__version__,
            "pandas": pd.__version__, "numpy": np.__version__,
            "joblib": joblib.__version__,
        },
    }
    schema = feature_schema(data)
    verification = {
        "bundle_reload_passed": True,
        "feature_count": len(reloaded["features"]),
        "training_probability_min": float(raw_full.min()),
        "training_probability_max": float(raw_full.max()),
        "example_raw_probability": raw_example,
        "example_calibrated_probability": calibrated_example,
        "example_decision": bool(calibrated_example >= threshold),
    }

    tuning.to_csv(args.output_dir / "final_parameter_selection.csv", index=False)
    pd.DataFrame({
        "sample_id": data["sample_id"], "label": labels, "fold": data["fold"],
        "raw_probability": oof_raw, "calibrated_probability": oof_calibrated,
        "predicted_label": (oof_calibrated >= threshold).astype(int),
    }).to_csv(args.output_dir / "final_oof_predictions.csv", index=False)
    (args.output_dir / "feature_schema.json").write_text(json.dumps(schema, indent=2), encoding="utf-8")
    (args.output_dir / "model_metadata.json").write_text(json.dumps(metadata, indent=2), encoding="utf-8")
    (args.output_dir / "validation_metrics.json").write_text(json.dumps(validation, indent=2), encoding="utf-8")
    (args.output_dir / "verification.json").write_text(json.dumps(verification, indent=2), encoding="utf-8")
    (args.output_dir / "example_request.json").write_text(json.dumps({"features": example}, indent=2), encoding="utf-8")
    (args.output_dir / "MODEL_CARD.md").write_text(model_card(metadata, validation), encoding="utf-8")

    artifact_files = [path for path in args.output_dir.iterdir() if path.is_file() and path.name != "manifest.json"]
    manifest = {
        "model_name": MODEL_NAME, "model_version": MODEL_VERSION,
        "files": {path.name: sha256(path) for path in sorted(artifact_files)},
    }
    (args.output_dir / "manifest.json").write_text(json.dumps(manifest, indent=2), encoding="utf-8")
    print(json.dumps({"parameters": parameters, "threshold": threshold, "validation": validation, "verification": verification}, indent=2))


if __name__ == "__main__":
    main()
