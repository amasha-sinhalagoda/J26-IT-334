"""Compare environmental baselines with OSM human-factor proxy extensions.

This is a fixed spatial-fold screening experiment. It includes a human-only
diagnostic to expose sample-selection or mapping signals and does not package a
production model.
"""

from __future__ import annotations

import argparse
import json
from datetime import datetime, timezone
from pathlib import Path

import pandas as pd

import train_spatial_cv as base


HUMAN_FEATURES = [
    "road_nearest_m",
    "road_density_250m_km_per_km2",
    "road_density_500m_km_per_km2",
    "drainage_nearest_m",
    "drainage_density_250m_km_per_km2",
    "drainage_density_500m_km_per_km2",
]
FEATURE_SETS = {
    "soil_baseline": base.SOIL_FEATURES,
    "environmental_baseline": (
        base.SOIL_FEATURES + base.TERRAIN_FEATURES + base.RAINFALL_FEATURES
    ),
    "human_only_diagnostic": HUMAN_FEATURES,
    "soil_plus_human": base.SOIL_FEATURES + HUMAN_FEATURES,
    "environmental_plus_human": (
        base.SOIL_FEATURES
        + base.TERRAIN_FEATURES
        + base.RAINFALL_FEATURES
        + HUMAN_FEATURES
    ),
}
BASELINE_PAIRS = {
    "soil_plus_human": "soil_baseline",
    "environmental_plus_human": "environmental_baseline",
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
        default=root / "artifacts" / "human_factor_model_comparison",
    )
    parser.add_argument("--quick", action="store_true")
    return parser.parse_args()


def paired_deltas(
    comparison: pd.DataFrame, fold_metrics: pd.DataFrame
) -> tuple[pd.DataFrame, pd.DataFrame]:
    overall_rows = []
    fold_rows = []
    metrics = ("pr_auc", "roc_auc", "brier")
    indexed = comparison.set_index(["feature_set", "model"])
    fold_indexed = fold_metrics.set_index(["feature_set", "model", "fold"])
    for challenger, reference in BASELINE_PAIRS.items():
        for model in sorted(comparison["model"].unique()):
            row = {
                "reference": reference,
                "challenger": challenger,
                "model": model,
            }
            for metric in metrics:
                row[f"delta_{metric}"] = float(
                    indexed.loc[(challenger, model), metric]
                    - indexed.loc[(reference, model), metric]
                )
            overall_rows.append(row)
            for fold in sorted(fold_metrics["fold"].unique()):
                fold_row = {**row, "fold": int(fold)}
                for metric in metrics:
                    fold_row[f"delta_{metric}"] = float(
                        fold_indexed.loc[(challenger, model, fold), metric]
                        - fold_indexed.loc[(reference, model, fold), metric]
                    )
                fold_rows.append(fold_row)
    return pd.DataFrame(overall_rows), pd.DataFrame(fold_rows)


def main() -> None:
    args = parse_args()
    data = pd.read_csv(args.input)
    base.FEATURE_SETS = FEATURE_SETS
    base.validate_data(data)
    rounds = 80 if args.quick else 350
    print(
        f"Rows: {len(data)} | positives: {int(data.label.sum())} | "
        f"folds: {data.fold.nunique()} | boosting rounds: {rounds}"
    )
    comparison, fold_metrics, predictions = base.compare(data, rounds)
    deltas, fold_deltas = paired_deltas(comparison, fold_metrics)

    args.output_dir.mkdir(parents=True, exist_ok=True)
    comparison.to_csv(args.output_dir / "model_comparison.csv", index=False)
    fold_metrics.to_csv(args.output_dir / "fold_metrics.csv", index=False)
    predictions.to_csv(args.output_dir / "oof_predictions.csv", index=False)
    deltas.to_csv(args.output_dir / "paired_overall_deltas.csv", index=False)
    fold_deltas.to_csv(args.output_dir / "paired_fold_deltas.csv", index=False)
    metadata = {
        "created_at_utc": datetime.now(timezone.utc).isoformat(),
        "purpose": "screening only; no production model selection",
        "input": str(args.input.resolve()),
        "input_sha256": base.file_sha256(args.input),
        "rows": len(data),
        "positives": int(data.label.sum()),
        "boosting_rounds": rounds,
        "feature_sets": FEATURE_SETS,
        "human_feature_policy": (
            "Observable proximity/density proxies only; engineered blockage and "
            "road-cut proxy columns excluded from this initial comparison."
        ),
        "known_bias_warning": (
            "Road and drainage coverage differs by outcome label. Human-only "
            "performance and spatial-fold stability must be treated as bias diagnostics."
        ),
    }
    (args.output_dir / "run_metadata.json").write_text(
        json.dumps(metadata, indent=2), encoding="utf-8"
    )
    print("\nRanked model comparison:")
    print(
        comparison[
            [
                "feature_set",
                "model",
                "feature_count",
                "pr_auc",
                "roc_auc",
                "brier",
                "fold_roc_auc_std",
            ]
        ].round(4).to_string(index=False)
    )
    print("\nPaired overall deltas (challenger minus reference):")
    print(deltas.round(4).to_string(index=False))
    print(f"\nSaved outputs to {args.output_dir}")


if __name__ == "__main__":
    main()
