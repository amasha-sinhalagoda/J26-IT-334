"""Paired spatial-block uncertainty test for two operational model variants."""

from __future__ import annotations

import argparse
import hashlib
import json
from datetime import datetime, timezone
from pathlib import Path

import numpy as np
import pandas as pd
from sklearn.metrics import average_precision_score, brier_score_loss, roc_auc_score


REFERENCE = "soil_baseline"
CHALLENGER = "soil_cutting_weighted"
METRIC_DIRECTIONS = {
    "pr_auc": "higher",
    "roc_auc": "higher",
    "brier_raw": "lower",
    "recall": "higher",
    "precision": "higher",
    "specificity": "higher",
    "f1": "higher",
    "false_alert_rate": "lower",
    "miss_rate": "lower",
}


def parse_args() -> argparse.Namespace:
    root = Path(__file__).resolve().parents[1]
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--data", type=Path,
        default=root / "data" / "processed" / "dataset_temporal_power_terrain.csv",
    )
    parser.add_argument(
        "--predictions", type=Path,
        default=root / "artifacts" / "failure_aware_experiment" / "nested_oof_predictions.csv",
    )
    parser.add_argument(
        "--output-dir", type=Path,
        default=root / "artifacts" / "variant_tradeoff_bootstrap",
    )
    parser.add_argument("--resamples", type=int, default=2_000)
    parser.add_argument("--seed", type=int, default=42)
    return parser.parse_args()


def sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def metric_values(frame: pd.DataFrame, prefix: str) -> dict[str, float]:
    labels = frame["label"].to_numpy()
    raw = frame[f"{prefix}_raw_probability"].to_numpy()
    predicted = frame[f"{prefix}_predicted_label"].to_numpy().astype(bool)
    positive = labels == 1
    negative = ~positive
    tp = int((predicted & positive).sum())
    fn = int((~predicted & positive).sum())
    fp = int((predicted & negative).sum())
    tn = int((~predicted & negative).sum())
    recall = tp / (tp + fn) if tp + fn else np.nan
    precision = tp / (tp + fp) if tp + fp else np.nan
    specificity = tn / (tn + fp) if tn + fp else np.nan
    return {
        "pr_auc": average_precision_score(labels, raw),
        "roc_auc": roc_auc_score(labels, raw),
        "brier_raw": brier_score_loss(labels, raw),
        "recall": recall,
        "precision": precision,
        "specificity": specificity,
        "f1": 2 * precision * recall / (precision + recall) if precision + recall else 0.0,
        "false_alert_rate": fp / (fp + tn) if fp + tn else np.nan,
        "miss_rate": fn / (tp + fn) if tp + fn else np.nan,
    }


def load_aligned(data_path: Path, prediction_path: Path) -> pd.DataFrame:
    data = pd.read_csv(data_path, usecols=["sample_id", "label", "block_id"])
    predictions = pd.read_csv(prediction_path)
    predictions = predictions[predictions["variant"].isin([REFERENCE, CHALLENGER])].copy()
    if predictions.duplicated(["sample_id", "variant"]).any():
        raise ValueError("Duplicate sample/variant predictions found.")
    required_variants = {REFERENCE, CHALLENGER}
    if set(predictions["variant"].unique()) != required_variants:
        raise ValueError(f"Predictions must contain exactly {sorted(required_variants)}")

    value_columns = ["raw_probability", "calibrated_probability", "threshold", "predicted_label"]
    wide_parts = []
    for variant in (REFERENCE, CHALLENGER):
        part = predictions[predictions["variant"].eq(variant)][["sample_id"] + value_columns].copy()
        part = part.rename(columns={column: f"{variant}_{column}" for column in value_columns})
        wide_parts.append(part)
    aligned = data.merge(wide_parts[0], on="sample_id", validate="one_to_one")
    aligned = aligned.merge(wide_parts[1], on="sample_id", validate="one_to_one")
    if len(aligned) != len(data):
        raise ValueError("Not every dataset row has predictions from both variants.")
    return aligned


def interval(values: pd.Series) -> tuple[float, float]:
    lower, upper = np.quantile(values, [0.025, 0.975])
    return float(lower), float(upper)


def main() -> None:
    args = parse_args()
    if args.resamples < 100:
        raise ValueError("Use at least 100 bootstrap resamples.")
    aligned = load_aligned(args.data, args.predictions)
    block_indices = {
        block: indices.to_numpy()
        for block, indices in aligned.groupby("block_id", sort=True).groups.items()
    }
    blocks = np.asarray(list(block_indices))
    rng = np.random.default_rng(args.seed)
    samples = []
    attempts = 0
    while len(samples) < args.resamples:
        attempts += 1
        selected_blocks = rng.choice(blocks, size=len(blocks), replace=True)
        selected_rows = np.concatenate([block_indices[block] for block in selected_blocks])
        sample = aligned.loc[selected_rows]
        if sample["label"].nunique() != 2:
            continue
        reference_metrics = metric_values(sample, REFERENCE)
        challenger_metrics = metric_values(sample, CHALLENGER)
        row: dict[str, float | int] = {"resample": len(samples)}
        for metric in METRIC_DIRECTIONS:
            row[f"{REFERENCE}_{metric}"] = reference_metrics[metric]
            row[f"{CHALLENGER}_{metric}"] = challenger_metrics[metric]
            row[f"difference_{metric}"] = challenger_metrics[metric] - reference_metrics[metric]
        samples.append(row)

    bootstrap = pd.DataFrame(samples)
    point = {
        REFERENCE: metric_values(aligned, REFERENCE),
        CHALLENGER: metric_values(aligned, CHALLENGER),
    }
    candidate_rows = []
    difference_rows = []
    for metric, direction in METRIC_DIRECTIONS.items():
        for candidate in (REFERENCE, CHALLENGER):
            lower, upper = interval(bootstrap[f"{candidate}_{metric}"])
            candidate_rows.append({
                "variant": candidate, "metric": metric,
                "point_estimate": point[candidate][metric],
                "ci_95_lower": lower, "ci_95_upper": upper,
            })
        difference = bootstrap[f"difference_{metric}"]
        lower, upper = interval(difference)
        challenger_better = difference < 0 if direction == "lower" else difference > 0
        difference_rows.append({
            "comparison": f"{CHALLENGER} minus {REFERENCE}",
            "metric": metric, "better_direction": direction,
            "point_difference": point[CHALLENGER][metric] - point[REFERENCE][metric],
            "ci_95_lower": lower, "ci_95_upper": upper,
            "ci_excludes_zero": bool(lower > 0 or upper < 0),
            "probability_challenger_better": float(challenger_better.mean()),
        })

    args.output_dir.mkdir(parents=True, exist_ok=True)
    pd.DataFrame(candidate_rows).to_csv(args.output_dir / "variant_intervals.csv", index=False)
    differences = pd.DataFrame(difference_rows)
    differences.to_csv(args.output_dir / "paired_tradeoff_differences.csv", index=False)
    bootstrap.to_csv(args.output_dir / "bootstrap_samples.csv", index=False)
    metadata = {
        "created_at_utc": datetime.now(timezone.utc).isoformat(),
        "method": "paired non-parametric spatial-block bootstrap",
        "reference": REFERENCE, "challenger": CHALLENGER,
        "resamples": args.resamples, "attempts": attempts, "seed": args.seed,
        "spatial_blocks": len(blocks), "rows": len(aligned),
        "data_sha256": sha256(args.data), "predictions_sha256": sha256(args.predictions),
    }
    (args.output_dir / "bootstrap_metadata.json").write_text(
        json.dumps(metadata, indent=2), encoding="utf-8"
    )
    print(differences.to_string(index=False))


if __name__ == "__main__":
    main()
