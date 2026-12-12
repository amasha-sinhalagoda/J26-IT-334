"""Build leakage-safe road and drainage proxy features for landslide samples.

For each sample, only OSM geometry valid at the beginning of its reference date
is eligible. Distances and line densities are calculated in UTM zone 44N.
These are exposure proxies, not observations of road damage, road cuts, or
blocked drains.
"""

from __future__ import annotations

import argparse
import hashlib
import json
from datetime import datetime, timezone
from pathlib import Path

import geopandas as gpd
import numpy as np
import pandas as pd
from shapely.geometry import Point


UTM_CRS = "EPSG:32644"
BUFFERS_M = (100, 250, 500)
SEARCH_RADII_M = (500, 1_000, 5_000, 20_000, 100_000)


def parse_args() -> argparse.Namespace:
    root = Path(__file__).resolve().parents[1]
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--samples",
        type=Path,
        default=root / "data" / "processed" / "dataset_temporal_power_terrain.csv",
    )
    parser.add_argument(
        "--history-dir",
        type=Path,
        default=root / "data" / "raw" / "human_factors" / "osm_history",
    )
    parser.add_argument(
        "--output",
        type=Path,
        default=root
        / "data"
        / "processed"
        / "dataset_temporal_power_terrain_human.csv",
    )
    return parser.parse_args()


def sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def load_history(path: Path) -> gpd.GeoDataFrame:
    frame = gpd.read_parquet(path)
    required = {
        "osm_type",
        "osm_id",
        "edit_timestamp",
        "valid_to_timestamp",
        "geometry",
    }
    missing = required.difference(frame.columns)
    if missing:
        raise ValueError(f"{path.name} is missing columns: {sorted(missing)}")
    frame = frame.loc[frame.geometry.notna() & ~frame.geometry.is_empty].copy()
    frame["edit_timestamp"] = pd.to_datetime(frame["edit_timestamp"], utc=True)
    frame["valid_to_timestamp"] = pd.to_datetime(
        frame["valid_to_timestamp"], utc=True
    )
    # Remove exact duplicates introduced where tiled extracts touch. Distinct
    # clipped fragments of the same OSM element are intentionally retained.
    frame["_geometry_wkb"] = frame.geometry.to_wkb(hex=True)
    frame = frame.drop_duplicates(
        [
            "osm_type",
            "osm_id",
            "edit_timestamp",
            "valid_to_timestamp",
            "_geometry_wkb",
        ]
    ).drop(columns="_geometry_wkb")
    return frame.to_crs(UTM_CRS).reset_index(drop=True)


def active_candidates(
    history: gpd.GeoDataFrame,
    point: Point,
    timestamp: pd.Timestamp,
    radius_m: float,
) -> gpd.GeoDataFrame:
    indices = history.sindex.query(point.buffer(radius_m), predicate="intersects")
    candidates = history.iloc[indices]
    return candidates.loc[
        (candidates["edit_timestamp"] <= timestamp)
        & (timestamp < candidates["valid_to_timestamp"])
    ]


def features_for_source(
    history: gpd.GeoDataFrame,
    point: Point,
    timestamp: pd.Timestamp,
    prefix: str,
) -> dict[str, float | int]:
    within_max = active_candidates(history, point, timestamp, max(BUFFERS_M))
    result: dict[str, float | int] = {}
    for radius_m in BUFFERS_M:
        area_km2 = np.pi * (radius_m / 1_000) ** 2
        buffer = point.buffer(radius_m)
        candidates = within_max.loc[within_max.geometry.intersects(buffer)]
        length_m = float(candidates.geometry.intersection(buffer).length.sum())
        result[f"{prefix}_length_{radius_m}m_m"] = length_m
        result[f"{prefix}_density_{radius_m}m_km_per_km2"] = (
            length_m / 1_000 / area_km2
        )

    nearest = within_max
    for radius_m in SEARCH_RADII_M[1:]:
        if not nearest.empty:
            break
        nearest = active_candidates(history, point, timestamp, radius_m)
    result[f"{prefix}_nearest_m"] = (
        float(nearest.geometry.distance(point).min()) if not nearest.empty else np.nan
    )
    result[f"{prefix}_available"] = int(not nearest.empty)
    return result


def main() -> None:
    args = parse_args()
    samples = pd.read_csv(args.samples)
    required = {"sample_id", "meta_lon", "meta_lat", "ref_date", "slope_deg"}
    missing = required.difference(samples.columns)
    if missing:
        raise ValueError(f"Sample table is missing columns: {sorted(missing)}")
    if samples[list(required)].isna().any().any():
        raise ValueError("Required sample fields must not contain missing values.")

    reference_times = pd.to_datetime(samples["ref_date"], utc=True)
    sample_points = gpd.GeoSeries(
        [Point(lon, lat) for lon, lat in zip(samples.meta_lon, samples.meta_lat)],
        crs="EPSG:4326",
    ).to_crs(UTM_CRS)

    histories = {
        "road": load_history(args.history_dir / "roads_history_sanitized.parquet"),
        "drainage": load_history(
            args.history_dir / "drainage_history_sanitized.parquet"
        ),
    }
    print(
        "Loaded "
        + ", ".join(f"{name}={len(frame):,}" for name, frame in histories.items())
        + " sanitized historical geometries."
    )

    rows = []
    for position, (timestamp, point) in enumerate(
        zip(reference_times, sample_points), start=1
    ):
        row: dict[str, float | int] = {}
        for prefix, history in histories.items():
            row.update(features_for_source(history, point, timestamp, prefix))
        rows.append(row)
        if position % 100 == 0 or position == len(samples):
            print(f"Processed {position:,}/{len(samples):,} samples")

    features = pd.DataFrame(rows)
    features.insert(0, "sample_id", samples["sample_id"].to_numpy())
    # Explicit interactions support factor-group explanations while retaining
    # their observable inputs. They are proxies, not causal measurements.
    features["road_steep_slope_proxy"] = samples["slope_deg"].to_numpy() * np.exp(
        -features["road_nearest_m"].fillna(100_000).to_numpy() / 100.0
    )
    features["drainage_proximity_proxy"] = np.exp(
        -features["drainage_nearest_m"].fillna(100_000).to_numpy() / 100.0
    )

    if features["sample_id"].duplicated().any():
        raise ValueError("sample_id must be unique before joining generated features.")
    combined = samples.merge(features, on="sample_id", how="left", validate="one_to_one")
    args.output.parent.mkdir(parents=True, exist_ok=True)
    combined.to_csv(args.output, index=False)
    feature_output = args.output.with_name("human_factor_features.csv")
    features.to_csv(feature_output, index=False)

    provenance = {
        "created_at_utc": datetime.now(timezone.utc).isoformat(),
        "method": "Temporal OSM validity filtering and metric-buffer spatial features",
        "temporal_rule": "edit_timestamp <= ref_date 00:00 UTC < valid_to_timestamp",
        "projected_crs": UTM_CRS,
        "buffers_m": list(BUFFERS_M),
        "source_sample_file": str(args.samples.resolve()),
        "source_sample_sha256": sha256(args.samples),
        "source_history_provenance": str(
            (args.history_dir / "provenance.json").resolve()
        ),
        "rows": len(features),
        "feature_file": feature_output.name,
        "feature_sha256": sha256(feature_output),
        "combined_file": args.output.name,
        "combined_sha256": sha256(args.output),
        "interpretation_warning": (
            "Road and drainage features are OSM exposure proxies. They do not prove "
            "road cutting, physical construction dates, damage, or drain blockage, and "
            "must not be described as individual-level causal effects."
        ),
    }
    provenance_path = args.output.with_name("human_factor_feature_provenance.json")
    provenance_path.write_text(json.dumps(provenance, indent=2), encoding="utf-8")
    print(f"Saved {feature_output}")
    print(f"Saved {args.output}")
    print(f"Saved {provenance_path}")


if __name__ == "__main__":
    main()
