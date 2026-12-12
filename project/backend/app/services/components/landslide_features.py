from __future__ import annotations

import json
import math
from datetime import date, timedelta
from functools import cached_property, lru_cache
from pathlib import Path
from typing import Any

import geopandas as gpd
import httpx
import numpy as np
import pandas as pd
import rasterio
from pyproj import Transformer
from shapely.geometry import Point

from app.schemas.landslide import ExpandedLandslideFeatures
from app.core.config import settings


POWER_URL = "https://power.larc.nasa.gov/api/temporal/daily/point"
POWER_PARAMETER = "PRECTOTCORR"
UTM_CRS = "EPSG:32644"
SOIL_GROUPS = {
    "clay": "Clay content",
    "sand": "Sand content",
    "silt": "Silt content",
    "oc": "Organic carbon content",
    "ph": "pH",
    "bd": "Bulk density",
    "cec": "Cation exchange capacity",
    "dul": "Volumetric moisture content-Drainage upper limit",
    "wp": "Volumetric moisture content-Wilting point",
}
DEPTH_WEIGHTS = np.asarray([5.0, 10.0, 15.0]) / 30.0


class FeatureEngineeringError(RuntimeError):
    """Raised when prediction-time features cannot be reproduced safely."""


def _sample_raster(path: Path, longitude: float, latitude: float) -> float:
    if not path.is_file():
        raise FeatureEngineeringError(f"Required raster is missing: {path}")
    with rasterio.open(path) as dataset:
        if dataset.crs is None:
            raise FeatureEngineeringError(f"Raster has no CRS: {path}")
        if str(dataset.crs) == "EPSG:4326":
            x, y = longitude, latitude
        else:
            transformer = Transformer.from_crs("EPSG:4326", dataset.crs, always_xy=True)
            x, y = transformer.transform(longitude, latitude)
        value = float(next(dataset.sample([(x, y)]))[0])
        if dataset.nodata is not None and np.isclose(value, dataset.nodata):
            value = np.nan
    if not np.isfinite(value):
        raise FeatureEngineeringError(f"Location falls outside usable raster coverage: {path.name}")
    return value


class LandslideFeatureProvider:
    def __init__(self, data_root: Path, power_timeout_seconds: float = 120.0) -> None:
        self.data_root = data_root.resolve()
        self.power_timeout_seconds = power_timeout_seconds
        if not self.data_root.is_dir():
            raise FeatureEngineeringError(f"Feature data directory is missing: {self.data_root}")

    @cached_property
    def soil_paths(self) -> dict[str, list[Path]]:
        root = self.data_root / "raw" / "soil"
        result: dict[str, list[Path]] = {}
        for key, directory in SOIL_GROUPS.items():
            paths = []
            for layer in range(1, 6):
                matches = list((root / directory).glob(f"*Layer_{layer}*/*.tif"))
                if len(matches) != 1:
                    raise FeatureEngineeringError(
                        f"Expected one {key} raster for layer {layer}, found {len(matches)}."
                    )
                paths.append(matches[0])
            result[key] = paths
        return result

    def soil_features(self, longitude: float, latitude: float) -> dict[str, float]:
        values = {
            key: np.asarray(
                [_sample_raster(path, longitude, latitude) for path in paths],
                dtype="float64",
            )
            for key, paths in self.soil_paths.items()
        }
        surface = {key: float(np.dot(layer_values[:3], DEPTH_WEIGHTS)) for key, layer_values in values.items()}
        return {
            "soil_clay_0_30": surface["clay"],
            "soil_sand_0_30": surface["sand"],
            "soil_silt_0_30": surface["silt"],
            "soil_oc_0_30": surface["oc"],
            "soil_ph_0_30": surface["ph"],
            "soil_bd_0_30": surface["bd"],
            "soil_awc_0_30": surface["dul"] - surface["wp"],
            "soil_clay_gradient": float(values["clay"][4] - values["clay"][0]),
            "soil_cec_0_30": surface["cec"],
            "soil_clay_60_100": float(values["clay"][4]),
        }

    def terrain_features(self, longitude: float, latitude: float) -> dict[str, float]:
        root = self.data_root / "processed" / "terrain"
        elevation = _sample_raster(root / "copernicus_dem_utm44n_30m.tif", longitude, latitude)
        slope = _sample_raster(root / "slope_deg_utm44n_30m.tif", longitude, latitude)
        aspect = _sample_raster(root / "aspect_deg_utm44n_30m.tif", longitude, latitude)
        flat = float(slope < 0.01)
        radians = math.radians(aspect)
        return {
            "elevation_m": elevation,
            "slope_deg": slope,
            "terrain_flat": flat,
            "aspect_sin": 0.0 if flat else math.sin(radians),
            "aspect_cos": 0.0 if flat else math.cos(radians),
        }

    @staticmethod
    def _power_grid(value: float) -> float:
        return round(value * 2) / 2

    @staticmethod
    def _power_series(payload: dict[str, Any]) -> pd.Series:
        try:
            raw = payload["properties"]["parameter"][POWER_PARAMETER]
        except KeyError as exc:
            raise FeatureEngineeringError("NASA POWER response lacks precipitation data.") from exc
        series = pd.Series(raw, dtype="float64")
        series.index = pd.to_datetime(series.index, format="%Y%m%d", errors="raise")
        return series.sort_index().replace(-999.0, np.nan)

    def _cached_power_series(
        self, latitude: float, longitude: float, start: date, end: date
    ) -> pd.Series | None:
        cache = self.data_root / "cache" / "nasa_power"
        prefix = f"power_lat{latitude:+06.2f}_lon{longitude:+07.2f}_"
        for path in cache.glob(prefix + "*.json"):
            series = self._power_series(json.loads(path.read_text(encoding="utf-8")))
            if series.index.min().date() <= start and series.index.max().date() >= end:
                return series
        return None

    def rainfall_features(
        self, longitude: float, latitude: float, assessment_date: date
    ) -> tuple[dict[str, float], str]:
        cutoff = assessment_date - timedelta(days=1)
        start = cutoff - timedelta(days=29)
        power_lat = self._power_grid(latitude)
        power_lon = self._power_grid(longitude)
        series = self._cached_power_series(power_lat, power_lon, start, cutoff)
        source = "NASA POWER cached daily precipitation"
        if series is None:
            params = {
                "parameters": POWER_PARAMETER,
                "community": "AG",
                "longitude": power_lon,
                "latitude": power_lat,
                "start": start.strftime("%Y%m%d"),
                "end": cutoff.strftime("%Y%m%d"),
                "format": "JSON",
                "time-standard": "LST",
            }
            try:
                response = httpx.get(POWER_URL, params=params, timeout=self.power_timeout_seconds)
                response.raise_for_status()
                series = self._power_series(response.json())
            except (httpx.HTTPError, ValueError, json.JSONDecodeError) as exc:
                raise FeatureEngineeringError("NASA POWER rainfall retrieval failed.") from exc
            source = "NASA POWER live daily precipitation"
        result: dict[str, float] = {}
        for window in (1, 3, 7, 14, 30):
            index = pd.date_range(end=pd.Timestamp(cutoff), periods=window, freq="D")
            values = series.reindex(index)
            if values.isna().any():
                raise FeatureEngineeringError(f"Rainfall window {window}d is incomplete.")
            result[f"rain_{window}d_mm"] = float(values.sum())
        seven = series.reindex(pd.date_range(end=pd.Timestamp(cutoff), periods=7, freq="D"))
        result["max_daily_rain_7d_mm"] = float(seven.max())
        result["rainfall_days_7d"] = float((seven > 0).sum())
        return result, source

    @cached_property
    def human_history(self) -> tuple[dict[str, gpd.GeoDataFrame], dict[str, Any]]:
        root = self.data_root / "raw" / "human_factors" / "osm_history"
        provenance = json.loads((root / "provenance.json").read_text(encoding="utf-8"))
        histories = {}
        for name in ("roads", "drainage"):
            frame = gpd.read_parquet(root / f"{name}_history_sanitized.parquet")
            frame["edit_timestamp"] = pd.to_datetime(frame["edit_timestamp"], utc=True)
            frame["valid_to_timestamp"] = pd.to_datetime(frame["valid_to_timestamp"], utc=True)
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
            histories[name] = frame.to_crs(UTM_CRS).reset_index(drop=True)
        return histories, provenance

    @staticmethod
    def _human_source_features(
        history: gpd.GeoDataFrame, point: Point, timestamp: pd.Timestamp, prefix: str
    ) -> dict[str, float]:
        indices = history.sindex.query(point.buffer(500), predicate="intersects")
        candidates = history.iloc[indices]
        active = candidates.loc[
            (candidates["edit_timestamp"] <= timestamp)
            & (timestamp < candidates["valid_to_timestamp"])
        ]
        result: dict[str, float] = {}
        for radius in (250, 500):
            buffer = point.buffer(radius)
            nearby = active.loc[active.geometry.intersects(buffer)]
            length_m = float(nearby.geometry.intersection(buffer).length.sum())
            area_km2 = np.pi * (radius / 1000) ** 2
            result[f"{prefix}_density_{radius}m_km_per_km2"] = length_m / 1000 / area_km2
        nearest = active
        for radius in (1_000, 5_000, 20_000, 100_000):
            if not nearest.empty:
                break
            indices = history.sindex.query(point.buffer(radius), predicate="intersects")
            candidates = history.iloc[indices]
            nearest = candidates.loc[
                (candidates["edit_timestamp"] <= timestamp)
                & (timestamp < candidates["valid_to_timestamp"])
            ]
        if nearest.empty:
            raise FeatureEngineeringError(f"No temporally valid {prefix} geometry found.")
        result[f"{prefix}_nearest_m"] = float(nearest.geometry.distance(point).min())
        return result

    def human_features(
        self, longitude: float, latitude: float, assessment_date: date
    ) -> tuple[dict[str, float], list[str]]:
        histories, provenance = self.human_history
        start = date.fromisoformat(provenance["time_start"])
        end_exclusive = date.fromisoformat(provenance["time_end_exclusive"])
        if not start <= assessment_date < end_exclusive:
            raise FeatureEngineeringError(
                f"Assessment date must be within OSM history coverage {start} to "
                f"{end_exclusive - timedelta(days=1)}. Refresh the history dataset for newer dates."
            )
        point = gpd.GeoSeries([Point(longitude, latitude)], crs="EPSG:4326").to_crs(UTM_CRS).iloc[0]
        timestamp = pd.Timestamp(assessment_date, tz="UTC")
        result = {}
        result.update(self._human_source_features(histories["roads"], point, timestamp, "road"))
        result.update(
            self._human_source_features(histories["drainage"], point, timestamp, "drainage")
        )
        warning = (
            "OSM edit time is not necessarily physical construction time; road and drainage "
            "values are mapping-based exposure proxies."
        )
        return result, [warning]

    def build(
        self, latitude: float, longitude: float, assessment_date: date
    ) -> tuple[ExpandedLandslideFeatures, dict[str, str], list[str]]:
        rainfall, rainfall_source = self.rainfall_features(
            longitude, latitude, assessment_date
        )
        human, warnings = self.human_features(longitude, latitude, assessment_date)
        values = {
            **self.soil_features(longitude, latitude),
            **self.terrain_features(longitude, latitude),
            **rainfall,
            **human,
        }
        sources = {
            "soil": "Local interpolated soil-property rasters",
            "terrain": "Copernicus GLO-30 derived rasters",
            "rainfall": rainfall_source,
            "roads_and_drainage": "Ohsome historical OpenStreetMap extracts",
        }
        return ExpandedLandslideFeatures(**values), sources, warnings


@lru_cache(maxsize=1)
def get_landslide_feature_provider() -> LandslideFeatureProvider:
    return LandslideFeatureProvider(
        settings.feature_data_path,
        power_timeout_seconds=settings.nasa_power_timeout_seconds,
    )
