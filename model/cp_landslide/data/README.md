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
