"""Download sanitized historical OSM road and waterway proxies from Ohsome v2.

Ohsome v2 requires a free API key in the OHSOME_API_KEY environment variable.
The source response includes contributor metadata that is unnecessary for this
research. This script keeps only element IDs, validity timestamps, tags and
geometry, then writes sanitized GeoParquet files plus provenance.
"""

from __future__ import annotations

import argparse
import hashlib
import io
import json
import os
import time
from datetime import datetime, timedelta, timezone
from pathlib import Path

import geopandas as gpd
import pandas as pd
import requests


API_URL = "https://api.heigit.org/ohsome-api/v2/extraction/features.parquet"
HEALTH_URL = "https://api.heigit.org/ohsome-api/v2/health"
DATASETS = {
    "roads": "geometry:line and highway=*",
    "drainage": "geometry:line and (waterway=* or man_made=drain)",
}
SAFE_COLUMNS = [
    "osm_type",
    "osm_id",
    "edit_timestamp",
    "valid_to_timestamp",
    "version",
    "minor_version",
    "tags",
    "geom_type",
    "geometry",
]


def parse_args() -> argparse.Namespace:
    root = Path(__file__).resolve().parents[1]
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--samples",
        type=Path,
        default=root / "data" / "processed" / "dataset_temporal_power_terrain.csv",
    )
    parser.add_argument(
        "--output-dir",
        type=Path,
        default=root / "data" / "raw" / "human_factors" / "osm_history",
    )
    parser.add_argument(
        "--bbox-padding-degrees",
        type=float,
        default=0.02,
        help="Padding around the sample extent (default approximately 2 km).",
    )
    parser.add_argument(
        "--tiles-per-axis",
        type=int,
        default=3,
        help="Split the bounding box into N x N resumable requests (default: 3).",
    )
    parser.add_argument("--max-retries", type=int, default=5)
    parser.add_argument(
        "--request-delay-seconds",
        type=float,
        default=4.2,
        help="Delay between API requests to respect the 15 requests/minute limit.",
    )
    return parser.parse_args()


def sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def request_extract(
    api_key: str, payload: dict, max_retries: int, request_delay_seconds: float
) -> gpd.GeoDataFrame:
    for attempt in range(1, max_retries + 1):
        try:
            response = requests.post(
                API_URL,
                json=payload,
                headers={
                    "Authorization": api_key,
                    "Accept": "application/vnd.apache.parquet",
                },
                timeout=(30, 600),
            )
            if response.status_code == 429:
                if attempt == max_retries:
                    raise RuntimeError(
                        "Ohsome rate limit remained active after automatic retries. "
                        "Wait one minute and rerun; completed tiles will be reused."
                    )
                retry_after = response.headers.get("retry-after", "")
                try:
                    wait_seconds = max(65.0, float(retry_after))
                except ValueError:
                    wait_seconds = 65.0
                print(
                    f"Ohsome rate limit reached (attempt {attempt}/{max_retries}); "
                    f"waiting {wait_seconds:.0f}s before retrying ..."
                )
                time.sleep(wait_seconds)
                continue
            raise_for_ohsome_error(response)
        except requests.exceptions.RequestException as exc:
            if attempt == max_retries:
                raise RuntimeError(
                    f"Ohsome connection failed after {max_retries} attempts. "
                    "Rerun the command; completed tiles will be reused."
                ) from exc
            wait_seconds = min(60, 2 ** attempt)
            print(
                f"Connection interrupted (attempt {attempt}/{max_retries}); "
                f"retrying in {wait_seconds}s ..."
            )
            time.sleep(wait_seconds)

        content = response.content
        is_parquet = (
            len(content) >= 8
            and content.startswith(b"PAR1")
            and content.endswith(b"PAR1")
        )
        if not is_parquet:
            details = describe_non_parquet_response(response)
            if attempt == max_retries:
                raise RuntimeError(
                    "Ohsome did not return a complete Parquet file after "
                    f"{max_retries} attempts. {details} Increase --tiles-per-axis "
                    "to make each response smaller, then rerun; completed tiles "
                    "will be reused."
                )
            wait_seconds = min(60, 2 ** attempt)
            print(
                f"Incomplete/non-Parquet response (attempt {attempt}/{max_retries}; "
                f"{details}); retrying in {wait_seconds}s ..."
            )
            time.sleep(wait_seconds)
            continue

        try:
            frame = gpd.read_parquet(io.BytesIO(content))
        except Exception as exc:
            raise RuntimeError(
                "Ohsome returned a complete Parquet container, but GeoPandas could "
                "not read its schema."
            ) from exc
        geometry_name = frame.geometry.name
        if geometry_name != "geometry":
            frame = frame.rename_geometry("geometry")
        missing = set(SAFE_COLUMNS).difference(frame.columns)
        if missing:
            raise RuntimeError(
                f"Ohsome response is missing expected columns: {sorted(missing)}"
            )
        if request_delay_seconds > 0:
            time.sleep(request_delay_seconds)
        return frame[SAFE_COLUMNS].copy()

    raise RuntimeError("Ohsome request did not return a usable response.")


def describe_non_parquet_response(response: requests.Response) -> str:
    """Return safe diagnostics without printing credentials or binary content."""
    content_type = response.headers.get("content-type", "unknown").split(";", 1)[0]
    details = [
        f"status={response.status_code}",
        f"content-type={content_type}",
        f"bytes={len(response.content):,}",
    ]
    if "json" in content_type.lower():
        try:
            body = response.json()
            message = body.get("detail", body.get("message", body)) if isinstance(body, dict) else body
            details.append(f"message={str(message)[:300].replace(chr(10), ' ')}")
        except (requests.exceptions.JSONDecodeError, ValueError):
            details.append("message=invalid JSON response")
    elif response.content.lstrip().startswith((b"<", b"{")):
        snippet = response.text[:300].replace("\n", " ").replace("\r", " ")
        details.append(f"message={snippet}")
    else:
        details.append(
            f"magic={response.content[:4].hex() or 'empty'}/"
            f"{response.content[-4:].hex() or 'empty'}"
        )
    return ", ".join(details)


def tiled_bboxes(bbox: list[float], tiles_per_axis: int) -> list[tuple[int, int, list[float]]]:
    if tiles_per_axis < 1:
        raise ValueError("--tiles-per-axis must be at least 1.")
    west, south, east, north = bbox
    longitude_step = (east - west) / tiles_per_axis
    latitude_step = (north - south) / tiles_per_axis
    return [
        (
            row,
            column,
            [
                west + column * longitude_step,
                south + row * latitude_step,
                west + (column + 1) * longitude_step,
                south + (row + 1) * latitude_step,
            ],
        )
        for row in range(tiles_per_axis)
        for column in range(tiles_per_axis)
    ]


def write_parquet_atomically(frame: gpd.GeoDataFrame, output: Path) -> None:
    temporary = output.with_name(output.stem + ".tmp.parquet")
    frame.to_parquet(temporary, index=False)
    temporary.replace(output)


def raise_for_ohsome_error(response: requests.Response) -> None:
    if response.status_code < 400:
        return
    message = response.text[:500].replace("\n", " ")
    if response.status_code == 401:
        raise RuntimeError(
            "Ohsome rejected the API key (401). Copy the active HeiGIT Standard API key "
            "from the account dashboard without quotes or a 'Bearer ' prefix."
        )
    if response.status_code == 403:
        raise RuntimeError(
            "Ohsome access is disabled for this key (403). In the HeiGIT account dashboard, "
            "create/activate a current Standard API key with Ohsome API access; an older "
            "openrouteservice-only key may not be authorized. Wait briefly after activation "
            "and retry. Gateway response: " + message
        )
    if response.status_code == 429:
        raise RuntimeError(
            "Ohsome quota or rate limit reached (429). Wait until the dashboard quota resets "
            "or request a higher research quota."
        )
    raise RuntimeError(f"Ohsome request failed ({response.status_code}): {message}")


def validate_api_access(api_key: str, max_retries: int) -> None:
    for attempt in range(1, max_retries + 1):
        try:
            response = requests.get(
                HEALTH_URL,
                headers={"Authorization": api_key},
                timeout=(15, 60),
            )
            raise_for_ohsome_error(response)
            return
        except requests.exceptions.RequestException:
            if attempt < max_retries:
                wait_seconds = min(30, 2 ** attempt)
                print(
                    f"Ohsome health check timed out ({attempt}/{max_retries}); "
                    f"retrying in {wait_seconds}s ..."
                )
                time.sleep(wait_seconds)
    print(
        "Warning: Ohsome health check remained unavailable. Continuing to the "
        "resumable extraction requests, which have independent retries."
    )


def main() -> None:
    args = parse_args()
    try:
        import pyarrow.parquet  # noqa: F401
    except ImportError as exc:
        raise RuntimeError(
            "PyArrow is required for Ohsome GeoParquet. Install the research data "
            "dependencies or run: python -m pip install 'pyarrow>=22,<27'"
        ) from exc
    api_key = os.environ.get("OHSOME_API_KEY", "").strip()
    if not api_key:
        raise RuntimeError(
            "Set OHSOME_API_KEY to a free Ohsome v2 API key. Never commit the key."
        )
    validate_api_access(api_key, args.max_retries)
    samples = pd.read_csv(args.samples, parse_dates=["ref_date"])
    required = {"meta_lon", "meta_lat", "ref_date"}
    missing = required.difference(samples.columns)
    if missing:
        raise ValueError(f"Sample file is missing columns: {sorted(missing)}")
    if samples[list(required)].isna().any().any():
        raise ValueError("Sample coordinates and reference dates must not be missing.")

    pad = args.bbox_padding_degrees
    bbox = [
        float(samples["meta_lon"].min() - pad),
        float(samples["meta_lat"].min() - pad),
        float(samples["meta_lon"].max() + pad),
        float(samples["meta_lat"].max() + pad),
    ]
    start = samples["ref_date"].min().date().isoformat()
    end = (samples["ref_date"].max().date() + timedelta(days=1)).isoformat()
    args.output_dir.mkdir(parents=True, exist_ok=True)
    parts_dir = args.output_dir / "parts"
    parts_dir.mkdir(parents=True, exist_ok=True)
    outputs = {}
    tiles = tiled_bboxes(bbox, args.tiles_per_axis)
    parts_configuration = {
        "bbox_wgs84": bbox,
        "time_start": start,
        "time_end_exclusive": end,
        "tiles_per_axis": args.tiles_per_axis,
        "filters": DATASETS,
    }
    parts_configuration_path = parts_dir / "configuration.json"
    if parts_configuration_path.is_file():
        existing_configuration = json.loads(
            parts_configuration_path.read_text(encoding="utf-8")
        )
        if existing_configuration != parts_configuration:
            existing_parts = list(parts_dir.glob("*.parquet"))
            if existing_parts:
                raise RuntimeError(
                    "Existing resumable parts use a different bbox, time range, filters, or "
                    "tile count. Move the parts directory aside before changing download "
                    "parameters."
                )
            parts_configuration_path.write_text(
                json.dumps(parts_configuration, indent=2), encoding="utf-8"
            )
    else:
        if any(parts_dir.glob("*.parquet")):
            raise RuntimeError(
                "The parts directory contains downloads without configuration.json. Move it "
                "aside and restart to avoid mixing incompatible tiles."
            )
        parts_configuration_path.write_text(
            json.dumps(parts_configuration, indent=2), encoding="utf-8"
        )

    for name, osm_filter in DATASETS.items():
        print(
            f"Downloading {name} history for {start} to {end} "
            f"in {len(tiles)} resumable tiles ..."
        )
        parts = []
        for tile_number, (row, column, tile_bbox) in enumerate(tiles, start=1):
            part_path = parts_dir / f"{name}_r{row}_c{column}.parquet"
            if part_path.is_file():
                print(f"[{tile_number}/{len(tiles)}] Reusing {part_path.name}")
                part = gpd.read_parquet(part_path)
            else:
                print(f"[{tile_number}/{len(tiles)}] Requesting tile row={row}, col={column}")
                payload = {
                    "aoi": tile_bbox,
                    "filter": osm_filter,
                    "time": {"start": start, "end": end},
                    "clip": True,
                }
                part = request_extract(
                    api_key,
                    payload,
                    args.max_retries,
                    args.request_delay_seconds,
                )
                write_parquet_atomically(part, part_path)
            parts.append(part)
        frame = gpd.GeoDataFrame(
            pd.concat(parts, ignore_index=True), geometry="geometry", crs="EPSG:4326"
        )
        output = args.output_dir / f"{name}_history_sanitized.parquet"
        write_parquet_atomically(frame, output)
        outputs[name] = {
            "file": output.name,
            "rows": len(frame),
            "sha256": sha256(output),
            "filter": osm_filter,
            "geometry_types": frame.geom_type.value_counts(dropna=False).to_dict(),
            "tiles": len(tiles),
        }
        print(f"Saved {len(frame):,} sanitized versions to {output}")

    provenance = {
        "created_at_utc": datetime.now(timezone.utc).isoformat(),
        "source": "Ohsome API v2 / OpenStreetMap full-history data",
        "api_url": API_URL,
        "attribution": "© OpenStreetMap contributors",
        "documentation": "https://docs.ohsome.org/ohsome-api/v2/",
        "license_note": "Observe OpenStreetMap ODbL attribution and share-alike requirements.",
        "sample_file": str(args.samples.resolve()),
        "sample_sha256": sha256(args.samples),
        "bbox_wgs84": bbox,
        "time_start": start,
        "time_end_exclusive": end,
        "tiles_per_axis": args.tiles_per_axis,
        "privacy": "Contributor names, user IDs and changeset IDs were discarded.",
        "temporal_warning": (
            "OSM edit time is not necessarily physical construction time. Historical coverage "
            "must be measured before these proxies are admitted to model training."
        ),
        "outputs": outputs,
    }
    (args.output_dir / "provenance.json").write_text(
        json.dumps(provenance, indent=2), encoding="utf-8"
    )


if __name__ == "__main__":
    main()
