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

### Historical OpenStreetMap proxies

Install the data-pipeline dependencies once:

```powershell
python -m pip install -r requirements-data.txt
```

Road and waterway proxies must use historical geometry rather than today's OSM snapshot. Register
for a free Ohsome API v2 key, place it only in the current shell, and run:

```powershell
$env:OHSOME_API_KEY="your-private-key"
python scripts/download_osm_human_factor_history.py
Remove-Item Env:OHSOME_API_KEY
```

The downloader requests the complete history covering the sample dates, removes contributor names,
user IDs and changeset IDs, and saves ignored sanitized GeoParquet files under
`data/raw/human_factors/osm_history/` with checksums and provenance. OSM edit dates do not prove
physical construction dates, so historical coverage must be audited before using the resulting
features for training.

The study area is split into resumable tiles because full-history responses can be large. If the
connection is interrupted, rerun the same command and completed tiles will be reused. For repeated
stream failures, use smaller requests:

```powershell
python scripts/download_osm_human_factor_history.py --tiles-per-axis 5
```

Do not change the tile count after partial completion unless the existing
`data/raw/human_factors/osm_history/parts/` directory is moved aside; different grids must not be
mixed in one output.

### Build temporal human-factor features

After both sanitized history files have downloaded, run:

```powershell
python scripts/build_temporal_human_factor_features.py
```

This produces `data/processed/human_factor_features.csv` and
`data/processed/dataset_temporal_power_terrain_human.csv`. For every sample it calculates road and
drainage distance, line length and density at 100 m, 250 m and 500 m using only geometry satisfying
`edit_timestamp <= ref_date < valid_to_timestamp`. The road-steep-slope and drainage-proximity
columns are exposure proxies; they are not observations of road cutting or blocked drainage and
must not be presented as causal evidence.

A shareable archive can contain the two sanitized GeoParquet files, their provenance, the derived
feature table and `docs/human_factor_dataset_sharing.md`. Do not include the private API key, tile
cache, or combined training table unless every underlying research dataset permits redistribution.

### Audit historical mapping coverage

Before admitting the proxies to model comparison, run:

```powershell
python scripts/audit_human_factor_coverage.py
```

The audit writes ignored tables, a plot and a machine-readable warning summary under
`artifacts/human_factor_coverage/`. Coverage differences by label, year and spatial fold must be
reviewed because a model can otherwise learn OSM mapping or sample-selection patterns instead of
landslide susceptibility.

### Compare and bootstrap human-factor models

Run the fixed-fold screening comparison and paired spatial-block bootstrap with:

```powershell
python scripts/compare_human_factor_models.py
python scripts/bootstrap_human_factor_improvement.py
```

The comparison includes soil, environmental, human-only diagnostic, soil-plus-human and
environmental-plus-human feature sets. These are candidate-screening results, not final deployment
estimates. Any selected algorithm and feature set must subsequently pass nested spatial validation.

Run the final nested validation, package model version 2.0.0, and verify grouped TreeSHAP with:

```powershell
python scripts/nested_human_factor_spatial_cv.py
python scripts/bootstrap_human_factor_improvement.py `
  --predictions artifacts/nested_human_factor_spatial_cv/nested_oof_predictions.csv `
  --output-dir artifacts/nested_human_factor_bootstrap `
  --reference environmental_lightgbm `
  --challenger environmental_human_lightgbm
python scripts/package_expanded_landslide_model.py
python scripts/explain_expanded_landslide_model.py
```

Model version 2.0.0 remains a research model. Its grouped TreeSHAP values describe model influence,
not physical causality, and deployment requires a backend feature service capable of reproducing
all 28 environmental and human-proxy inputs from an assessment location and reference time.
