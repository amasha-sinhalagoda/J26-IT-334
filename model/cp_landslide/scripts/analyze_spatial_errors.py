"""Diagnose geographic errors from the calibrated spatial-CV policy.

The analysis is descriptive, not causal. It compares missed and detected
landslides in a target fold, measures distance from training positives, creates
subgroup summaries, and saves a geographic error map.
"""

from __future__ import annotations

import argparse
import hashlib
import json
from datetime import datetime, timezone
from pathlib import Path

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np
import pandas as pd


SOIL_FEATURES = [
    "soil_clay_0_30", "soil_sand_0_30", "soil_silt_0_30", "soil_oc_0_30",
    "soil_ph_0_30", "soil_bd_0_30", "soil_awc_0_30", "soil_clay_gradient",
    "soil_cec_0_30", "soil_clay_60_100",
]
TERRAIN_FEATURES = ["elevation_m", "slope_deg", "terrain_flat", "aspect_sin", "aspect_cos"]
RAINFALL_FEATURES = [
    "rain_1d_mm", "rain_3d_mm", "rain_7d_mm", "rain_14d_mm", "rain_30d_mm",
    "max_daily_rain_7d_mm", "rainfall_days_7d",
]
FEATURES = SOIL_FEATURES + TERRAIN_FEATURES + RAINFALL_FEATURES


def parse_args() -> argparse.Namespace:
    root = Path(__file__).resolve().parents[1]
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--data", type=Path,
        default=root / "data" / "processed" / "dataset_temporal_power_terrain.csv",
    )
    parser.add_argument(
        "--predictions", type=Path,
        default=root / "artifacts" / "calibrated_thresholds" / "calibrated_oof_predictions.csv",
    )
    parser.add_argument("--candidate", default="lightgbm_soil")
    parser.add_argument("--target-fold", type=int, default=0)
    parser.add_argument(
        "--output-dir", type=Path,
        default=root / "artifacts" / "spatial_error_analysis",
    )
    return parser.parse_args()


def sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def haversine_matrix_km(points: np.ndarray, references: np.ndarray) -> np.ndarray:
    lat1 = np.radians(points[:, 0])[:, None]
    lon1 = np.radians(points[:, 1])[:, None]
    lat2 = np.radians(references[:, 0])[None, :]
    lon2 = np.radians(references[:, 1])[None, :]
    delta_lat = lat2 - lat1
    delta_lon = lon2 - lon1
    value = np.sin(delta_lat / 2) ** 2 + np.cos(lat1) * np.cos(lat2) * np.sin(delta_lon / 2) ** 2
    return 6371.0088 * 2 * np.arcsin(np.sqrt(np.clip(value, 0, 1)))


def add_outcomes(frame: pd.DataFrame) -> pd.DataFrame:
    frame = frame.copy()
    frame["predicted_label"] = (
        frame["calibrated_probability"] >= frame["selected_threshold"]
    ).astype(int)
    conditions = [
        frame["label"].eq(1) & frame["predicted_label"].eq(1),
        frame["label"].eq(1) & frame["predicted_label"].eq(0),
        frame["label"].eq(0) & frame["predicted_label"].eq(1),
    ]
    frame["outcome"] = np.select(conditions, ["true_positive", "false_negative", "false_positive"], default="true_negative")
    return frame


def fold_summary(frame: pd.DataFrame) -> pd.DataFrame:
    rows = []
    for fold, group in frame.groupby("fold", sort=True):
        counts = group["outcome"].value_counts()
        tp = int(counts.get("true_positive", 0))
        fn = int(counts.get("false_negative", 0))
        fp = int(counts.get("false_positive", 0))
        tn = int(counts.get("true_negative", 0))
        rows.append({
            "fold": int(fold), "rows": len(group), "positives": tp + fn,
            "true_positive": tp, "false_negative": fn, "false_positive": fp,
            "true_negative": tn, "recall": tp / (tp + fn) if tp + fn else np.nan,
            "precision": tp / (tp + fp) if tp + fp else np.nan,
            "specificity": tn / (tn + fp) if tn + fp else np.nan,
        })
    return pd.DataFrame(rows)


def feature_comparison(target: pd.DataFrame) -> pd.DataFrame:
    positives = target[target["label"].eq(1)]
    missed = positives[positives["outcome"].eq("false_negative")]
    detected = positives[positives["outcome"].eq("true_positive")]
    rows = []
    for feature in FEATURES + ["nearest_training_positive_km"]:
        missed_values = missed[feature].dropna()
        detected_values = detected[feature].dropna()
        pooled = np.sqrt((missed_values.var(ddof=1) + detected_values.var(ddof=1)) / 2)
        standardized_difference = (
            (missed_values.mean() - detected_values.mean()) / pooled
            if pooled and np.isfinite(pooled) else np.nan
        )
        rows.append({
            "feature": feature,
            "feature_group": (
                "soil" if feature in SOIL_FEATURES else
                "terrain" if feature in TERRAIN_FEATURES else
                "rainfall" if feature in RAINFALL_FEATURES else "geographic_novelty"
            ),
            "missed_count": len(missed_values), "detected_count": len(detected_values),
            "missed_mean": missed_values.mean(), "detected_mean": detected_values.mean(),
            "missed_median": missed_values.median(), "detected_median": detected_values.median(),
            "standardized_mean_difference": standardized_difference,
            "absolute_standardized_difference": abs(standardized_difference),
        })
    return pd.DataFrame(rows).sort_values("absolute_standardized_difference", ascending=False)


def subgroup_summary(target: pd.DataFrame) -> pd.DataFrame:
    rows = []
    positives = target[target["label"].eq(1)]
    for column in ("source", "failure_group", "ref_date_type"):
        for value, group in positives.groupby(column, dropna=False):
            detected = int(group["outcome"].eq("true_positive").sum())
            rows.append({
                "subgroup_column": column, "subgroup_value": value,
                "positive_count": len(group), "detected": detected,
                "missed": len(group) - detected, "recall": detected / len(group),
            })
    return pd.DataFrame(rows).sort_values(["subgroup_column", "positive_count"], ascending=[True, False])


def save_map(target: pd.DataFrame, path: Path, candidate: str, fold: int) -> None:
    styles = {
        "true_negative": ("#b8c2cc", 18, "True negative"),
        "false_positive": ("#f59e0b", 30, "False positive"),
        "true_positive": ("#16a34a", 45, "Detected landslide"),
        "false_negative": ("#dc2626", 65, "Missed landslide"),
    }
    fig, ax = plt.subplots(figsize=(8, 8))
    for outcome, (color, size, label) in styles.items():
        subset = target[target["outcome"].eq(outcome)]
        ax.scatter(subset["meta_lon"], subset["meta_lat"], c=color, s=size, label=label,
                   alpha=0.8, edgecolors="white", linewidths=0.4)
    ax.set(title=f"Spatial errors: {candidate}, fold {fold}", xlabel="Longitude", ylabel="Latitude")
    ax.grid(alpha=0.2)
    ax.legend(loc="best")
    fig.tight_layout()
    fig.savefig(path, dpi=180)
    plt.close(fig)


def main() -> None:
    args = parse_args()
    data = pd.read_csv(args.data)
    predictions = pd.read_csv(args.predictions)
    predictions = predictions[predictions["candidate"].eq(args.candidate)].copy()
    if predictions.empty:
        raise ValueError(f"Candidate not found: {args.candidate}")
    frame = predictions.merge(data, on=["sample_id", "label", "fold"], how="left", validate="one_to_one")
    if frame["meta_lat"].isna().any() or frame["meta_lon"].isna().any():
        raise ValueError("Missing coordinates after joining predictions to data.")
    frame = add_outcomes(frame)

    target = frame[frame["fold"].eq(args.target_fold)].copy()
    if target.empty:
        raise ValueError(f"Target fold not found: {args.target_fold}")
    training_positives = frame[frame["fold"].ne(args.target_fold) & frame["label"].eq(1)]
    distances = haversine_matrix_km(
        target[["meta_lat", "meta_lon"]].to_numpy(),
        training_positives[["meta_lat", "meta_lon"]].drop_duplicates().to_numpy(),
    )
    target["nearest_training_positive_km"] = distances.min(axis=1)

    comparison = feature_comparison(target)
    args.output_dir.mkdir(parents=True, exist_ok=True)
    fold_summary(frame).to_csv(args.output_dir / "fold_error_summary.csv", index=False)
    comparison.to_csv(args.output_dir / "target_fold_feature_comparison.csv", index=False)
    subgroup_summary(target).to_csv(args.output_dir / "target_fold_subgroup_summary.csv", index=False)
    target.sort_values(["label", "outcome", "calibrated_probability"], ascending=[False, True, True]).to_csv(
        args.output_dir / "target_fold_cases.csv", index=False
    )
    save_map(target, args.output_dir / "target_fold_error_map.png", args.candidate, args.target_fold)

    positives = target[target["label"].eq(1)]
    metadata = {
        "created_at_utc": datetime.now(timezone.utc).isoformat(),
        "candidate": args.candidate, "target_fold": args.target_fold,
        "target_rows": len(target), "target_positives": int(len(positives)),
        "missed_landslides": int(positives["outcome"].eq("false_negative").sum()),
        "warning": "Feature contrasts are descriptive associations and must not be interpreted as causes.",
        "data_sha256": sha256(args.data), "predictions_sha256": sha256(args.predictions),
    }
    (args.output_dir / "error_analysis_metadata.json").write_text(json.dumps(metadata, indent=2), encoding="utf-8")
    print("Fold performance:")
    print(fold_summary(frame).to_string(index=False))
    print("\nLargest missed-versus-detected positive feature contrasts in target fold:")
    print(comparison.head(10).to_string(index=False))


if __name__ == "__main__":
    main()
