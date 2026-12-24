# Landslide human-factor dataset sharing notes

This package contains sanitized historical OpenStreetMap road and drainage
extracts for the project study area, plus the derived temporal feature table.

## Contents

- `roads_history_sanitized.parquet`: historical road geometry versions.
- `drainage_history_sanitized.parquet`: historical waterway/drain geometry versions.
- `osm_history_provenance.json`: source, query, date range, hashes and filters.
- `human_factor_features.csv`: one leakage-safe feature row per project `sample_id`.
- `human_factor_feature_provenance.json`: feature method and output hashes.

The combined soil/rainfall/terrain training table is intentionally excluded
because it is derived from separate research inputs with their own sharing
conditions. A collaborator can join `human_factor_features.csv` to the project's
sample table using `sample_id`.

## Interpretation

Road and drainage variables are exposure proxies. They do not demonstrate that
a road was physically constructed on its OSM edit date, that a slope was cut,
that a road was damaged, or that a drain was blocked. The derived features use
only geometry whose OSM validity interval includes the sample reference date.

## Attribution and licence

Contains information from OpenStreetMap, which is made available under the Open
Database License (ODbL): https://www.openstreetmap.org/copyright

Use the attribution `© OpenStreetMap contributors` in reports, maps and systems.
Recipients are responsible for complying with the ODbL, including applicable
share-alike requirements for adapted databases.

Contributor names, user IDs and changeset IDs were removed by the acquisition
pipeline. No API key is included in this package.
