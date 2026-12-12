"""Estimate uncertainty in nested-CV metrics with a paired spatial bootstrap.

The script resamples complete spatial blocks rather than individual rows. Both
candidate models are evaluated on every identical resample, so paired metric
differences quantify whether their apparent performance gap is reliable.
"""

from __future__ import annotations

import argparse
import hashlib
import json
from datetime import datetime, timezone
from pathlib import Path

import numpy as np
import pandas as pd
from sklearn.metrics import average_precision_score, brier_score_loss, roc_auc_score


RANDOM_SEED = 42
DEFAULT_RESAMPLES = 2_000
REFERENCE = "lightgbm_soil"
CHALLENGER = "xgboost_soil_terrain"


def parse_args() -> argparse.Namespace:
    root = Path(__file__).resolve().parents[1]
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--data",
        type=Path,
        default=root / "data" / "processed" / "dataset_temporal_power_terrain.csv",
    )
    parser.add_argument(
        "--predictions",
        type=Path,
        default=root / "artifacts" / "nested_spatial_cv" / "nested_oof_predictions.csv",
    )
    parser.add_argument(
        "--output-dir",
        type=Path,
        default=root / "artifacts" / "bootstrap_uncertainty",
    )
    parser.add_argument("--resamples", type=int, default=DEFAULT_RESAMPLES)
    parser.add_argument("--seed", type=int, default=RANDOM_SEED)
    return parser.parse_args()


def sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def load_aligned(data_path: Path, predictions_path: Path) -> pd.DataFrame:
    data = pd.read_csv(data_path, usecols=["sample_id", "label", "block_id"])
    predictions = pd.read_csv(predictions_path)
    required = {"sample_id", "label", "candidate", "probability"}
    missing = required.difference(predictions.columns)
    if missing:
        raise ValueError(f"Prediction file is missing columns: {sorted(missing)}")

    duplicate = predictions.duplicated(["sample_id", "candidate"])
    if duplicate.any():
        raise ValueError("Predictions contain duplicate sample/candidate rows.")

    wide = predictions.pivot(index="sample_id", columns="candidate", values="probability")
    expected = {REFERENCE, CHALLENGER}
    missing_candidates = expected.difference(wide.columns)
    if missing_candidates:
        raise ValueError(f"Missing candidate predictions: {sorted(missing_candidates)}")

    aligned = data.merge(wide.reset_index(), on="sample_id", how="inner", validate="one_to_one")
    if len(aligned) != len(data):
        raise ValueError("Not every dataset row has an out-of-fold prediction.")
    if aligned[[REFERENCE, CHALLENGER]].isna().any().any():
        raise ValueError("Candidate probabilities contain missing values.")

    prediction_labels = predictions.groupby("sample_id")["label"].nunique()
    if (prediction_labels != 1).any():
        raise ValueError("A sample has inconsistent prediction labels.")
    labels = predictions.drop_duplicates("sample_id").set_index("sample_id")["label"]
    if not np.array_equal(
        aligned["label"].to_numpy(), labels.loc[aligned["sample_id"]].to_numpy()
    ):
        raise ValueError("Labels differ between the dataset and prediction file.")
    return aligned


def metrics(labels: np.ndarray, probabilities: np.ndarray) -> dict[str, float]:
    return {
        "pr_auc": average_precision_score(labels, probabilities),
        "roc_auc": roc_auc_score(labels, probabilities),
        "brier": brier_score_loss(labels, probabilities),
    }


def percentile_interval(values: pd.Series) -> tuple[float, float]:
    lower, upper = np.quantile(values, [0.025, 0.975])
    return float(lower), float(upper)


def main() -> None:
    args = parse_args()
    if args.resamples < 100:
        raise ValueError("Use at least 100 bootstrap resamples.")
    aligned = load_aligned(args.data, args.predictions)
    block_indices = {
        block: rows.to_numpy()
        for block, rows in aligned.groupby("block_id", sort=True).groups.items()
    }
    blocks = np.asarray(list(block_indices))
    if len(blocks) < 2:
        raise ValueError("At least two spatial blocks are required.")

    rng = np.random.default_rng(args.seed)
    rows: list[dict[str, float | int]] = []
    attempts = 0
    while len(rows) < args.resamples:
        attempts += 1
        sampled_blocks = rng.choice(blocks, size=len(blocks), replace=True)
        sampled_rows = np.concatenate([block_indices[block] for block in sampled_blocks])
        sample = aligned.loc[sampled_rows]
        labels = sample["label"].to_numpy()
        if np.unique(labels).size != 2:
            continue

        reference_metrics = metrics(labels, sample[REFERENCE].to_numpy())
        challenger_metrics = metrics(labels, sample[CHALLENGER].to_numpy())
        row: dict[str, float | int] = {"resample": len(rows)}
        for metric_name in ("pr_auc", "roc_auc", "brier"):
            row[f"{REFERENCE}_{metric_name}"] = reference_metrics[metric_name]
            row[f"{CHALLENGER}_{metric_name}"] = challenger_metrics[metric_name]
            row[f"difference_{metric_name}"] = (
                challenger_metrics[metric_name] - reference_metrics[metric_name]
            )
        rows.append(row)

    samples = pd.DataFrame(rows)
    point_metrics = {
        candidate: metrics(aligned["label"].to_numpy(), aligned[candidate].to_numpy())
        for candidate in (REFERENCE, CHALLENGER)
    }

    interval_rows = []
    for candidate in (REFERENCE, CHALLENGER):
        for metric_name in ("pr_auc", "roc_auc", "brier"):
            lower, upper = percentile_interval(samples[f"{candidate}_{metric_name}"])
            interval_rows.append(
                {
                    "candidate": candidate,
                    "metric": metric_name,
                    "point_estimate": point_metrics[candidate][metric_name],
                    "ci_95_lower": lower,
                    "ci_95_upper": upper,
                }
            )

    difference_rows = []
    for metric_name in ("pr_auc", "roc_auc", "brier"):
        values = samples[f"difference_{metric_name}"]
        lower, upper = percentile_interval(values)
        lower_is_better = metric_name == "brier"
        probability_challenger_better = float((values < 0).mean()) if lower_is_better else float((values > 0).mean())
        difference_rows.append(
            {
                "comparison": f"{CHALLENGER} minus {REFERENCE}",
                "metric": metric_name,
                "point_difference": point_metrics[CHALLENGER][metric_name]
                - point_metrics[REFERENCE][metric_name],
                "ci_95_lower": lower,
                "ci_95_upper": upper,
                "ci_excludes_zero": bool(lower > 0 or upper < 0),
                "probability_challenger_better": probability_challenger_better,
                "better_direction": "negative" if lower_is_better else "positive",
            }
        )

    args.output_dir.mkdir(parents=True, exist_ok=True)
    pd.DataFrame(interval_rows).to_csv(args.output_dir / "candidate_intervals.csv", index=False)
    pd.DataFrame(difference_rows).to_csv(args.output_dir / "paired_differences.csv", index=False)
    samples.to_csv(args.output_dir / "bootstrap_samples.csv", index=False)
    metadata = {
        "created_at_utc": datetime.now(timezone.utc).isoformat(),
        "method": "paired non-parametric spatial-block bootstrap",
        "confidence_interval": "2.5th and 97.5th percentiles",
        "resamples": args.resamples,
        "valid_attempts": attempts,
        "random_seed": args.seed,
        "spatial_blocks": int(len(blocks)),
        "rows": int(len(aligned)),
        "reference": REFERENCE,
        "challenger": CHALLENGER,
        "data_sha256": sha256(args.data),
        "predictions_sha256": sha256(args.predictions),
        "interpretation": "A paired-difference interval excluding zero supports a reliable difference.",
    }
    (args.output_dir / "bootstrap_metadata.json").write_text(
        json.dumps(metadata, indent=2), encoding="utf-8"
    )

    print(pd.DataFrame(interval_rows).to_string(index=False))
    print("\nPaired differences (challenger minus reference):")
    print(pd.DataFrame(difference_rows).to_string(index=False))


if __name__ == "__main__":
    main()
