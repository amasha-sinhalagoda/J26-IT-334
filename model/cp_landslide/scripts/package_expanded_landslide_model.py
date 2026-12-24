"""Package the nested-validated environmental plus human-factor model."""

from __future__ import annotations

import argparse
import hashlib
import json
from datetime import datetime, timezone
from pathlib import Path

import joblib
import lightgbm
import numpy as np
import pandas as pd
import sklearn
from lightgbm import LGBMClassifier
from sklearn.metrics import average_precision_score, brier_score_loss, roc_auc_score

from calibrate_and_select_threshold import (
    calibrate,
    choose_threshold,
    classification_metrics,
    fit_calibrator,
)
from nested_human_factor_spatial_cv import CANDIDATES, HUMAN_FEATURES
from train_spatial_cv import RAINFALL_FEATURES, SOIL_FEATURES, TERRAIN_FEATURES


MODEL_NAME = "idmers_landslide_environmental_human_lightgbm"
MODEL_VERSION = "2.0.0"
RANDOM_SEED = 42
CANDIDATE = "environmental_human_lightgbm"
FEATURES = CANDIDATES[CANDIDATE]["features"]
FEATURE_GROUPS = {
    "environmental.soil": SOIL_FEATURES,
    "environmental.terrain": TERRAIN_FEATURES,
    "environmental.rainfall": RAINFALL_FEATURES,
    "human_induced.road_proxies": HUMAN_FEATURES[:3],
    "human_induced.drainage_proxies": HUMAN_FEATURES[3:],
}


def parse_args() -> argparse.Namespace:
    root = Path(__file__).resolve().parents[1]
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--input",
        type=Path,
        default=root
        / "data"
        / "processed"
        / "dataset_temporal_power_terrain_human.csv",
    )
    parser.add_argument(
        "--nested-dir",
        type=Path,
        default=root / "artifacts" / "nested_human_factor_spatial_cv",
    )
    parser.add_argument(
        "--output-dir",
        type=Path,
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


def choose_final_parameters(tuning: pd.DataFrame) -> tuple[dict, pd.DataFrame]:
    candidate = tuning.loc[tuning["candidate"].eq(CANDIDATE)].copy()
    summary = (
        candidate.groupby("parameters", as_index=False)
        .agg(
            inner_pr_auc_mean=("inner_pr_auc_mean", "mean"),
            inner_roc_auc_mean=("inner_roc_auc_mean", "mean"),
            inner_brier_mean=("inner_brier_mean", "mean"),
        )
        .sort_values(
            ["inner_pr_auc_mean", "inner_roc_auc_mean", "inner_brier_mean"],
            ascending=[False, False, True],
        )
        .reset_index(drop=True)
    )
    if summary.empty:
        raise ValueError(f"No nested tuning rows found for {CANDIDATE}.")
    return json.loads(summary.loc[0, "parameters"]), summary


def feature_schema(data: pd.DataFrame) -> dict:
    group_by_feature = {
        feature: group for group, members in FEATURE_GROUPS.items() for feature in members
    }
    units = {
        "elevation_m": "m",
        "slope_deg": "degrees",
        "rain_1d_mm": "mm",
        "rain_3d_mm": "mm",
        "rain_7d_mm": "mm",
        "rain_14d_mm": "mm",
        "rain_30d_mm": "mm",
        "max_daily_rain_7d_mm": "mm",
        "road_nearest_m": "m",
        "drainage_nearest_m": "m",
        "road_density_250m_km_per_km2": "km/km2",
        "road_density_500m_km_per_km2": "km/km2",
        "drainage_density_250m_km_per_km2": "km/km2",
        "drainage_density_500m_km_per_km2": "km/km2",
    }
    return {
        "schema_version": "2.0",
        "strict_feature_order": FEATURES,
        "missing_values_allowed": False,
        "additional_features_allowed": False,
        "feature_groups": FEATURE_GROUPS,
        "features": [
            {
                "name": feature,
                "dtype": "float64",
                "required": True,
                "group": group_by_feature[feature],
                "unit": units.get(feature, "source-unit"),
                "training_min": float(data[feature].min()),
                "training_max": float(data[feature].max()),
            }
            for feature in FEATURES
        ],
    }


def model_card(validation: dict) -> str:
    return f"""# ID-MERS Expanded Landslide Model Card

## Model

- Name: `{MODEL_NAME}`
- Version: `{MODEL_VERSION}`
- Algorithm: LightGBM with Platt probability calibration
- Inputs: 22 environmental variables and 6 OSM road/drainage proxy variables
- Nested spatial OOF PR-AUC: `{validation['pr_auc']:.4f}`
- Nested spatial OOF ROC-AUC: `{validation['roc_auc']:.4f}`
- Nested spatial OOF calibrated Brier: `{validation['brier_calibrated']:.4f}`

## Intended use

Research decision support and individual model-attribution displays for the Nuwara
Eliya study area. This model must not autonomously trigger evacuation or public alerts.

## Explanation policy

TreeSHAP may summarize environmental and human-proxy contributions to a model output.
SHAP values are model attribution, not percentages of physical causation. OSM road and
drainage inputs do not prove road cutting, damaged roads, or blocked drains.

## Limitations

- No independent external test dataset is available.
- Human-proxy coverage differs between positive and negative samples and can encode
  sampling/location patterns despite nested spatial validation.
- Historical land-cover loss, verified road cuts, and drain-blockage inspections are
  not included.
- Calibration and the decision threshold require prospective monitoring.
"""


def main() -> None:
    args = parse_args()
    if not 0 < args.target_recall <= 1:
        raise ValueError("--target-recall must be in (0, 1].")
    data = pd.read_csv(args.input)
    required = set(FEATURES + ["sample_id", "label", "fold"])
    missing = required.difference(data.columns)
    if missing or data[list(required)].isna().any().any():
        raise ValueError(f"Missing columns or values in package input: {sorted(missing)}")

    tuning_path = args.nested_dir / "inner_tuning_results.csv"
    predictions_path = args.nested_dir / "nested_oof_predictions.csv"
    tuning = pd.read_csv(tuning_path)
    parameters, parameter_summary = choose_final_parameters(tuning)
    predictions = pd.read_csv(predictions_path)
    oof = predictions.loc[predictions["candidate"].eq(CANDIDATE)].copy()
    aligned = data[["sample_id", "label", "fold"]].merge(
        oof[["sample_id", "probability"]],
        on="sample_id",
        validate="one_to_one",
    )
    if len(aligned) != len(data):
        raise ValueError("Nested OOF predictions are incomplete.")
    labels = aligned["label"].to_numpy()
    oof_raw = aligned["probability"].to_numpy()
    calibrator = fit_calibrator(labels, oof_raw)
    oof_calibrated = calibrate(calibrator, oof_raw)
    threshold_selection = choose_threshold(labels, oof_calibrated, args.target_recall)
    threshold = threshold_selection["threshold"]
    policy = classification_metrics(labels, oof_calibrated, threshold)

    model = LGBMClassifier(
        **parameters,
        class_weight="balanced",
        verbosity=-1,
        n_jobs=-1,
        random_state=RANDOM_SEED,
    )
    model.fit(data[FEATURES], data["label"])
    bundle = {
        "model": model,
        "calibrator": calibrator,
        "features": FEATURES,
        "feature_groups": FEATURE_GROUPS,
        "threshold": threshold,
        "model_name": MODEL_NAME,
        "model_version": MODEL_VERSION,
        "explanation_method": "TreeSHAP",
    }

    args.output_dir.mkdir(parents=True, exist_ok=True)
    bundle_path = args.output_dir / "model_bundle.joblib"
    joblib.dump(bundle, bundle_path)
    validation = {
        "evaluation": "nested five-fold spatial out-of-fold development evaluation",
        "rows": len(data),
        "positives": int(labels.sum()),
        "pr_auc": float(average_precision_score(labels, oof_raw)),
        "roc_auc": float(roc_auc_score(labels, oof_raw)),
        "brier_raw": float(brier_score_loss(labels, oof_raw)),
        "brier_calibrated": float(brier_score_loss(labels, oof_calibrated)),
        **policy,
    }
    metadata = {
        "created_at_utc": datetime.now(timezone.utc).isoformat(),
        "model_name": MODEL_NAME,
        "model_version": MODEL_VERSION,
        "algorithm": "LightGBM",
        "features": FEATURES,
        "feature_groups": FEATURE_GROUPS,
        "parameters": parameters,
        "parameter_selection": "mean inner-fold PR-AUC across outer runs",
        "target_recall": args.target_recall,
        "development_threshold": threshold,
        "training_data_sha256": sha256(args.input),
        "nested_predictions_sha256": sha256(predictions_path),
        "dependencies": {
            "lightgbm": lightgbm.__version__,
            "scikit_learn": sklearn.__version__,
            "pandas": pd.__version__,
            "numpy": np.__version__,
            "joblib": joblib.__version__,
        },
    }
    schema = feature_schema(data)
    example = data.iloc[0][FEATURES].astype(float).to_dict()
    reloaded = joblib.load(bundle_path)
    example_frame = pd.DataFrame([example], columns=FEATURES)
    raw_example = float(reloaded["model"].predict_proba(example_frame)[0, 1])
    if not np.isfinite(raw_example):
        raise RuntimeError("Reloaded model verification returned a non-finite value.")

    parameter_summary.to_csv(args.output_dir / "final_parameter_selection.csv", index=False)
    pd.DataFrame(
        {
            "sample_id": aligned["sample_id"],
            "label": labels,
            "fold": aligned["fold"],
            "raw_probability": oof_raw,
            "calibrated_probability": oof_calibrated,
            "predicted_label": (oof_calibrated >= threshold).astype(int),
        }
    ).to_csv(args.output_dir / "final_nested_oof_predictions.csv", index=False)
    files = {
        "feature_schema.json": schema,
        "model_metadata.json": metadata,
        "validation_metrics.json": validation,
        "verification.json": {
            "bundle_reload_passed": True,
            "feature_count": len(FEATURES),
            "example_raw_probability": raw_example,
        },
        "example_request.json": {"features": example},
    }
    for name, content in files.items():
        (args.output_dir / name).write_text(json.dumps(content, indent=2), encoding="utf-8")
    (args.output_dir / "MODEL_CARD.md").write_text(
        model_card(validation), encoding="utf-8"
    )
    artifact_files = [
        path
        for path in args.output_dir.iterdir()
        if path.is_file() and path.name != "manifest.json"
    ]
    manifest = {
        "model_name": MODEL_NAME,
        "model_version": MODEL_VERSION,
        "files": {path.name: sha256(path) for path in sorted(artifact_files)},
    }
    (args.output_dir / "manifest.json").write_text(
        json.dumps(manifest, indent=2), encoding="utf-8"
    )
    print(
        json.dumps(
            {
                "model": f"{MODEL_NAME}:{MODEL_VERSION}",
                "parameters": parameters,
                "threshold": threshold,
                "validation": validation,
                "output": str(args.output_dir),
            },
            indent=2,
        )
    )


if __name__ == "__main__":
    main()
