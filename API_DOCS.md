# API_DOCS.md — GeoAI Backend REST API

Base URL: `http://localhost:8000` (Interactive OpenAPI docs available at `/docs`).

## System & Layers
- `GET /api/health` — Returns service readiness (`gemini`, `postgis`, `osm_overpass`, `planetary_computer_stac`, `alphaearth_gee`, `n8n`) and active database backend.
- `GET /api/layers` — Lists all registered GeoAI models, Chennai test presets, and overlay metadata.

## Query Planning & Async Execution
- `POST /api/analysis/plan` — Classifies user intent into a strict schema-validated `QueryPlan` JSON.
- `POST /api/analysis/execute` — Starts an asynchronous analysis job (`{ "job_id": "...", "status": "queued" }`), or runs synchronously with `?sync=true`.
- `GET /api/analysis/{analysis_id}` — Polls job progress (`progress_pct`, `current_stage`, `stages`, and completed `result`).
- `GET /api/analysis/recent` — Lists recent analysis jobs.
- `GET /api/analysis/{analysis_id}/report.pdf` — Generates and downloads a formatted PDF report.
- `POST /api/analysis/{analysis_id}/send-n8n` — Dispatches completed analysis JSON to `N8N_WEBHOOK_URL` if configured.

## Assistant (Spatial RAG)
- `POST /api/assistant/chat?async_job=true` — Interprets natural-language spatial questions, executes approved GIS/GeoAI tools, and returns a job ID (or synchronous result when `async_job=false`).

## Modular Spatial Endpoints
- `POST /api/spatial/building-density`
- `POST /api/spatial/nearby-facilities`
- `POST /api/spatial/historical-landcover`
- `POST /api/spatial/flood-analysis`

## Saved Locations
- `GET /api/saved-locations`
- `POST /api/saved-locations`
