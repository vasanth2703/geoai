"""Data layers, model registry, regional test presets, and health endpoints."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter

from app.config import settings
from app.db.store import store
from app.geoai.registry import registry

router = APIRouter(prefix="/api", tags=["System & Layers"])


CHENNAI_PRESETS = [
    {
        "id": "vagamon_kerala",
        "name": "Vagamon, Kerala: 2018 Landslide Study AOI",
        "center": [76.8900, 9.6900],
        "zoom": 12,
        "description": "Western Ghats steep escarpments & road corridors (calibrated Vagamon 2018 landslide inventory domain).",
        "sample_polygon": {
            "type": "Polygon",
            "coordinates": [[
                [76.845, 9.655],
                [76.935, 9.655],
                [76.935, 9.735],
                [76.845, 9.735],
                [76.845, 9.655],
            ]],
        },
    },
    {
        "id": "pallikaranai_medavakkam",
        "name": "South Chennai: Medavakkam – Pallikaranai",
        "center": [80.2025, 12.9225],
        "zoom": 13,
        "description": "Marshland fringe, rapid residential growth, and monsoon flood sensitivity corridor.",
        "sample_polygon": {
            "type": "Polygon",
            "coordinates": [[
                [80.188, 12.912],
                [80.214, 12.912],
                [80.214, 12.934],
                [80.188, 12.934],
                [80.188, 12.912],
            ]],
        },
    },
    {
        "id": "perumbakkam_sholinganallur",
        "name": "South Chennai: Perumbakkam – Sholinganallur (OMR)",
        "center": [80.2110, 12.9030],
        "zoom": 13,
        "description": "High-density IT corridor, retail demand, and lake-buffer proximity.",
        "sample_polygon": {
            "type": "Polygon",
            "coordinates": [[
                [80.192, 12.895],
                [80.228, 12.895],
                [80.228, 12.912],
                [80.192, 12.912],
                [80.192, 12.895],
            ]],
        },
    },
]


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
    return {
        "models": registry.list_models(),
        "presets": CHENNAI_PRESETS,
        "available_layers": [
            {"id": "buildings", "name": "Buildings (OSM + Overture)", "type": "vector"},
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
