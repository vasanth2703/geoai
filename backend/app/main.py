"""FastAPI entrypoint with CORS, rate limiting, and modular routers."""

from __future__ import annotations

import time
from collections import defaultdict, deque

from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse

from app.api.routes_analysis import router as analysis_router, saved_router
from app.api.routes_assistant import router as assistant_router
from app.api.routes_layers import router as layers_router
from app.api.routes_neon import router as neon_router
from app.api.routes_spatial import router as spatial_router
from app.config import settings

# Ensure all GeoAI models register on startup
import app.geoai.buildings  # noqa: F401
import app.geoai.change_detection  # noqa: F401
import app.geoai.flood  # noqa: F401
import app.geoai.landcover  # noqa: F401
import app.geoai.landslide  # noqa: F401
import app.geoai.waterbody  # noqa: F401

app = FastAPI(
    title="GeoAI — Spatial Intelligence Assistant API",
    version="0.1.0",
    description="Question-driven GIS & GeoAI spatial analysis backend.",
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.cors_origin_list,
    allow_origin_regex=r"https://.*\.(workers\.dev|pages\.dev)",
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)

_REQUEST_LOG: dict[str, deque[float]] = defaultdict(deque)


@app.middleware("http")
async def rate_limit_middleware(request: Request, call_next):
    # Exempt read-only status/job polling GET requests from compute rate limiting
    if request.method == "GET":
        return await call_next(request)
    forwarded_for = request.headers.get("x-forwarded-for", "").split(",")[0].strip()
    client_ip = forwarded_for or (request.client.host if request.client else "unknown")
    now = time.time()
    q = _REQUEST_LOG[client_ip]
    while q and now - q[0] > 60.0:
        q.popleft()
    if len(q) >= settings.rate_limit_per_minute:
        return JSONResponse(status_code=429, content={"detail": "Rate limit exceeded. Please retry shortly."})
    q.append(now)
    return await call_next(request)


app.include_router(layers_router)
app.include_router(neon_router)
app.include_router(analysis_router)
app.include_router(saved_router)
app.include_router(spatial_router)
app.include_router(assistant_router)
