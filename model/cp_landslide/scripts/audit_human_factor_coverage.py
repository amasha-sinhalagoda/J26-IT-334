"""Audit temporal and subgroup coverage of derived OSM human-factor proxies."""

from __future__ import annotations

import argparse
import json
from datetime import datetime, timezone
from pathlib import Path

import matplotlib

matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np
import pandas as pd


SOURCES = ("road", "drainage")
RADII_M = (100, 250, 500)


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
        default=root / "artifacts" / "human_factor_coverage",
    )
    return parser.parse_args()


def summarize_group(group: pd.DataFrame) -> dict[str, float | int]:
    result: dict[str, float | int] = {
        "samples": len(group),
        "positives": int(group["label"].sum()),
        "positive_rate": float(group["label"].mean()),
    }
    for source in SOURCES:
        result[f"{source}_nearest_m_median"] = float(
            group[f"{source}_nearest_m"].median()
        )
        for radius in RADII_M:
            result[f"{source}_within_{radius}m_rate"] = float(
                group[f"{source}_length_{radius}m_m"].gt(0).mean()
            )
    return result


def grouped_summary(data: pd.DataFrame, column: str) -> pd.DataFrame:
    rows = []
    for value, group in data.groupby(column, dropna=False):
        rows.append({column: value, **summarize_group(group)})
    return pd.DataFrame(rows)


def warning_messages(
    data: pd.DataFrame, by_year: pd.DataFrame, by_label: pd.DataFrame
) -> list[str]:
    warnings = []
    if len(by_year) >= 2:
        first = by_year.sort_values("year").iloc[0]
        last = by_year.sort_values("year").iloc[-1]
        for source in SOURCES:
            column = f"{source}_within_500m_rate"
            change = float(last[column] - first[column])
            if abs(change) >= 0.20:
                warnings.append(
                    f"{source} coverage within 500 m changed by {change:+.1%} "
                    "between the first and last sample years; model mapping-year "
                    "dependence must be tested."
                )
    if set(by_label["label"]) == {0, 1}:
        indexed = by_label.set_index("label")
        for source in SOURCES:
            column = f"{source}_within_500m_rate"
            difference = float(indexed.loc[1, column] - indexed.loc[0, column])
            if abs(difference) >= 0.15:
                warnings.append(
                    f"{source} coverage within 500 m differs by {difference:+.1%} "
                    "between positive and negative samples; inspect sampling bias."
                )
    for source in SOURCES:
        rate = float(data[f"{source}_length_500m_m"].gt(0).mean())
        if rate < 0.25:
            warnings.append(
                f"Only {rate:.1%} of samples have mapped {source} geometry within "
                "500 m; zero density may mean either true absence or incomplete mapping."
            )
    return warnings


def plot_yearly_coverage(by_year: pd.DataFrame, output: Path) -> None:
    figure, axes = plt.subplots(1, 2, figsize=(12, 4.5), sharey=True)
    for axis, source in zip(axes, SOURCES):
        for radius in RADII_M:
            axis.plot(
                by_year["year"],
                by_year[f"{source}_within_{radius}m_rate"],
                marker="o",
                label=f"within {radius} m",
            )
        axis.set_title(source.capitalize())
        axis.set_xlabel("Reference year")
        axis.set_ylim(0, 1)
        axis.grid(alpha=0.25)
    axes[0].set_ylabel("Share of samples with mapped geometry")
    axes[1].legend(loc="best")
    figure.suptitle("Temporal OSM proxy coverage (pre-reference-date geometry only)")
    figure.tight_layout()
    figure.savefig(output, dpi=180, bbox_inches="tight")
    plt.close(figure)


def main() -> None:
    args = parse_args()
    data = pd.read_csv(args.input, parse_dates=["ref_date"])
    required = {"sample_id", "label", "fold", "ref_date"}
    for source in SOURCES:
        required.add(f"{source}_nearest_m")
        required.update(f"{source}_length_{radius}m_m" for radius in RADII_M)
    missing = required.difference(data.columns)
    if missing:
        raise ValueError(f"Input is missing columns: {sorted(missing)}")
    if data[list(required)].isna().any().any():
        raise ValueError("Coverage-audit inputs contain missing values.")

    data["year"] = data["ref_date"].dt.year
    args.output_dir.mkdir(parents=True, exist_ok=True)
    overall = pd.DataFrame([summarize_group(data)])
    by_year = grouped_summary(data, "year")
    by_label = grouped_summary(data, "label")
    by_fold = grouped_summary(data, "fold")
    overall.to_csv(args.output_dir / "coverage_overall.csv", index=False)
    by_year.to_csv(args.output_dir / "coverage_by_year.csv", index=False)
    by_label.to_csv(args.output_dir / "coverage_by_label.csv", index=False)
    by_fold.to_csv(args.output_dir / "coverage_by_fold.csv", index=False)
    plot_yearly_coverage(by_year, args.output_dir / "coverage_by_year.png")

    warnings = warning_messages(data, by_year, by_label)
    summary = {
        "created_at_utc": datetime.now(timezone.utc).isoformat(),
        "input": str(args.input.resolve()),
        "samples": len(data),
        "reference_year_min": int(data["year"].min()),
        "reference_year_max": int(data["year"].max()),
        "status": "review_required" if warnings else "no_automatic_warning",
        "warnings": warnings,
        "interpretation": (
            "This audit detects coverage imbalance; it cannot distinguish true feature "
            "absence from incomplete historical OSM mapping."
        ),
    }
    (args.output_dir / "coverage_audit_summary.json").write_text(
        json.dumps(summary, indent=2), encoding="utf-8"
    )
    print(overall.round(4).to_string(index=False))
    print(f"Audit status: {summary['status']}")
    for warning in warnings:
        print(f"WARNING: {warning}")
    print(f"Saved audit outputs to {args.output_dir}")


if __name__ == "__main__":
    main()
