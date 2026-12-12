"""Compare landslide models and feature groups using fixed spatial folds.

This script produces out-of-fold predictions and threshold-independent model
comparison metrics. It does not select or save a final production model; model
selection happens only after the comparison results have been reviewed.
"""

from __future__ import annotations

import argparse
import hashlib
import json
from datetime import datetime, timezone
from pathlib import Path
from typing import Callable

import numpy as np
import pandas as pd
import sklearn
from lightgbm import LGBMClassifier
from sklearn.base import BaseEstimator
from sklearn.impute import SimpleImputer
from sklearn.linear_model import LogisticRegression
from sklearn.metrics import (
    average_precision_score,
    brier_score_loss,
    f1_score,
    precision_score,
    recall_score,
    roc_auc_score,
)
from sklearn.pipeline import make_pipeline
from sklearn.preprocessing import StandardScaler
from xgboost import XGBClassifier


SOIL_FEATURES = [
    "soil_clay_0_30",
    "soil_sand_0_30",
    "soil_silt_0_30",
    "soil_oc_0_30",
    "soil_ph_0_30",
    "soil_bd_0_30",
    "soil_awc_0_30",
    "soil_clay_gradient",
    "soil_cec_0_30",
    "soil_clay_60_100",
]
RAINFALL_FEATURES = [
    "rain_1d_mm",
    "rain_3d_mm",
    "rain_7d_mm",
    "rain_14d_mm",
    "rain_30d_mm",
    "max_daily_rain_7d_mm",
    "rainfall_days_7d",
]
TERRAIN_FEATURES = [
    "elevation_m",
    "slope_deg",
    "terrain_flat",
    "aspect_sin",
    "aspect_cos",
]
FEATURE_SETS = {
    "soil": SOIL_FEATURES,
    "rainfall": RAINFALL_FEATURES,
    "soil_terrain": SOIL_FEATURES + TERRAIN_FEATURES,
    "soil_terrain_rainfall": SOIL_FEATURES + TERRAIN_FEATURES + RAINFALL_FEATURES,
}
REQUIRED_METADATA = ["sample_id", "label", "fold", "block_id", "ref_date"]
RANDOM_SEED = 42


def parse_args() -> argparse.Namespace:
    root = Path(__file__).resolve().parents[1]
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--input",
        type=Path,
        default=root / "data" / "processed" / "dataset_temporal_power_terrain.csv",
    )
    parser.add_argument(
        "--output-dir",
        type=Path,
        default=root / "artifacts" / "spatial_cv",
    )
    parser.add_argument(
        "--quick",
        action="store_true",
        help="Use fewer boosting rounds for a fast pipeline verification run.",
    )
    return parser.parse_args()


def validate_data(data: pd.DataFrame) -> None:
    required = set(REQUIRED_METADATA)
    for features in FEATURE_SETS.values():
        required.update(features)
    missing = required.difference(data.columns)
    if missing:
        raise ValueError(f"Training data is missing columns: {sorted(missing)}")
    if data[list(required)].isna().any().any():
        raise ValueError("Training inputs, labels, or fold metadata contain missing values.")
    if set(data["label"].unique()) != {0, 1}:
        raise ValueError("label must contain exactly the binary values 0 and 1.")
    if data["fold"].nunique() < 3:
        raise ValueError("At least three spatial folds are required.")
    shared_blocks = int((data.groupby("block_id")["fold"].nunique() > 1).sum())
    if shared_blocks:
        raise ValueError(f"Spatial leakage: {shared_blocks} blocks occur in multiple folds.")
    for fold, subset in data.groupby("fold"):
        if subset["label"].nunique() != 2:
            raise ValueError(f"Fold {fold} does not contain both classes.")


def model_factories(boosting_rounds: int, positive_weight: float) -> dict[str, Callable[[], BaseEstimator]]:
    return {
        "logistic_regression": lambda: make_pipeline(
            SimpleImputer(strategy="median"),
            StandardScaler(),
            LogisticRegression(
                C=0.5,
                class_weight="balanced",
                max_iter=5_000,
                random_state=RANDOM_SEED,
            ),
        ),
        "xgboost": lambda: XGBClassifier(
            n_estimators=boosting_rounds,
            learning_rate=0.05,
            max_depth=4,
            min_child_weight=3,
            subsample=0.8,
            colsample_bytree=0.8,
            reg_lambda=1.0,
            scale_pos_weight=positive_weight,
            eval_metric="logloss",
            n_jobs=-1,
            random_state=RANDOM_SEED,
        ),
        "lightgbm": lambda: LGBMClassifier(
            n_estimators=boosting_rounds,
            learning_rate=0.05,
            num_leaves=31,
            min_child_samples=20,
            subsample=0.8,
            colsample_bytree=0.8,
            class_weight="balanced",
            verbosity=-1,
            n_jobs=-1,
            random_state=RANDOM_SEED,
        ),
    }


def metric_row(y_true: np.ndarray, probability: np.ndarray, threshold: float = 0.5) -> dict[str, float]:
    predicted = (probability >= threshold).astype("int8")
    return {
        "roc_auc": float(roc_auc_score(y_true, probability)),
        "pr_auc": float(average_precision_score(y_true, probability)),
        "brier": float(brier_score_loss(y_true, probability)),
        "precision_at_0_5": float(precision_score(y_true, predicted, zero_division=0)),
        "recall_at_0_5": float(recall_score(y_true, predicted, zero_division=0)),
        "f1_at_0_5": float(f1_score(y_true, predicted, zero_division=0)),
    }


def threshold_for_recall(y_true: np.ndarray, probability: np.ndarray, target_recall: float = 0.8) -> float:
    candidates = np.unique(probability)
    valid = [
        threshold
        for threshold in candidates
        if recall_score(y_true, probability >= threshold, zero_division=0) >= target_recall
    ]
    return float(max(valid)) if valid else 0.0


def compare(data: pd.DataFrame, boosting_rounds: int) -> tuple[pd.DataFrame, pd.DataFrame, pd.DataFrame]:
    folds = sorted(data["fold"].unique())
    positive_weight = float((data["label"] == 0).sum() / (data["label"] == 1).sum())
    factories = model_factories(boosting_rounds, positive_weight)
    fold_rows: list[dict[str, object]] = []
    prediction_rows: list[pd.DataFrame] = []

    total = len(FEATURE_SETS) * len(factories) * len(folds)
    completed = 0
    for feature_set, features in FEATURE_SETS.items():
        for model_name, factory in factories.items():
            combination_predictions = np.full(len(data), np.nan, dtype="float64")
            for fold in folds:
                train_mask = data["fold"].ne(fold).to_numpy()
                test_mask = ~train_mask
                model = factory()
                model.fit(data.loc[train_mask, features], data.loc[train_mask, "label"])
                probability = model.predict_proba(data.loc[test_mask, features])[:, 1]
                combination_predictions[test_mask] = probability

                metrics = metric_row(data.loc[test_mask, "label"].to_numpy(), probability)
                fold_rows.append(
                    {
                        "feature_set": feature_set,
                        "model": model_name,
                        "fold": int(fold),
                        "train_rows": int(train_mask.sum()),
                        "test_rows": int(test_mask.sum()),
                        "test_positives": int(data.loc[test_mask, "label"].sum()),
                        **metrics,
                    }
                )
                completed += 1
                print(f"[{completed}/{total}] {feature_set} | {model_name} | fold {fold}")

            if np.isnan(combination_predictions).any():
                raise RuntimeError(f"OOF predictions are incomplete for {feature_set}/{model_name}.")
            prediction_rows.append(
                pd.DataFrame(
                    {
                        "sample_id": data["sample_id"],
                        "label": data["label"],
                        "fold": data["fold"],
                        "feature_set": feature_set,
                        "model": model_name,
                        "probability": combination_predictions,
                    }
                )
            )

    fold_metrics = pd.DataFrame(fold_rows)
    predictions = pd.concat(prediction_rows, ignore_index=True)
    comparison_rows = []
    for (feature_set, model_name), subset in predictions.groupby(["feature_set", "model"]):
        metrics = metric_row(subset["label"].to_numpy(), subset["probability"].to_numpy())
        target_threshold = threshold_for_recall(
            subset["label"].to_numpy(), subset["probability"].to_numpy(), target_recall=0.8
        )
        target_prediction = subset["probability"].ge(target_threshold)
        comparison_rows.append(
            {
                "feature_set": feature_set,
                "model": model_name,
                "feature_count": len(FEATURE_SETS[feature_set]),
                **metrics,
                "fold_roc_auc_std": float(
                    fold_metrics.loc[
                        fold_metrics["feature_set"].eq(feature_set)
                        & fold_metrics["model"].eq(model_name),
                        "roc_auc",
                    ].std(ddof=1)
                ),
                "threshold_for_recall_0_8": target_threshold,
                "precision_at_recall_0_8": float(
                    precision_score(subset["label"], target_prediction, zero_division=0)
                ),
                "actual_recall_at_target": float(
                    recall_score(subset["label"], target_prediction, zero_division=0)
                ),
            }
        )

    comparison = pd.DataFrame(comparison_rows).sort_values(
        ["pr_auc", "roc_auc"], ascending=False
    )
    return comparison, fold_metrics, predictions


def file_sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as source:
        for chunk in iter(lambda: source.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def main() -> None:
    args = parse_args()
    data = pd.read_csv(args.input)
    validate_data(data)
    rounds = 80 if args.quick else 350
    print(
        f"Rows: {len(data)} | positives: {int(data.label.sum())} | "
        f"folds: {data.fold.nunique()} | boosting rounds: {rounds}"
    )
    comparison, fold_metrics, predictions = compare(data, rounds)

    args.output_dir.mkdir(parents=True, exist_ok=True)
    comparison.to_csv(args.output_dir / "model_comparison.csv", index=False)
    fold_metrics.to_csv(args.output_dir / "fold_metrics.csv", index=False)
    predictions.to_csv(args.output_dir / "oof_predictions.csv", index=False)
    metadata = {
        "created_at_utc": datetime.now(timezone.utc).isoformat(),
        "input_file": str(args.input.resolve()),
        "input_sha256": file_sha256(args.input),
        "rows": len(data),
        "positives": int(data["label"].sum()),
        "folds": sorted(int(value) for value in data["fold"].unique()),
        "random_seed": RANDOM_SEED,
        "boosting_rounds": rounds,
        "feature_sets": FEATURE_SETS,
        "excluded_from_features": [
            column
            for column in data.columns
            if column not in {feature for features in FEATURE_SETS.values() for feature in features}
        ],
        "versions": {
            "pandas": pd.__version__,
            "numpy": np.__version__,
            "scikit_learn": sklearn.__version__,
        },
        "warning": (
            "The threshold_for_recall_0_8 is derived from the same OOF predictions and is a "
            "deployment candidate, not an independent estimate of threshold performance."
        ),
    }
    (args.output_dir / "run_metadata.json").write_text(
        json.dumps(metadata, indent=2), encoding="utf-8"
    )
    print("\nModel comparison (ranked by PR-AUC, then ROC-AUC):")
    print(comparison.to_string(index=False))
    print(f"\nWrote comparison artifacts to {args.output_dir}")


if __name__ == "__main__":
    main()
