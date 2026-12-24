"""Paired spatial-block bootstrap for the selected human-factor extension."""

from __future__ import annotations

import argparse
import json
from datetime import datetime, timezone
from pathlib import Path

import numpy as np
import pandas as pd
from sklearn.metrics import average_precision_score, brier_score_loss, roc_auc_score


METRICS = {
    "pr_auc": (average_precision_score, "higher"),
    "roc_auc": (roc_auc_score, "higher"),
    "brier": (brier_score_loss, "lower"),
}


def parse_args() -> argparse.Namespace:
    root = Path(__file__).resolve().parents[1]
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--data",
        type=Path,
        default=root
        / "data"
        / "processed"
        / "dataset_temporal_power_terrain_human.csv",
    )
    parser.add_argument(
        "--predictions",
        type=Path,
        default=root
        / "artifacts"
        / "human_factor_model_comparison"
        / "oof_predictions.csv",
    )
    parser.add_argument(
        "--output-dir",
        type=Path,
        default=root / "artifacts" / "human_factor_improvement_bootstrap",
    )
    parser.add_argument("--reference", default="environmental_baseline")
    parser.add_argument("--challenger", default="environmental_plus_human")
    parser.add_argument("--model", default="lightgbm")
    parser.add_argument("--resamples", type=int, default=2_000)
    parser.add_argument("--seed", type=int, default=42)
    return parser.parse_args()


def metric_values(labels: np.ndarray, probability: np.ndarray) -> dict[str, float]:
    return {
        name: float(function(labels, probability))
        for name, (function, _) in METRICS.items()
    }


def main() -> None:
    args = parse_args()
    if args.resamples < 100:
        raise ValueError("Use at least 100 bootstrap resamples.")
    data = pd.read_csv(args.data, usecols=["sample_id", "label", "block_id"])
    predictions = pd.read_csv(args.predictions)
    if "candidate" in predictions.columns:
        group_column = "candidate"
        selected = predictions.loc[
            predictions[group_column].isin([args.reference, args.challenger])
        ].copy()
    else:
        group_column = "feature_set"
        selected = predictions.loc[
            predictions["model"].eq(args.model)
            & predictions[group_column].isin([args.reference, args.challenger])
        ].copy()
    if selected.duplicated(["sample_id", group_column]).any():
        raise ValueError("Duplicate sample/feature-set predictions found.")
    wide = selected.pivot(
        index="sample_id", columns=group_column, values="probability"
    ).reset_index()
    required = {args.reference, args.challenger}
    if not required.issubset(wide.columns):
        raise ValueError(f"Predictions do not contain {sorted(required)} for {args.model}.")
    aligned = data.merge(wide, on="sample_id", how="inner", validate="one_to_one")
    if len(aligned) != len(data):
        raise ValueError("Not every sample has both paired predictions.")

    block_rows = {
        block: indices.to_numpy()
        for block, indices in aligned.groupby("block_id", sort=True).groups.items()
    }
    blocks = np.asarray(list(block_rows), dtype=object)
    rng = np.random.default_rng(args.seed)
    rows = []
    attempts = 0
    while len(rows) < args.resamples:
        attempts += 1
        chosen = rng.choice(blocks, size=len(blocks), replace=True)
        indices = np.concatenate([block_rows[block] for block in chosen])
        sample = aligned.loc[indices]
        if sample["label"].nunique() != 2:
            continue
        labels = sample["label"].to_numpy()
        reference = metric_values(labels, sample[args.reference].to_numpy())
        challenger = metric_values(labels, sample[args.challenger].to_numpy())
        row: dict[str, float | int] = {"resample": len(rows)}
        for metric in METRICS:
            row[f"reference_{metric}"] = reference[metric]
            row[f"challenger_{metric}"] = challenger[metric]
            row[f"delta_{metric}"] = challenger[metric] - reference[metric]
        rows.append(row)

    bootstrap = pd.DataFrame(rows)
    labels = aligned["label"].to_numpy()
    point_reference = metric_values(labels, aligned[args.reference].to_numpy())
    point_challenger = metric_values(labels, aligned[args.challenger].to_numpy())
    summaries = []
    for metric, (_, direction) in METRICS.items():
        differences = bootstrap[f"delta_{metric}"]
        lower, upper = np.quantile(differences, [0.025, 0.975])
        better = differences.gt(0) if direction == "higher" else differences.lt(0)
        summaries.append(
            {
                "metric": metric,
                "better_direction": direction,
                "reference": point_reference[metric],
                "challenger": point_challenger[metric],
                "point_delta": point_challenger[metric] - point_reference[metric],
                "delta_ci_95_lower": float(lower),
                "delta_ci_95_upper": float(upper),
                "ci_excludes_zero": bool(lower > 0 or upper < 0),
                "probability_challenger_better": float(better.mean()),
            }
        )

    args.output_dir.mkdir(parents=True, exist_ok=True)
    summary = pd.DataFrame(summaries)
    summary.to_csv(args.output_dir / "paired_improvement_summary.csv", index=False)
    bootstrap.to_csv(args.output_dir / "bootstrap_samples.csv", index=False)
    metadata = {
        "created_at_utc": datetime.now(timezone.utc).isoformat(),
        "method": "paired non-parametric spatial-block bootstrap",
        "reference": args.reference,
        "challenger": args.challenger,
        "model": args.model,
        "prediction_group_column": group_column,
        "resamples": args.resamples,
        "attempts": attempts,
        "seed": args.seed,
        "spatial_blocks": len(blocks),
        "rows": len(aligned),
    }
    (args.output_dir / "bootstrap_metadata.json").write_text(
        json.dumps(metadata, indent=2), encoding="utf-8"
    )
    print(summary.round(4).to_string(index=False))
    print(f"Saved outputs to {args.output_dir}")


if __name__ == "__main__":
    main()
