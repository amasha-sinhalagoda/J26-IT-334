"""Cross-fit probability calibration and safety-oriented alert thresholds.

For each spatial test fold, a Platt calibrator and decision threshold are fitted
using only the other folds. The threshold maximizes precision while satisfying
the requested minimum recall on those development folds. The held-out results
therefore estimate the complete calibration-and-threshold policy without using
the evaluated fold's labels.
"""

from __future__ import annotations

import argparse
import hashlib
import json
from datetime import datetime, timezone
from pathlib import Path

import numpy as np
import pandas as pd
from sklearn.linear_model import LogisticRegression
from sklearn.metrics import (
    average_precision_score,
    brier_score_loss,
    confusion_matrix,
    f1_score,
    log_loss,
    precision_score,
    recall_score,
    roc_auc_score,
)


EPSILON = 1e-6
RANDOM_SEED = 42


def parse_args() -> argparse.Namespace:
    root = Path(__file__).resolve().parents[1]
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--predictions",
        type=Path,
        default=root / "artifacts" / "nested_spatial_cv" / "nested_oof_predictions.csv",
    )
    parser.add_argument(
        "--output-dir",
        type=Path,
        default=root / "artifacts" / "calibrated_thresholds",
    )
    parser.add_argument(
        "--target-recall",
        type=float,
        default=0.80,
        help="Minimum recall required when selecting a threshold (default: 0.80).",
    )
    return parser.parse_args()


def sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def logit(probability: np.ndarray) -> np.ndarray:
    clipped = np.clip(probability, EPSILON, 1 - EPSILON)
    return np.log(clipped / (1 - clipped)).reshape(-1, 1)


def fit_calibrator(labels: np.ndarray, probability: np.ndarray) -> LogisticRegression:
    calibrator = LogisticRegression(random_state=RANDOM_SEED)
    calibrator.fit(logit(probability), labels)
    return calibrator


def calibrate(calibrator: LogisticRegression, probability: np.ndarray) -> np.ndarray:
    return calibrator.predict_proba(logit(probability))[:, 1]


def choose_threshold(
    labels: np.ndarray, probability: np.ndarray, target_recall: float
) -> dict[str, float]:
    candidates = np.unique(np.concatenate(([0.0], probability, [1.0])))
    rows = []
    for threshold in candidates:
        predicted = probability >= threshold
        recall = recall_score(labels, predicted, zero_division=0)
        if recall + 1e-12 < target_recall:
            continue
        precision = precision_score(labels, predicted, zero_division=0)
        tn, fp, fn, tp = confusion_matrix(labels, predicted, labels=[0, 1]).ravel()
        specificity = tn / (tn + fp) if tn + fp else 0.0
        rows.append((precision, specificity, threshold, recall))
    if not rows:
        raise ValueError("No threshold satisfies the requested recall.")
    precision, specificity, threshold, recall = max(rows)
    return {
        "threshold": float(threshold),
        "training_recall": float(recall),
        "training_precision": float(precision),
        "training_specificity": float(specificity),
    }


def classification_metrics(
    labels: np.ndarray, probability: np.ndarray, threshold: np.ndarray | float
) -> dict[str, float | int]:
    predicted = probability >= threshold
    tn, fp, fn, tp = confusion_matrix(labels, predicted, labels=[0, 1]).ravel()
    specificity = tn / (tn + fp) if tn + fp else 0.0
    npv = tn / (tn + fn) if tn + fn else 0.0
    return {
        "true_negative": int(tn),
        "false_positive": int(fp),
        "false_negative": int(fn),
        "true_positive": int(tp),
        "recall": recall_score(labels, predicted, zero_division=0),
        "precision": precision_score(labels, predicted, zero_division=0),
        "specificity": specificity,
        "negative_predictive_value": npv,
        "f1": f1_score(labels, predicted, zero_division=0),
        "alert_rate": float(predicted.mean()),
    }


def expected_calibration_error(
    labels: np.ndarray, probability: np.ndarray, bins: int = 10
) -> float:
    frame = pd.DataFrame({"label": labels, "probability": probability})
    frame["bin"] = pd.qcut(frame["probability"], q=bins, duplicates="drop")
    grouped = frame.groupby("bin", observed=True)
    return float(
        sum(
            len(group) / len(frame)
            * abs(group["label"].mean() - group["probability"].mean())
            for _, group in grouped
        )
    )


def probability_metrics(labels: np.ndarray, probability: np.ndarray) -> dict[str, float]:
    return {
        "pr_auc": average_precision_score(labels, probability),
        "roc_auc": roc_auc_score(labels, probability),
        "brier": brier_score_loss(labels, probability),
        "log_loss": log_loss(labels, probability),
        "ece_10_quantile_bins": expected_calibration_error(labels, probability),
    }


def reliability_rows(
    candidate: str, kind: str, labels: np.ndarray, probability: np.ndarray
) -> list[dict[str, float | int | str]]:
    frame = pd.DataFrame({"label": labels, "probability": probability})
    frame["bin"] = pd.qcut(frame["probability"], q=10, duplicates="drop")
    rows = []
    for bin_number, (_, group) in enumerate(frame.groupby("bin", observed=True), start=1):
        rows.append(
            {
                "candidate": candidate,
                "probability_type": kind,
                "bin": bin_number,
                "count": len(group),
                "mean_probability": group["probability"].mean(),
                "observed_rate": group["label"].mean(),
            }
        )
    return rows


def main() -> None:
    args = parse_args()
    if not 0 < args.target_recall <= 1:
        raise ValueError("--target-recall must be in (0, 1].")
    predictions = pd.read_csv(args.predictions)
    required = {"sample_id", "label", "fold", "candidate", "probability"}
    missing = required.difference(predictions.columns)
    if missing:
        raise ValueError(f"Missing columns: {sorted(missing)}")
    if predictions.duplicated(["sample_id", "candidate"]).any():
        raise ValueError("Duplicate sample/candidate predictions found.")

    calibrated_parts = []
    fold_rows = []
    calibration_parameter_rows = []
    recommended_rows = []
    probability_rows = []
    reliability = []

    for candidate, candidate_frame in predictions.groupby("candidate", sort=True):
        candidate_frame = candidate_frame.copy()
        candidate_frame["calibrated_probability"] = np.nan
        candidate_frame["selected_threshold"] = np.nan

        for fold in sorted(candidate_frame["fold"].unique()):
            train_mask = candidate_frame["fold"].ne(fold)
            test_mask = ~train_mask
            train = candidate_frame.loc[train_mask]
            test = candidate_frame.loc[test_mask]
            calibrator = fit_calibrator(
                train["label"].to_numpy(), train["probability"].to_numpy()
            )
            calibrated_train = calibrate(calibrator, train["probability"].to_numpy())
            calibrated_test = calibrate(calibrator, test["probability"].to_numpy())
            selection = choose_threshold(
                train["label"].to_numpy(), calibrated_train, args.target_recall
            )
            threshold = selection["threshold"]
            candidate_frame.loc[test_mask, "calibrated_probability"] = calibrated_test
            candidate_frame.loc[test_mask, "selected_threshold"] = threshold
            fold_metrics = classification_metrics(
                test["label"].to_numpy(), calibrated_test, threshold
            )
            fold_rows.append(
                {
                    "candidate": candidate,
                    "test_fold": int(fold),
                    "threshold": threshold,
                    **selection,
                    **fold_metrics,
                }
            )
            calibration_parameter_rows.append(
                {
                    "candidate": candidate,
                    "test_fold": int(fold),
                    "calibration_intercept": float(calibrator.intercept_[0]),
                    "calibration_coefficient": float(calibrator.coef_[0, 0]),
                }
            )

        labels = candidate_frame["label"].to_numpy()
        raw_probability = candidate_frame["probability"].to_numpy()
        calibrated_probability = candidate_frame["calibrated_probability"].to_numpy()
        thresholds = candidate_frame["selected_threshold"].to_numpy()
        for kind, probability in (
            ("raw", raw_probability),
            ("cross_fitted_platt", calibrated_probability),
        ):
            probability_rows.append(
                {"candidate": candidate, "probability_type": kind, **probability_metrics(labels, probability)}
            )
            reliability.extend(reliability_rows(candidate, kind, labels, probability))

        policy_metrics = classification_metrics(labels, calibrated_probability, thresholds)
        full_calibrator = fit_calibrator(labels, raw_probability)
        full_calibrated = calibrate(full_calibrator, raw_probability)
        final_selection = choose_threshold(labels, full_calibrated, args.target_recall)
        recommended_rows.append(
            {
                "candidate": candidate,
                "target_recall": args.target_recall,
                "development_threshold": final_selection["threshold"],
                "calibration_intercept": float(full_calibrator.intercept_[0]),
                "calibration_coefficient": float(full_calibrator.coef_[0, 0]),
                **{f"cross_fitted_{key}": value for key, value in policy_metrics.items()},
            }
        )
        calibrated_parts.append(candidate_frame)

    args.output_dir.mkdir(parents=True, exist_ok=True)
    calibrated = pd.concat(calibrated_parts, ignore_index=True)
    pd.DataFrame(probability_rows).to_csv(args.output_dir / "calibration_metrics.csv", index=False)
    pd.DataFrame(fold_rows).to_csv(args.output_dir / "threshold_fold_metrics.csv", index=False)
    pd.DataFrame(recommended_rows).to_csv(args.output_dir / "recommended_thresholds.csv", index=False)
    pd.DataFrame(calibration_parameter_rows).to_csv(
        args.output_dir / "fold_calibration_parameters.csv", index=False
    )
    pd.DataFrame(reliability).to_csv(args.output_dir / "reliability_bins.csv", index=False)
    calibrated.to_csv(args.output_dir / "calibrated_oof_predictions.csv", index=False)
    metadata = {
        "created_at_utc": datetime.now(timezone.utc).isoformat(),
        "method": "spatial-fold cross-fitted Platt calibration and threshold selection",
        "target_recall": args.target_recall,
        "threshold_rule": "maximize precision, then specificity, subject to target recall",
        "development_threshold_warning": "Validate or revise for deployment costs and new external data.",
        "predictions_sha256": sha256(args.predictions),
    }
    (args.output_dir / "decision_metadata.json").write_text(
        json.dumps(metadata, indent=2), encoding="utf-8"
    )

    print("Calibration metrics:")
    print(pd.DataFrame(probability_rows).to_string(index=False))
    print("\nCross-fitted threshold policy and development threshold:")
    print(pd.DataFrame(recommended_rows).to_string(index=False))


if __name__ == "__main__":
    main()
