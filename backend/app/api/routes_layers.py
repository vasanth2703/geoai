"""Data layers, model registry, curated Indian regions, and health endpoints."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter

from app.config import settings
from app.db.store import store
from app.geoai.registry import registry
from app.spatial.regions import REGION_SCOPE_FOOTNOTE, TARGET_INDIAN_REGIONS, list_regions_with_cache_status

router = APIRouter(prefix="/api", tags=["System & Layers"])

# Preserved symbol alias for existing tests and compatibility
CHENNAI_PRESETS = TARGET_INDIAN_REGIONS


@router.get("/health")
def health_check() -> dict[str, Any]:
    return {
        "status": "ok",
        "app": "GeoAI — Landslide Impact and Terrain Intelligence System",
        "mode": settings.geoai_mode,
        "database_backend": store.backend_name,
        "services": settings.service_status(),
    }


@router.get("/layers")
def list_layers_and_models() -> dict[str, Any]:
    regions = list_regions_with_cache_status(settings.geoai_cache_dir)
    for r in regions:
        r["neon_cached"] = store.has_precomputed_region(r["id"])
    return {
        "models": registry.list_models(),
        "presets": regions,
        "regions": regions,
        "region_scope_footnote": REGION_SCOPE_FOOTNOTE,
        "basemap_policy": "Esri World Imagery & OpenStreetMap tiles are strictly UI display-only layers.",
        "available_layers": [
            {"id": "buildings", "name": "Buildings (OSM + Overture + MS ML)", "type": "vector"},
            {"id": "amenities", "name": "Schools, Hospitals, Pharmacies & Shops", "type": "vector"},
            {"id": "waterbodies", "name": "Waterbodies & Drainage Channels", "type": "vector"},
            {"id": "roads", "name": "Road Network", "type": "vector"},
            {"id": "sat_water", "name": "Satellite Water-Associated Mask", "type": "raster_derived"},
            {"id": "water_conversion", "name": "Historical Water->Built Conversion", "type": "raster_derived"},
            {"id": "flood_susceptibility", "name": "Modelled Flood Susceptibility Zones", "type": "raster_derived"},
            {"id": "raster_landslide", "name": "Landslide Susceptibility (RF Model, 30m UTM)", "type": "raster_image"},
            {"id": "landslide_zones", "name": "High Landslide Susceptibility Zones (p >= 0.65)", "type": "raster_derived"},
        ],
    }
