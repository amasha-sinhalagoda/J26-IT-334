"""Nested spatial experiment for terrain-aware and failure-aware training.

Failure type is used only to weight known positive training incidents; it is
never an inference feature. Every outer fold remains untouched during model
tuning, Platt calibration, and selection of the 80%-recall decision threshold.
"""

from __future__ import annotations

import argparse
import hashlib
import json
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd
from lightgbm import LGBMClassifier
from sklearn.metrics import average_precision_score, brier_score_loss, roc_auc_score
from sklearn.model_selection import ParameterGrid

from calibrate_and_select_threshold import (
    calibrate,
    choose_threshold,
    classification_metrics,
    fit_calibrator,
)
from train_spatial_cv import SOIL_FEATURES, TERRAIN_FEATURES, validate_data


RANDOM_SEED = 42
BASE_GRID = {
    "n_estimators": [200, 400],
    "learning_rate": [0.03],
    "num_leaves": [15, 31],
    "min_child_samples": [20],
    "subsample": [0.8],
    "colsample_bytree": [0.8],
    "reg_lambda": [1.0],
}
VARIANTS = {
    "soil_baseline": {"features": SOIL_FEATURES, "cutting_weights": [1.0]},
    "soil_terrain": {"features": SOIL_FEATURES + TERRAIN_FEATURES, "cutting_weights": [1.0]},
    "soil_cutting_weighted": {"features": SOIL_FEATURES, "cutting_weights": [1.5, 2.0, 3.0]},
    "soil_terrain_cutting_weighted": {
        "features": SOIL_FEATURES + TERRAIN_FEATURES,
        "cutting_weights": [1.5, 2.0, 3.0],
    },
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
        default=root / "artifacts" / "failure_aware_experiment",
    )
    parser.add_argument("--target-recall", type=float, default=0.80)
    parser.add_argument("--quick", action="store_true")
    return parser.parse_args()


def sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def sample_weights(frame: pd.DataFrame, cutting_weight: float) -> np.ndarray:
    weights = np.ones(len(frame), dtype=float)
    cutting_positive = frame["label"].eq(1) & frame["failure_group"].eq("cutting")
    weights[cutting_positive.to_numpy()] = cutting_weight
    return weights


def build_model(parameters: dict[str, Any]) -> LGBMClassifier:
    return LGBMClassifier(
        **parameters,
        class_weight="balanced",
        verbosity=-1,
        n_jobs=-1,
        random_state=RANDOM_SEED,
    )


def inner_predictions(
    data: pd.DataFrame,
    outer_train: pd.DataFrame,
    features: list[str],
    parameters: dict[str, Any],
    cutting_weight: float,
) -> pd.DataFrame:
    parts = []
    for inner_fold in sorted(outer_train["fold"].unique()):
        inner_train = outer_train[outer_train["fold"].ne(inner_fold)]
        inner_validation = outer_train[outer_train["fold"].eq(inner_fold)]
        model = build_model(parameters)
        model.fit(
            inner_train[features], inner_train["label"],
            sample_weight=sample_weights(inner_train, cutting_weight),
        )
        part = inner_validation[["sample_id", "label", "fold", "failure_group"]].copy()
        part["probability"] = model.predict_proba(inner_validation[features])[:, 1]
        parts.append(part)
    return pd.concat(parts, ignore_index=True)


def score_inner(predictions: pd.DataFrame) -> tuple[float, float, float]:
    labels = predictions["label"].to_numpy()
    probability = predictions["probability"].to_numpy()
    return (
        average_precision_score(labels, probability),
        roc_auc_score(labels, probability),
        brier_score_loss(labels, probability),
    )


def recall_for_group(frame: pd.DataFrame, group: str) -> float:
    subset = frame[(frame["label"].eq(1)) & (frame["failure_group"].eq(group))]
    return float(subset["predicted_label"].mean()) if len(subset) else np.nan


def main() -> None:
    args = parse_args()
    if not 0 < args.target_recall <= 1:
        raise ValueError("--target-recall must be in (0, 1].")
    data = pd.read_csv(args.input)
    validate_data(data)
    if "failure_group" not in data:
        raise ValueError("failure_group is required for training-only weighting analysis.")

    tuning_rows = []
    selected_rows = []
    fold_rows = []
    prediction_parts = []

    for variant, specification in VARIANTS.items():
        features = specification["features"]
        cutting_weights = specification["cutting_weights"]
        parameter_grid = list(ParameterGrid(BASE_GRID))
        if args.quick:
            parameter_grid = parameter_grid[:1]
            cutting_weights = cutting_weights[:1]

        for outer_fold in sorted(data["fold"].unique()):
            outer_train = data[data["fold"].ne(outer_fold)].copy()
            outer_test = data[data["fold"].eq(outer_fold)].copy()
            candidates = []
            for cutting_weight in cutting_weights:
                for parameters in parameter_grid:
                    inner = inner_predictions(
                        data, outer_train, features, parameters, cutting_weight
                    )
                    pr_auc, roc_auc, brier = score_inner(inner)
                    row = {
                        "variant": variant, "outer_fold": int(outer_fold),
                        "cutting_weight": cutting_weight,
                        "parameters": json.dumps(parameters, sort_keys=True),
                        "inner_pr_auc": pr_auc, "inner_roc_auc": roc_auc,
                        "inner_brier": brier,
                    }
                    tuning_rows.append(row)
                    candidates.append((pr_auc, roc_auc, -brier, cutting_weight, parameters, inner))

            best = max(candidates, key=lambda item: item[:3])
            inner_pr, inner_roc, negative_inner_brier, cutting_weight, parameters, inner = best
            calibrator = fit_calibrator(inner["label"].to_numpy(), inner["probability"].to_numpy())
            calibrated_inner = calibrate(calibrator, inner["probability"].to_numpy())
            threshold_selection = choose_threshold(
                inner["label"].to_numpy(), calibrated_inner, args.target_recall
            )

            model = build_model(parameters)
            model.fit(
                outer_train[features], outer_train["label"],
                sample_weight=sample_weights(outer_train, cutting_weight),
            )
            raw_probability = model.predict_proba(outer_test[features])[:, 1]
            calibrated_probability = calibrate(calibrator, raw_probability)
            threshold = threshold_selection["threshold"]
            prediction = outer_test[
                ["sample_id", "label", "fold", "failure_group", "meta_lat", "meta_lon"]
            ].copy()
            prediction["variant"] = variant
            prediction["raw_probability"] = raw_probability
            prediction["calibrated_probability"] = calibrated_probability
            prediction["threshold"] = threshold
            prediction["predicted_label"] = (calibrated_probability >= threshold).astype(int)
            prediction_parts.append(prediction)

            policy = classification_metrics(
                prediction["label"].to_numpy(), calibrated_probability, threshold
            )
            fold_rows.append({
                "variant": variant, "outer_fold": int(outer_fold),
                "cutting_weight": cutting_weight, "threshold": threshold,
                "inner_pr_auc": inner_pr, "inner_roc_auc": inner_roc,
                "inner_brier": -negative_inner_brier,
                "cutting_recall": recall_for_group(prediction, "cutting"),
                "natural_recall": recall_for_group(prediction, "natural"),
                **policy,
            })
            selected_rows.append({
                "variant": variant, "outer_fold": int(outer_fold),
                "cutting_weight": cutting_weight,
                "parameters": json.dumps(parameters, sort_keys=True),
                "calibration_intercept": float(calibrator.intercept_[0]),
                "calibration_coefficient": float(calibrator.coef_[0, 0]),
                **threshold_selection,
            })

    predictions = pd.concat(prediction_parts, ignore_index=True)
    comparison_rows = []
    for variant, group in predictions.groupby("variant", sort=True):
        labels = group["label"].to_numpy()
        probability = group["raw_probability"].to_numpy()
        policy = classification_metrics(
            labels, group["calibrated_probability"].to_numpy(), group["threshold"].to_numpy()
        )
        comparison_rows.append({
            "variant": variant,
            "pr_auc": average_precision_score(labels, probability),
            "roc_auc": roc_auc_score(labels, probability),
            "brier_raw": brier_score_loss(labels, probability),
            "cutting_recall": recall_for_group(group, "cutting"),
            "natural_recall": recall_for_group(group, "natural"),
            "fold0_recall": float(group.loc[group["fold"].eq(0), "predicted_label"].loc[
                group.loc[group["fold"].eq(0), "label"].eq(1)
            ].mean()),
            **policy,
        })

    args.output_dir.mkdir(parents=True, exist_ok=True)
    pd.DataFrame(comparison_rows).to_csv(args.output_dir / "variant_comparison.csv", index=False)
    pd.DataFrame(fold_rows).to_csv(args.output_dir / "outer_fold_metrics.csv", index=False)
    pd.DataFrame(selected_rows).to_csv(args.output_dir / "selected_configurations.csv", index=False)
    pd.DataFrame(tuning_rows).to_csv(args.output_dir / "inner_tuning_results.csv", index=False)
    predictions.to_csv(args.output_dir / "nested_oof_predictions.csv", index=False)
    metadata = {
        "created_at_utc": datetime.now(timezone.utc).isoformat(),
        "input_sha256": sha256(args.input), "target_recall": args.target_recall,
        "quick": args.quick, "random_seed": RANDOM_SEED,
        "leakage_control": "failure_group only creates training sample weights; it is not an input feature",
        "selection": "inner PR-AUC, then ROC-AUC, then Brier score",
    }
    (args.output_dir / "experiment_metadata.json").write_text(
        json.dumps(metadata, indent=2), encoding="utf-8"
    )
    print(pd.DataFrame(comparison_rows).sort_values("pr_auc", ascending=False).to_string(index=False))


if __name__ == "__main__":
    main()
