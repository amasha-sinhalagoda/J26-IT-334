# IDMERS Backend

FastAPI boundary for the runtime risk-assessment pipeline and offline model lifecycle.

## Team quick start with Docker

Docker is the recommended team environment. Members do **not** need to install PostgreSQL,
PostGIS, Redis, or a local Python environment when they use this workflow.

### Prerequisites

Install and start:

- Git
- Docker Desktop with Docker Compose

Verify the installation in a new terminal:

```powershell
docker --version
docker compose version
```

### First-time setup

1. Clone the repository and enter the backend directory:

   ```powershell
   git clone <repository-url>
   cd J26-IT-334/project/backend
   ```

2. Create the local environment file:

   ```powershell
   Copy-Item .env.example .env
   ```

   On Command Prompt, use `copy .env.example .env`. Change `POSTGRES_PASSWORD` and update the
   password inside `IDMERS_DATABASE_URL` to the same value. Never commit `.env`.

3. Obtain the landslide model package from the project model release/shared storage. The package
   is intentionally ignored by Git. Copy the complete version directory to:

   ```text
   model/cp_landslide/artifacts/final_model/1.0.0/
   - model_bundle.joblib
   - manifest.json
   - feature_schema.json
   - model_metadata.json
   - other package files
   ```

   Do not copy only `model_bundle.joblib`; startup integrity validation also requires the manifest,
   schema, and metadata files.

4. Build the backend image:

   ```powershell
   docker compose build api
   ```

5. Start PostgreSQL/PostGIS and Redis:

   ```powershell
   docker compose up -d db redis
   docker compose ps
   ```

   Wait until both services report `healthy`.

6. Apply all database migrations inside Linux/Docker:

   ```powershell
   docker compose run --rm api python -m alembic upgrade head
   ```

7. Start the API:

   ```powershell
   docker compose up -d api
   docker compose ps
   ```

8. Verify the system:

   ```powershell
   Invoke-RestMethod http://localhost:8000/health
   Invoke-RestMethod http://localhost:8000/api/v1/landslide/model
   ```

   API documentation is available at `http://localhost:8000/docs`.

### Normal daily startup

After first-time setup, members normally need only:

```powershell
cd J26-IT-334/project/backend
docker compose up -d
docker compose ps
```

After pulling repository changes that contain new migrations, run:

```powershell
docker compose run --rm api python -m alembic upgrade head
docker compose up -d api
```

### Safe shutdown and restart

Stop services while preserving database data:

```powershell
docker compose stop
```

Start stopped services again:

```powershell
docker compose start
```

Remove containers while retaining named data volumes:

```powershell
docker compose down
```

Do **not** use `docker compose down -v` unless the team intentionally wants to permanently delete
the local PostgreSQL and Redis data volumes.

### Useful checks

```powershell
docker compose logs -f api
docker compose logs -f db
docker compose exec db psql -U idmers -d idmers -c "SELECT version_num FROM alembic_version;"
docker compose exec db psql -U idmers -d idmers -c "SELECT PostGIS_Version();"
docker compose exec db psql -U idmers -d idmers -c "\dt"
```

The expected initial migration is `20261212_0001`.

### Common problems

- **`docker` is not recognized:** restart Windows and reopen Docker Desktop and the terminal.
- **Docker Hub authentication error:** run `docker logout`, then `docker compose pull`.
- **Port 5432 is already in use:** stop a locally installed PostgreSQL service or change the host
  port in `docker-compose.yml`.
- **Model endpoint returns 503:** confirm the complete `1.0.0` package exists at the path above and
  has not been modified.
- **Database authentication fails:** ensure `POSTGRES_PASSWORD` matches the password in
  `IDMERS_DATABASE_URL`. Existing database volumes retain the password used when first created.
- **Windows blocks Python DLL files:** run migrations and the API through Docker as shown above.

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

## Host-Python development alternative

The all-Docker workflow above is preferred. For members whose Windows security policy permits
compiled Python packages, the API may instead run from a local Python 3.13 environment while the
database and Redis remain in Docker.

1. Copy `.env.example` to `.env` and replace all development passwords.
2. Start infrastructure with `docker compose up -d db redis`.
3. Apply the schema with `docker compose run --rm api python -m alembic upgrade head`.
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
- `POST /api/v1/landslide/explain` returns signed TreeSHAP values for the ten soil inputs, verifies
  SHAP additivity, and labels the scope as environmental-soil-only.

The service rejects missing and unknown features. Inputs outside observed training ranges are
accepted with an explicit reliability warning. The returned threshold is a research-development
threshold and must not independently trigger evacuation or public alerts.

The current explanation endpoint is an interim part of research Feature 3. It must not report a
human-induced contribution because model version `1.0.0` has no valid human-factor inputs. SHAP
values describe model attribution and are not proof of physical causality.
