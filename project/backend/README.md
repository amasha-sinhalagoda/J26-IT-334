# IDMERS Backend

FastAPI boundary for the runtime risk-assessment pipeline and offline model lifecycle.

The initial scaffold exposes health and API metadata endpoints. Add implementations behind the
existing domain directories instead of coupling routes directly to model or database code.

## Architectural responsibilities

- `ingestion`: loaders, validation, cleaning, feature engineering, and model-ready datasets.
- `services/components`: adapters for the four research components.
- `services/alerts`: risk aggregation, configured thresholds, and auditable alert decisions.
- `services/dissemination`: alert payloads and channel adapters.
- `repositories`: PostGIS, raster, model-registry, and audit persistence boundaries.
- `training`: offline dataset building, evaluation, and artifact publication coordination.
- `schemas`: stable contracts shared across routes and services.

Files in `data/imports` are source inputs, not frontend assets. Avoid committing confidential or
personally identifiable datasets.
