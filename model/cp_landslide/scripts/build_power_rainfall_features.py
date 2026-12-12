"""Build leakage-safe rainfall features for the temporal landslide dataset.

NASA POWER daily precipitation is requested once per approximate 0.5-degree grid
cell and cached locally. Every feature window ends on the day before ``ref_date``;
therefore a prediction for a reference date never reads rainfall from that date or
from the future.
"""

from __future__ import annotations

import argparse
import json
import time
from pathlib import Path
from typing import Any
from urllib.parse import urlencode
from urllib.request import Request, urlopen

import numpy as np
import pandas as pd


POWER_URL = "https://power.larc.nasa.gov/api/temporal/daily/point"
POWER_PARAMETER = "PRECTOTCORR"
WINDOWS = (1, 3, 7, 14, 30)
REQUIRED_COLUMNS = {"sample_id", "ref_date", "meta_lat", "meta_lon", "label", "fold", "block_id"}


def parse_args() -> argparse.Namespace:
    component_root = Path(__file__).resolve().parents[1]
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--input",
        type=Path,
        default=component_root / "data" / "dataset_stageB.csv",
        help="Temporal sample CSV containing ref_date and coordinates.",
    )
    parser.add_argument(
        "--output",
        type=Path,
        default=component_root / "data" / "processed" / "dataset_temporal_power.csv",
        help="Output CSV with NASA POWER rainfall features.",
    )
    parser.add_argument(
        "--cache-dir",
        type=Path,
        default=component_root / "data" / "cache" / "nasa_power",
        help="Directory for reusable NASA POWER JSON responses.",
    )
    parser.add_argument("--force", action="store_true", help="Refresh cached API responses.")
    return parser.parse_args()


def snap_to_power_grid(value: float) -> float:
    """Return the nearest half-degree coordinate used for request de-duplication."""
    return round(value * 2) / 2


def cache_name(latitude: float, longitude: float, start: str, end: str) -> str:
    return f"power_lat{latitude:+06.2f}_lon{longitude:+07.2f}_{start}_{end}.json"


def request_power(
    latitude: float,
    longitude: float,
    start: str,
    end: str,
    cache_path: Path,
    force: bool,
) -> dict[str, Any]:
    if cache_path.exists() and not force:
        return json.loads(cache_path.read_text(encoding="utf-8"))

    params = {
        "parameters": POWER_PARAMETER,
        "community": "AG",
        "longitude": longitude,
        "latitude": latitude,
        "start": start,
        "end": end,
        "format": "JSON",
        "time-standard": "LST",
    }
    request = Request(f"{POWER_URL}?{urlencode(params)}", headers={"User-Agent": "IDMERS-research/1.0"})

    last_error: Exception | None = None
    for attempt in range(1, 4):
        try:
            with urlopen(request, timeout=120) as response:
                payload = json.load(response)
            cache_path.parent.mkdir(parents=True, exist_ok=True)
            cache_path.write_text(json.dumps(payload), encoding="utf-8")
            return payload
        except Exception as error:  # network failures need bounded retry
            last_error = error
            if attempt < 3:
                time.sleep(2**attempt)

    raise RuntimeError(f"NASA POWER request failed after 3 attempts: {last_error}")


def payload_to_series(payload: dict[str, Any]) -> pd.Series:
    try:
        values = payload["properties"]["parameter"][POWER_PARAMETER]
    except KeyError as error:
        messages = payload.get("messages", [])
        raise ValueError(f"POWER response does not contain {POWER_PARAMETER}: {messages}") from error

    series = pd.Series(values, dtype="float64")
    series.index = pd.to_datetime(series.index, format="%Y%m%d", errors="raise")
    series = series.sort_index().replace(-999.0, np.nan)
    return series


def rainfall_features(series: pd.Series, reference_date: pd.Timestamp) -> dict[str, float]:
    cutoff = reference_date.normalize() - pd.Timedelta(days=1)
    result: dict[str, float] = {}

    for window in WINDOWS:
        expected_index = pd.date_range(end=cutoff, periods=window, freq="D")
        values = series.reindex(expected_index)
        if values.isna().any():
            result[f"rain_{window}d_mm"] = np.nan
        else:
            result[f"rain_{window}d_mm"] = float(values.sum())

    seven_day_index = pd.date_range(end=cutoff, periods=7, freq="D")
    seven_day = series.reindex(seven_day_index)
    if seven_day.isna().any():
        result["max_daily_rain_7d_mm"] = np.nan
        result["rainfall_days_7d"] = np.nan
    else:
        result["max_daily_rain_7d_mm"] = float(seven_day.max())
        result["rainfall_days_7d"] = int((seven_day > 0).sum())

    return result


def validate_input(data: pd.DataFrame) -> pd.DataFrame:
    missing_columns = REQUIRED_COLUMNS.difference(data.columns)
    if missing_columns:
        raise ValueError(f"Input is missing required columns: {sorted(missing_columns)}")

    result = data.copy()
    result["ref_date"] = pd.to_datetime(result["ref_date"], errors="raise")
    if result[list(REQUIRED_COLUMNS)].isna().any().any():
        raise ValueError("Required input columns contain missing values.")
    if not result["meta_lat"].between(-90, 90).all() or not result["meta_lon"].between(-180, 180).all():
        raise ValueError("Input contains invalid coordinates.")
    if result.duplicated(["sample_id"]).any():
        raise ValueError("sample_id must be unique.")
    return result


def main() -> None:
    args = parse_args()
    data = validate_input(pd.read_csv(args.input))
    data["power_lat"] = data["meta_lat"].map(snap_to_power_grid)
    data["power_lon"] = data["meta_lon"].map(snap_to_power_grid)

    request_start = (data["ref_date"].min() - pd.Timedelta(days=30)).strftime("%Y%m%d")
    request_end = (data["ref_date"].max() - pd.Timedelta(days=1)).strftime("%Y%m%d")
    cell_series: dict[tuple[float, float], pd.Series] = {}

    cells = sorted(data[["power_lat", "power_lon"]].drop_duplicates().itertuples(index=False, name=None))
    print(f"Samples: {len(data)} | POWER cells: {len(cells)} | Period: {request_start}-{request_end}")

    for index, (latitude, longitude) in enumerate(cells, start=1):
        path = args.cache_dir / cache_name(latitude, longitude, request_start, request_end)
        was_cached = path.exists() and not args.force
        payload = request_power(latitude, longitude, request_start, request_end, path, args.force)
        cell_series[(latitude, longitude)] = payload_to_series(payload)
        print(f"[{index}/{len(cells)}] ({latitude:.2f}, {longitude:.2f}) {'cache' if was_cached else 'download'}")
        if not was_cached and index < len(cells):
            time.sleep(1)

    feature_rows = []
    for row in data.itertuples(index=False):
        series = cell_series[(row.power_lat, row.power_lon)]
        feature_rows.append(rainfall_features(series, row.ref_date))

    features = pd.DataFrame(feature_rows, index=data.index)
    old_rain_columns = [column for column in data if column.startswith("rain_norwood_")]
    data = data.drop(columns=old_rain_columns + ["rain_available"], errors="ignore")
    result = pd.concat([data, features], axis=1)
    result["rainfall_source"] = "NASA_POWER_PRECTOTCORR"
    result["rainfall_time_standard"] = "LST"
    result["rainfall_cutoff"] = "ref_date_minus_1_day"

    feature_columns = list(features.columns)
    missing_rows = int(result[feature_columns].isna().any(axis=1).sum())
    if missing_rows:
        raise ValueError(f"Generated rainfall features contain missing values in {missing_rows} rows.")

    args.output.parent.mkdir(parents=True, exist_ok=True)
    result.to_csv(args.output, index=False, date_format="%Y-%m-%d")
    print(f"Wrote {len(result)} rows and {len(result.columns)} columns to {args.output}")


if __name__ == "__main__":
    main()
