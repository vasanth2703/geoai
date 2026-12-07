"""Overture Maps provider abstraction (local GeoJSON/GeoParquet cache + provenance)."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from shapely.geometry import shape
from shapely.geometry.base import BaseGeometry

from app.config import settings
from app.schemas.analysis import DataProvenance


class OvertureMapsProvider:
    """Modular Overture Maps provider supporting pre-extracted local GeoJSON/Parquet caches."""

    def __init__(self) -> None:
        self.cache_dir = Path(settings.geoai_cache_dir) / "overture"
        self.cache_dir.mkdir(parents=True, exist_ok=True)

    def fetch_buildings_and_places(self, polygon_wgs84: BaseGeometry) -> dict[str, Any]:
        """Load cached Overture GeoJSON if available; otherwise report unavailable cleanly."""
        buildings_file = self.cache_dir / "overture_buildings.geojson"
        places_file = self.cache_dir / "overture_places.geojson"

        if not buildings_file.exists() and not places_file.exists():
            return {
                "available": False,
                "buildings": [],
                "places": [],
                "provenance": DataProvenance(
                    source="Overture Maps Foundation (Buildings & Places)",
                    observation_period="Not cached locally for selected AOI",
                    geographic_coverage="Global public releases (S3 / DuckDB)",
                    method="Overture local GeoJSON/GeoParquet cache check",
                    confidence_or_limitation=(
                        "Overture local extract not present in data/cache/overture; "
                        "run precompute script or DuckDB S3 query to enable Overture footprints."
                    ),
                    mode="DEMONSTRATION",
                ),
            }

        buildings: list[dict[str, Any]] = []
        places: list[dict[str, Any]] = []

        if buildings_file.exists():
            data = json.loads(buildings_file.read_text(encoding="utf-8"))
            for feat in data.get("features", []):
                g = shape(feat["geometry"])
                if polygon_wgs84.intersects(g):
                    buildings.append(feat)

        if places_file.exists():
            data = json.loads(places_file.read_text(encoding="utf-8"))
            for feat in data.get("features", []):
                g = shape(feat["geometry"])
                if polygon_wgs84.buffer(0.015).intersects(g):
                    places.append(feat)

        return {
            "available": True,
            "buildings": buildings,
            "places": places,
            "provenance": DataProvenance(
                source="Overture Maps Foundation (CDLA-Permissive-2.0 / ODbL)",
                observation_period="Pre-extracted local Overture release",
                geographic_coverage=f"Filtered to selected AOI ({len(buildings)} buildings, {len(places)} places)",
                method="Local Overture GeoJSON spatial filter",
                confidence_or_limitation="Static release snapshot; check release version for newly built structures.",
                mode="LIVE",
            ),
        }
