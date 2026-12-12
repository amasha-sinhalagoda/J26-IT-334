# Landslide Data

Actual datasets are intentionally excluded from Git by `../.gitignore`. Team members must obtain
restricted research inputs through the approved project data-sharing channel.

## Local inputs

Place these files in this directory:

```text
data/
├── dataset_stageB.csv
├── nuwara_eliya_landslide_data.xlsx
└── raw/
    └── soil/                  # Extracted soil-property GeoTIFFs
```

`dataset_stageB.csv` is the temporal sample table. The workbook is the incident inventory and
provenance source. The soil rasters contain nine properties at five depth intervals.

## Build rainfall features

From `model/cp_landslide` run:

```powershell
python scripts/build_power_rainfall_features.py
```

The script downloads corrected daily precipitation from the NASA POWER Daily API, caches each
response in `data/cache/nasa_power`, and writes:

```text
data/processed/dataset_temporal_power.csv
```

Rainfall windows end one day before `ref_date` to prevent future information from entering a
24-hour forecast. The source is a coarse meteorological grid and must not be described as a
village-scale rainfall measurement.

## Build terrain features

After building rainfall, run:

```powershell
python scripts/build_copernicus_terrain_features.py
```

The script downloads the required Copernicus GLO-30 Public tiles from the AWS Open Data
Registry, clips them to the study extent, and reprojects the surface model to UTM zone 44N at
30 m before calculating slope and aspect. The table also contains `aspect_sin`, `aspect_cos`,
and `terrain_flat`; model training should use these circular encodings instead of raw
`aspect_deg`. It writes:

```text
data/processed/dataset_temporal_power_terrain.csv
data/processed/terrain/copernicus_dem_utm44n_30m.tif
data/processed/terrain/slope_deg_utm44n_30m.tif
data/processed/terrain/aspect_deg_utm44n_30m.tif
data/processed/terrain/terrain_provenance.json
```

Copernicus GLO-30 is a digital surface model, so elevation may include vegetation and built
structures rather than representing bare-earth terrain everywhere.

## Feature 3 human-factor data gap

The current repository does not contain prediction-time road-cut, historical deforestation, or
drainage-blockage datasets. Incident fields such as `failure_group`, `Inc_Type`, `Cause`, damage,
and inspection risk must not be used as model inputs because they are outcomes or post-event
observations. See `docs/landslide_feature3_xai_plan.md` for the required datasets, leakage controls,
validation design, and individual-attribution implementation plan.
