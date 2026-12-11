# IDMERS Integrated System

This directory contains the deployable Integrated Disaster Management and Early Warning System.
Research notebooks, experiments, and independently trained models remain in `../model/`.

## Structure

```text
project/
├── frontend/                  # React, TypeScript, MapLibre presentation layer
│   ├── public/data/           # Temporary static map data used by the current prototype
│   ├── src/                   # Pages, map UI, types, content, and tests
│   └── package.json
├── backend/                   # FastAPI runtime and offline-pipeline boundary
│   ├── app/
│   │   ├── api/v1/            # Versioned HTTP endpoints
│   │   ├── core/              # Settings, logging, and shared infrastructure
│   │   ├── ingestion/         # Loaders, validation, cleaning, and features
│   │   ├── repositories/      # PostgreSQL/PostGIS, raster, registry, and audit access
│   │   ├── schemas/           # Shared data contracts
│   │   ├── services/          # Components, alerts, aggregation, and dissemination
│   │   └── training/          # Offline training/evaluation/registry coordination
│   ├── data/imports/          # Source datasets awaiting backend ingestion
│   └── tests/
└── README.md
```

The backend follows the supplied architecture. Component adapters should load approved artifacts
or call component services. Production model-training code remains in `model/` and publishes
versioned artifacts through a model registry.

## Run the current frontend

```powershell
cd frontend
npm install
npm run dev
```

## Run the backend scaffold

```powershell
cd backend
python -m venv .venv
.venv\Scripts\Activate.ps1
pip install -r requirements.txt
uvicorn app.main:app --reload
```

The frontend currently reads prototype files from `frontend/public/data`. A later integration step
should replace those reads with calls to the versioned backend API.
