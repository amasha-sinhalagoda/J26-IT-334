"""Download Copernicus GLO-30 DEM tiles and add terrain features.

The script clips the public DEM tiles to the sample extent, reprojects the
surface model to EPSG:32644 (metres), derives slope and aspect, and samples the
three terrain values for every temporal observation.
"""

from __future__ import annotations

import argparse
import json
import math
from datetime import date
from pathlib import Path
from urllib.request import Request, urlopen

import numpy as np
import pandas as pd
import rasterio
from rasterio.merge import merge
from rasterio.transform import array_bounds
from rasterio.warp import Resampling, calculate_default_transform, reproject, transform


AWS_BASE = "https://copernicus-dem-30m.s3.amazonaws.com"
TARGET_CRS = "EPSG:32644"
TARGET_RESOLUTION_METRES = 30.0
BUFFER_DEGREES = 0.02
REQUIRED_COLUMNS = {"sample_id", "meta_lat", "meta_lon"}


def parse_args() -> argparse.Namespace:
    root = Path(__file__).resolve().parents[1]
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument(
        "--input",
        type=Path,
        default=root / "data" / "processed" / "dataset_temporal_power.csv",
    )
    parser.add_argument(
        "--output",
        type=Path,
        default=root / "data" / "processed" / "dataset_temporal_power_terrain.csv",
    )
    parser.add_argument("--dem-dir", type=Path, default=root / "data" / "raw" / "dem")
    parser.add_argument(
        "--terrain-dir",
        type=Path,
        default=root / "data" / "processed" / "terrain",
    )
    parser.add_argument("--force-download", action="store_true")
    return parser.parse_args()


def tile_name(latitude_degree: int, longitude_degree: int) -> str:
    northing = f"N{latitude_degree:02d}_00" if latitude_degree >= 0 else f"S{abs(latitude_degree):02d}_00"
    easting = f"E{longitude_degree:03d}_00" if longitude_degree >= 0 else f"W{abs(longitude_degree):03d}_00"
    return f"Copernicus_DSM_COG_10_{northing}_{easting}_DEM"


def required_tiles(data: pd.DataFrame) -> list[str]:
    return sorted(
        {
            tile_name(math.floor(latitude), math.floor(longitude))
            for latitude, longitude in data[["meta_lat", "meta_lon"]].itertuples(index=False, name=None)
        }
    )


def download_tile(name: str, directory: Path, force: bool) -> tuple[Path, str]:
    directory.mkdir(parents=True, exist_ok=True)
    path = directory / f"{name}.tif"
    url = f"{AWS_BASE}/{name}/{name}.tif"
    if path.exists() and path.stat().st_size > 0 and not force:
        return path, url

    temporary = path.with_suffix(".tif.part")
    request = Request(url, headers={"User-Agent": "IDMERS-research/1.0"})
    try:
        with urlopen(request, timeout=180) as response, temporary.open("wb") as output:
            while chunk := response.read(1024 * 1024):
                output.write(chunk)
        temporary.replace(path)
    finally:
        if temporary.exists():
            temporary.unlink()
    return path, url


def build_projected_dem(
    paths: list[Path],
    bounds_wgs84: tuple[float, float, float, float],
) -> tuple[np.ndarray, rasterio.Affine, dict[str, object]]:
    sources = [rasterio.open(path) for path in paths]
    try:
        merged, merged_transform = merge(
            sources,
            bounds=bounds_wgs84,
            nodata=np.nan,
            dtype="float32",
            resampling=Resampling.bilinear,
        )
        source_dem = merged[0]
        source_height, source_width = source_dem.shape
        left, bottom, right, top = array_bounds(source_height, source_width, merged_transform)
        target_transform, target_width, target_height = calculate_default_transform(
            "EPSG:4326",
            TARGET_CRS,
            source_width,
            source_height,
            left,
            bottom,
            right,
            top,
            resolution=TARGET_RESOLUTION_METRES,
        )
        target_dem = np.full((target_height, target_width), np.nan, dtype="float32")
        reproject(
            source=source_dem,
            destination=target_dem,
            src_transform=merged_transform,
            src_crs="EPSG:4326",
            src_nodata=np.nan,
            dst_transform=target_transform,
            dst_crs=TARGET_CRS,
            dst_nodata=np.nan,
            resampling=Resampling.bilinear,
        )
    finally:
        for source in sources:
            source.close()

    metadata = {
        "source_crs": "EPSG:4326",
        "target_crs": TARGET_CRS,
        "target_resolution_metres": TARGET_RESOLUTION_METRES,
        "width": target_width,
        "height": target_height,
        "bounds_wgs84": list(bounds_wgs84),
    }
    return target_dem, target_transform, metadata


def derive_slope_aspect(dem: np.ndarray, resolution: float) -> tuple[np.ndarray, np.ndarray]:
    dz_south, dz_east = np.gradient(dem.astype("float64"), resolution, resolution)
    slope = np.degrees(np.arctan(np.hypot(dz_east, dz_south))).astype("float32")

    # Direction of steepest descent, clockwise from geographic north.
    aspect = np.degrees(np.arctan2(-dz_east, dz_south))
    aspect = np.mod(aspect + 360.0, 360.0).astype("float32")
    # Aspect is mathematically undefined for flat terrain. Zero is a storage
    # placeholder; downstream terrain_flat and circular encodings preserve that fact.
    aspect[slope < 0.01] = 0.0
    return slope, aspect


def write_raster(path: Path, data: np.ndarray, transform: rasterio.Affine) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with rasterio.open(
        path,
        "w",
        driver="GTiff",
        height=data.shape[0],
        width=data.shape[1],
        count=1,
        dtype="float32",
        crs=TARGET_CRS,
        transform=transform,
        nodata=np.nan,
        compress="deflate",
        tiled=True,
    ) as destination:
        destination.write(data.astype("float32"), 1)


def sample_array(
    data: np.ndarray,
    transform: rasterio.Affine,
    xs: np.ndarray,
    ys: np.ndarray,
) -> np.ndarray:
    inverse = ~transform
    columns, rows = inverse * (xs, ys)
    rows = np.floor(rows).astype(int)
    columns = np.floor(columns).astype(int)
    valid = (rows >= 0) & (rows < data.shape[0]) & (columns >= 0) & (columns < data.shape[1])
    result = np.full(len(xs), np.nan, dtype="float64")
    result[valid] = data[rows[valid], columns[valid]]
    return result


def main() -> None:
    args = parse_args()
    data = pd.read_csv(args.input)
    missing = REQUIRED_COLUMNS.difference(data.columns)
    if missing:
        raise ValueError(f"Input is missing required columns: {sorted(missing)}")
    if data[list(REQUIRED_COLUMNS)].isna().any().any():
        raise ValueError("Required input columns contain missing values.")

    names = required_tiles(data)
    downloaded = [download_tile(name, args.dem_dir, args.force_download) for name in names]
    paths = [item[0] for item in downloaded]
    urls = [item[1] for item in downloaded]
    print(f"Samples: {len(data)} | DEM tiles: {len(paths)}")
    for path in paths:
        print(f"DEM: {path.name} ({path.stat().st_size / 1024 / 1024:.1f} MiB)")

    bounds = (
        float(data["meta_lon"].min() - BUFFER_DEGREES),
        float(data["meta_lat"].min() - BUFFER_DEGREES),
        float(data["meta_lon"].max() + BUFFER_DEGREES),
        float(data["meta_lat"].max() + BUFFER_DEGREES),
    )
    dem, dem_transform, metadata = build_projected_dem(paths, bounds)
    slope, aspect = derive_slope_aspect(dem, TARGET_RESOLUTION_METRES)

    xs, ys = transform(
        "EPSG:4326",
        TARGET_CRS,
        data["meta_lon"].to_numpy().tolist(),
        data["meta_lat"].to_numpy().tolist(),
    )
    data["elevation_m"] = sample_array(dem, dem_transform, np.asarray(xs), np.asarray(ys))
    data["slope_deg"] = sample_array(slope, dem_transform, np.asarray(xs), np.asarray(ys))
    data["aspect_deg"] = sample_array(aspect, dem_transform, np.asarray(xs), np.asarray(ys))
    data["terrain_flat"] = (data["slope_deg"] < 0.01).astype("int8")
    aspect_radians = np.radians(data["aspect_deg"])
    data["aspect_sin"] = np.where(data["terrain_flat"].eq(1), 0.0, np.sin(aspect_radians))
    data["aspect_cos"] = np.where(data["terrain_flat"].eq(1), 0.0, np.cos(aspect_radians))

    terrain_columns = [
        "elevation_m",
        "slope_deg",
        "aspect_deg",
        "terrain_flat",
        "aspect_sin",
        "aspect_cos",
    ]
    missing_rows = int(data[terrain_columns].isna().any(axis=1).sum())
    if missing_rows:
        raise ValueError(f"Terrain sampling produced missing values in {missing_rows} rows.")
    if not data["slope_deg"].between(0, 90).all():
        raise ValueError("Slope values fall outside 0-90 degrees.")
    if not data["aspect_deg"].between(0, 360, inclusive="left").all():
        raise ValueError("Aspect values fall outside 0-360 degrees.")

    args.terrain_dir.mkdir(parents=True, exist_ok=True)
    write_raster(args.terrain_dir / "copernicus_dem_utm44n_30m.tif", dem, dem_transform)
    write_raster(args.terrain_dir / "slope_deg_utm44n_30m.tif", slope, dem_transform)
    write_raster(args.terrain_dir / "aspect_deg_utm44n_30m.tif", aspect, dem_transform)

    metadata.update(
        {
            "dataset": "Copernicus DEM GLO-30 Public, 2021 release",
            "data_model": "Digital Surface Model",
            "accessed_on": date.today().isoformat(),
            "source_urls": urls,
            "derived_features": terrain_columns,
        }
    )
    (args.terrain_dir / "terrain_provenance.json").write_text(
        json.dumps(metadata, indent=2), encoding="utf-8"
    )
    args.output.parent.mkdir(parents=True, exist_ok=True)
    data.to_csv(args.output, index=False)
    print(f"Wrote {len(data)} rows and {len(data.columns)} columns to {args.output}")


if __name__ == "__main__":
    main()
