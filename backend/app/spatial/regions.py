"""Canonical registry of 5 curated target Indian regions and regional cache/scope helpers."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from shapely.geometry import box, shape
from shapely.geometry.base import BaseGeometry

REGION_SCOPE_FOOTNOTE = (
    "Region selection is currently focused on 5 pre-cached Indian target regions "
    "(Overture Maps ODbL + Microsoft Global ML Building Footprints CDLA-Permissive-2.0) "
    "stored locally and in Neon PostGIS. Esri World Imagery and OSM tiles remain visual-only display layers."
)

TARGET_INDIAN_REGIONS: list[dict[str, Any]] = [
    {
        "id": "vagamon_kerala",
        "name": "Vagamon, Kerala (Idukki) — Western Ghats Landslide AOI",
        "state": "Kerala",
        "center": [76.8900, 9.6950],
        "zoom": 12.5,
        "bbox_wgs84": [76.845, 9.655, 76.935, 9.735],
        "description": "Calibrated 2018 Western Ghats steep escarpments & road corridor landslide domain.",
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
        "id": "wayanad_meppadi_kerala",
        "name": "Wayanad (Meppadi – Chooralmala), Kerala",
        "state": "Kerala",
        "center": [76.1425, 11.4975],
        "zoom": 12.5,
        "bbox_wgs84": [76.100, 11.460, 76.185, 11.535],
        "description": "Western Ghats plantation slopes, hill settlements & high-relief landslide exposure corridor.",
        "sample_polygon": {
            "type": "Polygon",
            "coordinates": [[
                [76.100, 11.460],
                [76.185, 11.460],
                [76.185, 11.535],
                [76.100, 11.535],
                [76.100, 11.460],
            ]],
        },
    },
    {
        "id": "nilgiris_coonoor_tn",
        "name": "Nilgiris (Coonoor Ghat Corridor), Tamil Nadu",
        "state": "Tamil Nadu",
        "center": [76.7980, 11.3500],
        "zoom": 12.8,
        "bbox_wgs84": [76.765, 11.320, 76.835, 11.380],
        "description": "Steep Nilgiri terrace settlements, ghat highway corridor & cut-slope exposure testbed.",
        "sample_polygon": {
            "type": "Polygon",
            "coordinates": [[
                [76.765, 11.320],
                [76.835, 11.320],
                [76.835, 11.380],
                [76.765, 11.380],
                [76.765, 11.320],
            ]],
        },
    },
    {
        "id": "pallikaranai_medavakkam",
        "name": "South Chennai: Medavakkam – Pallikaranai",
        "state": "Tamil Nadu",
        "center": [80.2010, 12.9230],
        "zoom": 13.0,
        "bbox_wgs84": [80.188, 12.912, 80.214, 12.934],
        "description": "Marshland fringe, rapid residential growth & monsoon flood sensitivity corridor.",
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
        "state": "Tamil Nadu",
        "center": [80.2100, 12.9035],
        "zoom": 13.0,
        "bbox_wgs84": [80.192, 12.895, 80.228, 12.912],
        "description": "High-density IT corridor, commercial demand & lake-buffer proximity.",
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


def get_region_by_id(region_id: str) -> dict[str, Any] | None:
    for region in TARGET_INDIAN_REGIONS:
        if region["id"] == region_id:
            return region
    return None


def match_target_region(geom_wgs84: BaseGeometry) -> dict[str, Any] | None:
    """Return the best-overlapping curated target region for an AOI geometry, or None."""
    if geom_wgs84.is_empty:
        return None
    best: dict[str, Any] | None = None
    best_overlap = 0.0
    check_geom = geom_wgs84 if geom_wgs84.geom_type != "Point" else geom_wgs84.buffer(0.002)
    for region in TARGET_INDIAN_REGIONS:
        r_poly = box(*region["bbox_wgs84"])
        if not r_poly.intersects(check_geom):
            continue
        overlap = check_geom.intersection(r_poly).area
        if overlap > best_overlap or (overlap == 0 and best is None):
            best_overlap = overlap
            best = region
    return best


def list_regions_with_cache_status(cache_dir: str | Path) -> list[dict[str, Any]]:
    """Enrich region specs with live cache status from local manifests."""
    regions_root = Path(cache_dir) / "regions"
    out: list[dict[str, Any]] = []
    for region in TARGET_INDIAN_REGIONS:
        r_dir = regions_root / region["id"]
        manifest_path = r_dir / "manifest.json"
        ov_ready = (r_dir / "overture_buildings.geojson").exists()
        ms_ready = (r_dir / "ms_buildings.geojson").exists()
        counts: dict[str, int] = {}
        if manifest_path.exists():
            try:
                manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
                counts = dict(manifest.get("counts") or {})
            except Exception:
                counts = {}
        out.append(
            {
                **region,
                "overture_cached": ov_ready,
                "ms_buildings_cached": ms_ready,
                "cached_counts": counts,
            }
        )
    return out
