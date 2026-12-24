"""Nested spatial validation of environmental and human-factor LightGBM models."""

from __future__ import annotations

import argparse
import json
from datetime import datetime, timezone
from pathlib import Path

import pandas as pd

import train_spatial_cv as features
import tune_nested_spatial_cv as nested


HUMAN_FEATURES = [
    "road_nearest_m",
    "road_density_250m_km_per_km2",
    "road_density_500m_km_per_km2",
    "drainage_nearest_m",
    "drainage_density_250m_km_per_km2",
    "drainage_density_500m_km_per_km2",
]
ENVIRONMENTAL_FEATURES = (
    features.SOIL_FEATURES + features.TERRAIN_FEATURES + features.RAINFALL_FEATURES
)
GRID = {
    "n_estimators": [200, 400],
    "learning_rate": [0.03, 0.07],
    "num_leaves": [15, 31],
    "min_child_samples": [20],
    "subsample": [0.8],
    "colsample_bytree": [0.8],
    "reg_lambda": [1.0],
}
CANDIDATES = {
    "environmental_lightgbm": {
        "algorithm": "lightgbm",
        "features": ENVIRONMENTAL_FEATURES,
        "grid": GRID,
    },
    "environmental_human_lightgbm": {
        "algorithm": "lightgbm",
        "features": ENVIRONMENTAL_FEATURES + HUMAN_FEATURES,
        "grid": GRID,
    },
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
        "--output-dir",
        type=Path,
        default=root / "artifacts" / "nested_human_factor_spatial_cv",
    )
    parser.add_argument("--quick", action="store_true")
    return parser.parse_args()


def validate(data: pd.DataFrame) -> None:
    required = {"sample_id", "label", "fold", "block_id", "ref_date"}
    for specification in CANDIDATES.values():
        required.update(specification["features"])
    missing = required.difference(data.columns)
    if missing:
        raise ValueError(f"Training data is missing columns: {sorted(missing)}")
    if data[list(required)].isna().any().any():
        raise ValueError("Nested-CV inputs contain missing values.")
    if data["fold"].nunique() < 3:
        raise ValueError("At least three spatial folds are required.")
    if (data.groupby("block_id")["fold"].nunique() > 1).any():
        raise ValueError("Spatial leakage: a block occurs in multiple outer folds.")
    for fold, subset in data.groupby("fold"):
        if subset["label"].nunique() != 2:
            raise ValueError(f"Fold {fold} does not contain both classes.")


def main() -> None:
    args = parse_args()
    data = pd.read_csv(args.input)
    validate(data)
    nested.CANDIDATES = CANDIDATES
    print(
        f"Rows: {len(data)} | positives: {int(data.label.sum())} | "
        f"outer folds: {data.fold.nunique()}"
    )
    comparison, outer_metrics, predictions, tuning, selected = nested.nested_compare(
        data, args.quick
    )
    args.output_dir.mkdir(parents=True, exist_ok=True)
    comparison.to_csv(args.output_dir / "nested_model_comparison.csv", index=False)
    outer_metrics.to_csv(args.output_dir / "outer_fold_metrics.csv", index=False)
    predictions.to_csv(args.output_dir / "nested_oof_predictions.csv", index=False)
    tuning.to_csv(args.output_dir / "inner_tuning_results.csv", index=False)
    selected.to_csv(args.output_dir / "selected_parameters.csv", index=False)
    metadata = {
        "created_at_utc": datetime.now(timezone.utc).isoformat(),
        "input": str(args.input.resolve()),
        "input_sha256": nested.sha256(args.input),
        "random_seed": nested.RANDOM_SEED,
        "quick": args.quick,
        "candidates": CANDIDATES,
        "selection_order": [
            "highest mean inner PR-AUC",
            "highest mean inner ROC-AUC",
            "lowest mean inner Brier",
        ],
        "outer_test_policy": "Outer fold is never used for tuning or selection.",
        "interpretation_warning": (
            "Human variables are road/drainage exposure proxies and SHAP values from "
            "a selected model will be attribution, not physical causality."
        ),
    }
    (args.output_dir / "nested_run_metadata.json").write_text(
        json.dumps(metadata, indent=2), encoding="utf-8"
    )
    print("\nNested human-factor spatial-CV comparison:")
    print(comparison.round(4).to_string(index=False))
    print(f"\nSaved outputs to {args.output_dir}")


if __name__ == "__main__":
    main()
