"""Generate a grouped TreeSHAP explanation from expanded model version 2.0.0."""

from __future__ import annotations

import argparse
import json
from pathlib import Path

import joblib
import numpy as np
import pandas as pd
import shap


WARNING = (
    "TreeSHAP describes contributions to this model output, not physical causality. "
    "Human-related inputs are OSM road/drainage proxies and do not prove road cuts, "
    "damage, or blocked drainage."
)


def parse_args() -> argparse.Namespace:
    root = Path(__file__).resolve().parents[1]
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--bundle",
        type=Path,
        default=root / "artifacts" / "final_model" / "2.0.0" / "model_bundle.joblib",
    )
    parser.add_argument(
        "--input",
        type=Path,
        default=root
        / "data"
        / "processed"
        / "dataset_temporal_power_terrain_human.csv",
    )
    parser.add_argument("--sample-id")
    parser.add_argument(
        "--output",
        type=Path,
        default=root / "artifacts" / "final_model" / "2.0.0" / "example_explanation.json",
    )
    return parser.parse_args()


def calibrate(bundle: dict, raw_probability: float) -> float:
    clipped = np.clip(raw_probability, 1e-6, 1 - 1e-6)
    logit = np.array([[np.log(clipped / (1 - clipped))]])
    return float(bundle["calibrator"].predict_proba(logit)[0, 1])


def main() -> None:
    args = parse_args()
    bundle = joblib.load(args.bundle)
    data = pd.read_csv(args.input)
    if args.sample_id is None:
        sample = data.iloc[0]
    else:
        matches = data.loc[data["sample_id"].astype(str).eq(str(args.sample_id))]
        if len(matches) != 1:
            raise ValueError("--sample-id must match exactly one row.")
        sample = matches.iloc[0]
    features = list(bundle["features"])
    frame = pd.DataFrame([sample[features].astype(float).to_dict()], columns=features)
    raw_probability = float(bundle["model"].predict_proba(frame)[0, 1])
    calibrated_probability = calibrate(bundle, raw_probability)

    explanation = shap.TreeExplainer(bundle["model"])(frame)
    shap_values = np.asarray(explanation.values[0], dtype=float)
    baseline = float(np.asarray(explanation.base_values).reshape(-1)[0])
    model_output = baseline + float(shap_values.sum())
    raw_score = float(bundle["model"].predict(frame, raw_score=True)[0])
    if not np.isclose(model_output, raw_score, rtol=1e-5, atol=1e-6):
        raise RuntimeError("TreeSHAP additivity verification failed.")

    feature_to_group = {
        feature: group
        for group, members in bundle["feature_groups"].items()
        for feature in members
    }
    absolute_total = float(np.abs(shap_values).sum())
    factors = []
    group_signed: dict[str, float] = {}
    group_absolute: dict[str, float] = {}
    for feature, shap_value in zip(features, shap_values, strict=True):
        group = feature_to_group[feature]
        group_signed[group] = group_signed.get(group, 0.0) + float(shap_value)
        group_absolute[group] = group_absolute.get(group, 0.0) + abs(float(shap_value))
        factors.append(
            {
                "feature": feature,
                "group": group,
                "value": float(frame.iloc[0][feature]),
                "shap_value": float(shap_value),
                "absolute_share": (
                    abs(float(shap_value)) / absolute_total if absolute_total else 0.0
                ),
                "direction": (
                    "increased_risk"
                    if shap_value > 0
                    else "decreased_risk"
                    if shap_value < 0
                    else "neutral"
                ),
            }
        )
    factors.sort(key=lambda item: item["absolute_share"], reverse=True)
    environmental_groups = [g for g in group_signed if g.startswith("environmental.")]
    human_groups = [g for g in group_signed if g.startswith("human_induced.")]
    environmental_absolute = sum(group_absolute[g] for g in environmental_groups)
    human_absolute = sum(group_absolute[g] for g in human_groups)
    result = {
        "sample_id": str(sample["sample_id"]),
        "model": {
            "name": bundle["model_name"],
            "version": bundle["model_version"],
        },
        "raw_probability": raw_probability,
        "calibrated_probability": calibrated_probability,
        "development_threshold": float(bundle["threshold"]),
        "risk_detected": bool(calibrated_probability >= bundle["threshold"]),
        "explanation_method": "TreeSHAP",
        "baseline_log_odds": baseline,
        "model_output_log_odds": model_output,
        "additivity_verified": True,
        "factor_attribution": {
            "environmental_signed_total": sum(group_signed[g] for g in environmental_groups),
            "human_induced_signed_total": sum(group_signed[g] for g in human_groups),
            "environmental_absolute_share": (
                environmental_absolute / absolute_total if absolute_total else 0.0
            ),
            "human_induced_absolute_share": (
                human_absolute / absolute_total if absolute_total else 0.0
            ),
            "group_signed_totals": group_signed,
            "group_absolute_shares": {
                group: value / absolute_total if absolute_total else 0.0
                for group, value in group_absolute.items()
            },
        },
        "top_factors": factors[:10],
        "all_factors": factors,
        "warning": WARNING,
    }
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(result, indent=2), encoding="utf-8")
    print(json.dumps({**result, "all_factors": "omitted from console"}, indent=2))
    print(f"Saved explanation to {args.output}")


if __name__ == "__main__":
    main()
