"""Nested spatial cross-validation for the two leading landslide candidates.

Outer folds are used only once for final evaluation. Hyperparameters are chosen
using the remaining spatial folds as inner validation folds. The primary tuning
metric is PR-AUC, followed by ROC-AUC and Brier score.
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
from xgboost import XGBClassifier

from train_spatial_cv import SOIL_FEATURES, TERRAIN_FEATURES, metric_row, validate_data


RANDOM_SEED = 42
CANDIDATES = {
    "xgboost_soil_terrain": {
        "algorithm": "xgboost",
        "features": SOIL_FEATURES + TERRAIN_FEATURES,
        "grid": {
            "n_estimators": [200, 400],
            "learning_rate": [0.03, 0.07],
            "max_depth": [3, 4],
            "min_child_weight": [3],
            "subsample": [0.8],
            "colsample_bytree": [0.8],
            "reg_lambda": [1.0],
        },
    },
    "lightgbm_soil": {
        "algorithm": "lightgbm",
        "features": SOIL_FEATURES,
        "grid": {
            "n_estimators": [200, 400],
            "learning_rate": [0.03, 0.07],
            "num_leaves": [15, 31],
            "min_child_samples": [20],
            "subsample": [0.8],
            "colsample_bytree": [0.8],
            "reg_lambda": [1.0],
        },
    },
}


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
        default=root / "artifacts" / "nested_spatial_cv",
    )
    parser.add_argument(
        "--quick",
        action="store_true",
        help="Use one configuration per candidate to verify the nested-CV pipeline.",
    )
    return parser.parse_args()


def class_ratio(labels: pd.Series) -> float:
    positives = int(labels.sum())
    negatives = int(len(labels) - positives)
    if positives == 0:
        raise ValueError("A training split has no positive samples.")
    return negatives / positives


def build_model(candidate: str, parameters: dict[str, Any], labels: pd.Series):
    algorithm = CANDIDATES[candidate].get("algorithm")
    if algorithm == "xgboost":
        return XGBClassifier(
            **parameters,
            scale_pos_weight=class_ratio(labels),
            eval_metric="logloss",
            n_jobs=-1,
            random_state=RANDOM_SEED,
        )
    if algorithm == "lightgbm":
        return LGBMClassifier(
            **parameters,
            class_weight="balanced",
            verbosity=-1,
            n_jobs=-1,
            random_state=RANDOM_SEED,
        )
    raise ValueError(f"Unknown candidate: {candidate}")


def inner_score(
    data: pd.DataFrame,
    outer_train_mask: pd.Series,
    features: list[str],
    candidate: str,
    parameters: dict[str, Any],
) -> tuple[dict[str, float], list[dict[str, float]]]:
    fold_rows = []
    inner_folds = sorted(data.loc[outer_train_mask, "fold"].unique())
    for inner_fold in inner_folds:
        validation_mask = outer_train_mask & data["fold"].eq(inner_fold)
        training_mask = outer_train_mask & ~data["fold"].eq(inner_fold)
        model = build_model(candidate, parameters, data.loc[training_mask, "label"])
        model.fit(data.loc[training_mask, features], data.loc[training_mask, "label"])
        probability = model.predict_proba(data.loc[validation_mask, features])[:, 1]
        labels = data.loc[validation_mask, "label"].to_numpy()
        fold_rows.append(
            {
                "inner_fold": int(inner_fold),
                "pr_auc": float(average_precision_score(labels, probability)),
                "roc_auc": float(roc_auc_score(labels, probability)),
                "brier": float(brier_score_loss(labels, probability)),
            }
        )

    folds = pd.DataFrame(fold_rows)
    summary = {
        "inner_pr_auc_mean": float(folds["pr_auc"].mean()),
        "inner_pr_auc_std": float(folds["pr_auc"].std(ddof=1)),
        "inner_roc_auc_mean": float(folds["roc_auc"].mean()),
        "inner_roc_auc_std": float(folds["roc_auc"].std(ddof=1)),
        "inner_brier_mean": float(folds["brier"].mean()),
    }
    return summary, fold_rows


def choose_parameters(tuning_rows: list[dict[str, Any]]) -> dict[str, Any]:
    ranked = sorted(
        tuning_rows,
        key=lambda row: (
            -row["inner_pr_auc_mean"],
            -row["inner_roc_auc_mean"],
            row["inner_brier_mean"],
        ),
    )
    return ranked[0]


def nested_compare(
    data: pd.DataFrame, quick: bool
) -> tuple[pd.DataFrame, pd.DataFrame, pd.DataFrame, pd.DataFrame, pd.DataFrame]:
    outer_folds = sorted(data["fold"].unique())
    tuning_output: list[dict[str, Any]] = []
    selected_output: list[dict[str, Any]] = []
    outer_metrics_output: list[dict[str, Any]] = []
    prediction_output: list[pd.DataFrame] = []

    for candidate, specification in CANDIDATES.items():
        features = specification["features"]
        grid = list(ParameterGrid(specification["grid"]))
        if quick:
            grid = grid[:1]
        candidate_oof = np.full(len(data), np.nan, dtype="float64")

        for outer_fold in outer_folds:
            print(f"\n{candidate} | outer fold {outer_fold} | configurations: {len(grid)}")
            outer_train_mask = data["fold"].ne(outer_fold)
            outer_test_mask = ~outer_train_mask
            fold_tuning_rows = []

            for index, parameters in enumerate(grid, start=1):
                summary, inner_folds = inner_score(
                    data, outer_train_mask, features, candidate, parameters
                )
                row = {
                    "candidate": candidate,
                    "outer_fold": int(outer_fold),
                    "configuration": index,
                    "parameters": json.dumps(parameters, sort_keys=True),
                    **summary,
                }
                fold_tuning_rows.append(row)
                tuning_output.append(row)
                print(
                    f"  [{index}/{len(grid)}] PR-AUC={summary['inner_pr_auc_mean']:.4f} "
                    f"ROC-AUC={summary['inner_roc_auc_mean']:.4f}"
                )

            selected = choose_parameters(fold_tuning_rows)
            selected_parameters = json.loads(selected["parameters"])
            model = build_model(
                candidate, selected_parameters, data.loc[outer_train_mask, "label"]
            )
            model.fit(data.loc[outer_train_mask, features], data.loc[outer_train_mask, "label"])
            probability = model.predict_proba(data.loc[outer_test_mask, features])[:, 1]
            candidate_oof[outer_test_mask.to_numpy()] = probability

            labels = data.loc[outer_test_mask, "label"].to_numpy()
            metrics = metric_row(labels, probability)
            selected_output.append(
                {
                    "candidate": candidate,
                    "outer_fold": int(outer_fold),
                    "parameters": selected["parameters"],
                    "inner_pr_auc_mean": selected["inner_pr_auc_mean"],
                    "inner_roc_auc_mean": selected["inner_roc_auc_mean"],
                }
            )
            outer_metrics_output.append(
                {
                    "candidate": candidate,
                    "outer_fold": int(outer_fold),
                    "train_rows": int(outer_train_mask.sum()),
                    "test_rows": int(outer_test_mask.sum()),
                    "test_positives": int(labels.sum()),
                    **metrics,
                }
            )
            print(
                f"  selected -> outer PR-AUC={metrics['pr_auc']:.4f} "
                f"ROC-AUC={metrics['roc_auc']:.4f} Brier={metrics['brier']:.4f}"
            )

        if np.isnan(candidate_oof).any():
            raise RuntimeError(f"Incomplete outer-fold predictions for {candidate}.")
        prediction_output.append(
            pd.DataFrame(
                {
                    "sample_id": data["sample_id"],
                    "label": data["label"],
                    "fold": data["fold"],
                    "candidate": candidate,
                    "probability": candidate_oof,
                }
            )
        )

    predictions = pd.concat(prediction_output, ignore_index=True)
    comparison_rows = []
    outer_metrics = pd.DataFrame(outer_metrics_output)
    for candidate, subset in predictions.groupby("candidate"):
        metrics = metric_row(subset["label"].to_numpy(), subset["probability"].to_numpy())
        candidate_folds = outer_metrics[outer_metrics["candidate"].eq(candidate)]
        comparison_rows.append(
            {
                "candidate": candidate,
                "feature_count": len(CANDIDATES[candidate]["features"]),
                **metrics,
                "outer_roc_auc_mean": float(candidate_folds["roc_auc"].mean()),
                "outer_roc_auc_std": float(candidate_folds["roc_auc"].std(ddof=1)),
                "outer_pr_auc_mean": float(candidate_folds["pr_auc"].mean()),
                "outer_pr_auc_std": float(candidate_folds["pr_auc"].std(ddof=1)),
            }
        )

    comparison = pd.DataFrame(comparison_rows).sort_values(
        ["pr_auc", "roc_auc"], ascending=False
    )
    return (
        comparison,
        outer_metrics,
        predictions,
        pd.DataFrame(tuning_output),
        pd.DataFrame(selected_output),
    )


def sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as source:
        for chunk in iter(lambda: source.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def main() -> None:
    args = parse_args()
    data = pd.read_csv(args.input)
    validate_data(data)
    print(
        f"Rows: {len(data)} | positives: {int(data.label.sum())} | "
        f"outer folds: {data.fold.nunique()}"
    )
    comparison, outer_metrics, predictions, tuning, selected = nested_compare(data, args.quick)

    args.output_dir.mkdir(parents=True, exist_ok=True)
    comparison.to_csv(args.output_dir / "nested_model_comparison.csv", index=False)
    outer_metrics.to_csv(args.output_dir / "outer_fold_metrics.csv", index=False)
    predictions.to_csv(args.output_dir / "nested_oof_predictions.csv", index=False)
    tuning.to_csv(args.output_dir / "inner_tuning_results.csv", index=False)
    selected.to_csv(args.output_dir / "selected_parameters.csv", index=False)
    metadata = {
        "created_at_utc": datetime.now(timezone.utc).isoformat(),
        "input_file": str(args.input.resolve()),
        "input_sha256": sha256(args.input),
        "random_seed": RANDOM_SEED,
        "quick": args.quick,
        "selection_order": ["highest mean inner PR-AUC", "highest mean inner ROC-AUC", "lowest mean inner Brier"],
        "candidates": CANDIDATES,
        "outer_test_policy": "Outer fold is never used for tuning or parameter selection.",
    }
    (args.output_dir / "nested_run_metadata.json").write_text(
        json.dumps(metadata, indent=2), encoding="utf-8"
    )
    print("\nNested spatial-CV comparison:")
    print(comparison.to_string(index=False))
    print(f"\nWrote nested-CV artifacts to {args.output_dir}")


if __name__ == "__main__":
    main()
