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

## Local database setup

Prerequisites: Python 3.13, Docker Desktop with Compose, and Git.

1. Copy `.env.example` to `.env` and replace all development passwords.
2. Start infrastructure with `docker compose up -d db redis`.
3. Apply the schema with `python -m alembic upgrade head`.
4. Start the API with `uvicorn app.main:app --reload`.

The first migration enables PostGIS and creates the initial spatial, assessment, prediction,
model-registry, alert, delivery, and append-only audit tables. Never use `Base.metadata.create_all`
for deployed environments; apply versioned Alembic migrations instead.

The Compose API mount expects the ignored landslide model artifacts at
`model/cp_landslide/artifacts/final_model/1.0.0`. Model files must be distributed separately and
verified against their manifest checksums.

## Landslide model API

- `GET /api/v1/landslide/model` returns the loaded model identity, feature order, and threshold.
- `POST /api/v1/landslide/predict` validates coordinates and all ten soil features, verifies the
  model package checksum on first load, and returns raw and calibrated probabilities.

The service rejects missing and unknown features. Inputs outside observed training ranges are
accepted with an explicit reliability warning. The returned threshold is a research-development
threshold and must not independently trigger evacuation or public alerts.
