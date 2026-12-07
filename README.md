# GeoAI — Spatial Intelligence Assistant

**Tagline:** *Ask questions about any place. Let GeoAI investigate the Earth.*

GeoAI is a modular, question-driven geospatial intelligence platform combining **MapLibre GL JS + Terra Draw**, **FastAPI**, **PostGIS/Spatialite**, **OpenStreetMap / Overture / STAC Satellite Providers**, and **Gemini-powered Spatial Query Planning & Spatial RAG**.

---

## Architecture Overview

```text
User Question + Selected GeoJSON (EPSG:4326)
        │
        ▼
Gemini Query Planner (or Deterministic Schema-Validated Fallback)
        │
        ▼  [Strict QueryPlan JSON + Tool Allowlist]
Controlled Spatial & GeoAI Orchestrator
  ├── Vector Engine: OSM Overpass API, Overture Maps cache, Chennai Demo Adapter
  ├── Satellite Engine: Planetary Computer STAC (Sentinel-2, Sentinel-1, Copernicus DEM)
  ├── GeoAI Model Library: Land Cover RF, Building Deduplication, Waterbody SAR/Optical,
  │                        Temporal Change (2018->2025), Flood Susceptibility
  └── Spatial Engine: 14 metric UTM / geodesic functions (GeoPandas, Shapely, PyProj)
        │
        ▼
Neon PostgreSQL + PostGIS (or local SQLite spatial cache)
        │
        ▼
Evidence-Grounded Explanation + MapLibre Overlays + PDF Report + n8n Webhook
```

---

## Repository Structure

- `backend/` — FastAPI API, spatial engine, GeoAI model registry, STAC/OSM providers, PostGIS DDL, and pytest suite.
- `frontend/` — React + TypeScript + Vite + Tailwind + MapLibre GL JS + Terra Draw SaaS UI.
- `automation/` — Ready-to-import `n8n_report_workflow.json` for report delivery.
- `DATA_SOURCES.md` — Provenance, licenses, resolutions, and integration status.
- `MODEL_CARD.md` — GeoAI models, calibration status, validation, and honest limitations.
- `API_DOCS.md` — Backend REST API contract.

---

## Quick Start (Local Development)

### 1. Configure Environment
Copy `.env.example` to `.env` and optionally add keys:
- `GEMINI_API_KEY` (optional — enables live Gemini query planning & synthesis; deterministic planner runs automatically if blank)
- `DATABASE_URL` (optional — Neon/PostgreSQL PostGIS connection string; local SQLite spatial cache runs automatically if blank)
- `N8N_WEBHOOK_URL` (optional — n8n webhook URL for report delivery)

### 2. Apply Neon Schema & Run Backend (FastAPI)
```powershell
cd c:\Users\LENOVO\GeoAI\geoai_agent\backend
.\.venv\Scripts\python.exe scripts\apply_neon_schema.py
.\.venv\Scripts\python.exe -m uvicorn app.main:app --reload --port 8000
```

### 3. Run Frontend (React + Vite)
```powershell
cd c:\Users\LENOVO\GeoAI\geoai_agent\frontend
npm run dev
```
Open `http://localhost:5173`.

### 4. Run Automated Tests
```powershell
cd c:\Users\LENOVO\GeoAI\geoai_agent\backend
.\.venv\Scripts\python.exe -m pytest -v
```

---

## Data Modes: LIVE vs DEMONSTRATION
- **DEMONSTRATION MODE:** Uses the explicitly labelled illustrative South Chennai dataset (`Medavakkam – Pallikaranai – Sholinganallur`). All outputs are tagged `DEMONSTRATION`.
- **LIVE / AUTO MODE:** Queries real OpenStreetMap Overpass API and Microsoft Planetary Computer STAC (`sentinel-2-l2a`, `sentinel-1-rtc`, `cop-dem-glo-30`). If an external service or credential (such as Google Earth Engine for AlphaEarth embeddings) is missing, the service is cleanly reported as unavailable rather than invented.
