"""Overture Maps provider abstraction (region file cache + Neon PostGIS + on-demand S3 auto-fetch)."""

from __future__ import annotations

import hashlib
import json
from pathlib import Path
from typing import Any

from shapely.geometry import box, mapping, shape
from shapely.geometry.base import BaseGeometry

from app.config import settings
from app.db.store import store
from app.providers.footprints_fetcher import fetch_overture_bbox
from app.schemas.analysis import DataProvenance
from app.spatial.regions import match_target_region


class OvertureMapsProvider:
    """Modular Overture Maps provider supporting local region caches, Neon PostGIS, and auto-fetch."""

    def __init__(self) -> None:
        self.cache_root = Path(settings.geoai_cache_dir)
        self.cache_dir = self.cache_root / "overture"
        self.regions_dir = self.cache_root / "regions"
        self.auto_dir = self.cache_root / "auto_bboxes"
        self.cache_dir.mkdir(parents=True, exist_ok=True)
        self.regions_dir.mkdir(parents=True, exist_ok=True)
        self.auto_dir.mkdir(parents=True, exist_ok=True)

    def fetch_buildings_and_places(self, polygon_wgs84: BaseGeometry) -> dict[str, Any]:
        """Load Overture footprints via region file -> Neon PostGIS -> legacy root file -> on-demand S3."""
        matched_region = match_target_region(polygon_wgs84)
        region_id = matched_region["id"] if matched_region else None

        # 1. Local region-partitioned cache
        if region_id:
            r_bldgs = self.regions_dir / region_id / "overture_buildings.geojson"
            r_places = self.regions_dir / region_id / "overture_places.geojson"
            if r_bldgs.exists() or r_places.exists():
                return self._read_local_pair(r_bldgs, r_places, polygon_wgs84, f"Local region cache ({region_id})")

        # 2. Neon PostGIS precomputed_layers (production path)
        pg_bldgs = store.query_precomputed_footprints(mapping(polygon_wgs84), "overture_buildings", region_key=region_id)
        pg_places = store.query_precomputed_footprints(mapping(polygon_wgs84.buffer(0.015)), "overture_places", region_key=region_id)
        if pg_bldgs or pg_places or (region_id and store.has_precomputed_region(region_id)):
            return self._build_response(pg_bldgs, pg_places, "Neon PostGIS precomputed_layers")

        # 3. Legacy single-file cache
        buildings_file = self.cache_dir / "overture_buildings.geojson"
        places_file = self.cache_dir / "overture_places.geojson"
        if buildings_file.exists() or places_file.exists():
            return self._read_local_pair(buildings_file, places_file, polygon_wgs84, "Legacy local Overture GeoJSON cache")

        # 4. Local auto-cached bbox (exact key or previously downloaded containing bbox)
        bbox = polygon_wgs84.bounds
        bbox_key = "auto_" + hashlib.sha1(f"{bbox[0]:.3f},{bbox[1]:.3f},{bbox[2]:.3f},{bbox[3]:.3f}".encode()).hexdigest()[:12]
        matched_auto_dir = self._find_containing_auto_dir(polygon_wgs84, bbox_key)
        if matched_auto_dir is not None:
            return self._read_local_pair(
                matched_auto_dir / "overture_buildings.geojson",
                matched_auto_dir / "overture_places.geojson",
                polygon_wgs84,
                f"Local auto-cache ({matched_auto_dir.name})",
            )

        auto_bldgs = self.auto_dir / bbox_key / "overture_buildings.geojson"
        auto_places = self.auto_dir / bbox_key / "overture_places.geojson"

        # 5. On-demand remote S3 Parquet download fallback for other regions
        if settings.auto_download_uncached_footprints and not settings.restrict_to_target_regions:
            try:
                all_b, all_p, obs_period = fetch_overture_bbox(bbox)
                auto_bldgs.parent.mkdir(parents=True, exist_ok=True)
                auto_bldgs.write_text(json.dumps({"type": "FeatureCollection", "features": all_b}), encoding="utf-8")
                auto_places.write_text(json.dumps({"type": "FeatureCollection", "features": all_p}), encoding="utf-8")
                self._register_auto_bbox(bbox_key, bbox)
                store.save_precomputed_footprints(
                    region_key=region_id or bbox_key,
                    layer_name="overture_buildings",
                    features=all_b,
                    source="Overture Maps Foundation (ODbL)",
                    observation_period=obs_period,
                )
                if all_p:
                    store.save_precomputed_footprints(
                        region_key=region_id or bbox_key,
                        layer_name="overture_places",
                        features=all_p,
                        source="Overture Maps Foundation (ODbL)",
                        observation_period=obs_period,
                    )
                clipped_b = [f for f in all_b if polygon_wgs84.intersects(shape(f["geometry"]))]
                clipped_p = [f for f in all_p if polygon_wgs84.buffer(0.015).intersects(shape(f["geometry"]))]
                return self._build_response(clipped_b, clipped_p, f"On-demand Overture S3 download + cached ({bbox_key})")
            except Exception as exc:
                return self._unavailable(f"On-demand Overture S3 fetch failed ({exc}).")

        return self._unavailable(
            "Overture local extract not present in data/cache/regions; "
            "run backend/scripts/build_region_footprints_cache.py to populate regional caches."
        )

    def _find_containing_auto_dir(self, polygon_wgs84: BaseGeometry, exact_key: str) -> Path | None:
        exact_dir = self.auto_dir / exact_key
        if (exact_dir / "overture_buildings.geojson").exists():
            return exact_dir
        index_file = self.auto_dir / "index.json"
        if not index_file.exists():
            return None
        try:
            index_data = json.loads(index_file.read_text(encoding="utf-8"))
            for key, cached_bbox in index_data.items():
                if len(cached_bbox) == 4 and box(*cached_bbox).buffer(1e-5).contains(polygon_wgs84):
                    cand = self.auto_dir / key
                    if (cand / "overture_buildings.geojson").exists():
                        return cand
        except Exception:
            pass
        return None

    def _register_auto_bbox(self, bbox_key: str, bbox: tuple[float, float, float, float]) -> None:
        index_file = self.auto_dir / "index.json"
        data: dict[str, list[float]] = {}
        if index_file.exists():
            try:
                data = json.loads(index_file.read_text(encoding="utf-8"))
            except Exception:
                data = {}
        data[bbox_key] = [round(float(v), 5) for v in bbox]
        index_file.write_text(json.dumps(data, indent=2), encoding="utf-8")

    def _read_local_pair(
        self,
        buildings_file: Path,
        places_file: Path,
        polygon_wgs84: BaseGeometry,
        method_label: str,
    ) -> dict[str, Any]:
        buildings: list[dict[str, Any]] = []
        places: list[dict[str, Any]] = []

        if buildings_file.exists():
            data = json.loads(buildings_file.read_text(encoding="utf-8"))
            for feat in data.get("features", []):
                try:
                    g = shape(feat["geometry"])
                except Exception:
                    continue
                if polygon_wgs84.intersects(g):
                    buildings.append(feat)

        if places_file.exists():
            data = json.loads(places_file.read_text(encoding="utf-8"))
            for feat in data.get("features", []):
                try:
                    g = shape(feat["geometry"])
                except Exception:
                    continue
                if polygon_wgs84.buffer(0.015).intersects(g):
                    places.append(feat)

        return self._build_response(buildings, places, method_label)

    @staticmethod
    def _build_response(
        buildings: list[dict[str, Any]],
        places: list[dict[str, Any]],
        method_label: str,
    ) -> dict[str, Any]:
        return {
            "available": True,
            "buildings": buildings,
            "places": places,
            "provenance": DataProvenance(
                source="Overture Maps Foundation (ODbL)",
                observation_period="Pre-extracted / on-demand Overture release",
                geographic_coverage=f"Filtered to selected AOI ({len(buildings)} buildings, {len(places)} places)",
                method=method_label,
                confidence_or_limitation="Static or cached Overture release snapshot; check release version for newly built structures.",
                mode="LIVE",
            ),
        }

    @staticmethod
    def _unavailable(reason: str) -> dict[str, Any]:
        return {
            "available": False,
            "buildings": [],
            "places": [],
            "provenance": DataProvenance(
                source="Overture Maps Foundation (Buildings & Places)",
                observation_period="Not cached locally or in Neon for selected AOI",
                geographic_coverage="Global public releases (S3 / DuckDB)",
                method="Overture local & Neon PostGIS cache check",
                confidence_or_limitation=reason,
                mode="DEMONSTRATION",
            ),
        }
