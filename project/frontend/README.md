# IDMERS Frontend

React, TypeScript, Vite and MapLibre presentation layer for risk maps, live landslide
assessments, explainability reports and multilingual alerts.

## Source structure

```text
src/
├── components/
│   └── map/                 # Reusable MapLibre components
├── config/                  # Map URLs, initial view and risk-tier tokens
├── content/                 # UI copy and translations
├── lib/                     # Pure parsing and data transformation utilities
├── pages/                   # Route-level screens
├── services/                # Backend API clients
├── types/                   # Shared domain and API types
├── App.tsx                  # Routes and current map dashboard container
├── main.tsx                 # React application entry point
└── styles.css               # Global and page styles
```

Static prototype map layers remain under `public/data/`. Do not put API request code inside
page components; add reusable calls under `src/services/`.

## Run locally

Start PostgreSQL, Redis and the backend API first from `project/backend`:

```powershell
docker compose up -d --build db redis api
docker compose ps
```

Running the API in Docker is recommended on Windows machines where Application Control may
block compiled Python modules such as SQLAlchemy, LightGBM or geospatial libraries. Follow API
logs with `docker compose logs -f api` and stop following them with `Ctrl+C`.

Then open a second PowerShell window in `project/frontend`:

```powershell
npm install
npm run dev
```

Open these routes:

- Landing page: `http://localhost:5173/`
- Map dashboard: `http://localhost:5173/#/map`
- Live landslide assessment: `http://localhost:5173/#/assess`
- Backend Swagger: `http://localhost:8000/docs`

Vite automatically refreshes the browser after a frontend file is saved. If the port shown
in the terminal is different, use that port instead of `5173`.

## Verification

Run these before sharing a branch:

```powershell
npm test
npm run build
```

The assessment API defaults to `http://localhost:8000`. To use another backend, create a
local `.env` file:

```text
VITE_API_BASE_URL=http://localhost:8000
```

## Recommended map dashboard enhancement order

1. Reuse `services/landslide-assessment.ts` when a user clicks a map location.
2. Add the returned assessment as a dedicated live marker/source in `MapView.tsx`.
3. Move the dashboard filters and details panels out of `App.tsx` into components.
4. Add loading, API-error and empty states for every remote layer.
5. Add component tests for the assessment form and dashboard interactions.
