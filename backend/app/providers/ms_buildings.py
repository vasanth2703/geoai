"""Microsoft Global ML Building Footprints provider (local regional cache + Neon PostGIS + on-demand fallback)."""

from __future__ import annotations

import hashlib
import json
from pathlib import Path
from typing import Any

from shapely.geometry import box, mapping, shape
from shapely.geometry.base import BaseGeometry

from app.config import settings
from app.db.store import store
from app.providers.footprints_fetcher import fetch_ms_buildings_bbox
from app.schemas.analysis import DataProvenance
from app.spatial.regions import match_target_region


class MicrosoftBuildingsProvider:
    """Serves pre-cached or on-demand Microsoft Global ML Building Footprints (CDLA-Permissive-2.0)."""

    def __init__(self) -> None:
        self.cache_root = Path(settings.geoai_cache_dir)
        self.regions_dir = self.cache_root / "regions"
        self.auto_dir = self.cache_root / "auto_bboxes"
        self.regions_dir.mkdir(parents=True, exist_ok=True)
        self.auto_dir.mkdir(parents=True, exist_ok=True)

    def fetch_buildings(self, polygon_wgs84: BaseGeometry) -> dict[str, Any]:
        """Resolve MS ML footprints via region file cache -> Neon PostGIS -> legacy file -> on-demand download."""
        matched_region = match_target_region(polygon_wgs84)
        region_id = matched_region["id"] if matched_region else None

        # 1. Check local region-partitioned cache
        if region_id:
            r_file = self.regions_dir / region_id / "ms_buildings.geojson"
            if r_file.exists():
                feats = self._filter_geojson(r_file, polygon_wgs84)
                return self._ok_payload(feats, f"Local region cache ({region_id})", "LIVE")

        # 2. Check Neon PostGIS precomputed_layers (production fast path)
        pg_feats = store.query_precomputed_footprints(mapping(polygon_wgs84), "ms_buildings", region_key=region_id)
        if pg_feats or (region_id and store.has_precomputed_region(region_id)):
            return self._ok_payload(pg_feats, "Neon PostGIS precomputed_layers", "LIVE")

        # 3. Check previously auto-cached bounding boxes (exact or containing)
        bbox = polygon_wgs84.bounds
        bbox_key = "auto_" + hashlib.sha1(f"{bbox[0]:.3f},{bbox[1]:.3f},{bbox[2]:.3f},{bbox[3]:.3f}".encode()).hexdigest()[:12]
        matched_dir = self._find_containing_auto_dir(polygon_wgs84, bbox_key)
        if matched_dir is not None:
            feats = self._filter_geojson(matched_dir / "ms_buildings.geojson", polygon_wgs84)
            return self._ok_payload(feats, f"Local auto-cache ({matched_dir.name})", "LIVE")

        auto_file = self.auto_dir / bbox_key / "ms_buildings.geojson"

        # 4. On-demand download fallback for uncached/other regions
        if settings.auto_download_uncached_footprints and not settings.restrict_to_target_regions:
            try:
                all_feats, obs_period = fetch_ms_buildings_bbox(bbox, cache_dir=self.cache_root)
                auto_file.parent.mkdir(parents=True, exist_ok=True)
                auto_file.write_text(
                    json.dumps({"type": "FeatureCollection", "features": all_feats}),
                    encoding="utf-8",
                )
                self._register_auto_bbox(bbox_key, bbox)
                store.save_precomputed_footprints(
                    region_key=region_id or bbox_key,
                    layer_name="ms_buildings",
                    features=all_feats,
                    source="Microsoft Global ML Building Footprints (CDLA-Permissive-2.0)",
                    observation_period=obs_period,
                )
                clipped = [f for f in all_feats if polygon_wgs84.intersects(shape(f["geometry"]))]
                return self._ok_payload(clipped, f"On-demand MS ML download + cached ({bbox_key})", "LIVE")
            except Exception as exc:
                return self._unavailable_payload(f"On-demand MS ML fetch failed: {exc}")

        return self._unavailable_payload(
            "Microsoft Global ML Building Footprints not cached locally/Neon for this AOI."
        )

    @staticmethod
    def _filter_geojson(path: Path, polygon_wgs84: BaseGeometry) -> list[dict[str, Any]]:
        data = json.loads(path.read_text(encoding="utf-8"))
        out: list[dict[str, Any]] = []
        for feat in data.get("features", []):
            try:
                g = shape(feat["geometry"])
            except Exception:
                continue
            if polygon_wgs84.intersects(g):
                out.append(feat)
        return out

    @staticmethod
    def _ok_payload(features: list[dict[str, Any]], method_detail: str, mode: str) -> dict[str, Any]:
        return {
            "available": True,
            "buildings": features,
            "provenance": DataProvenance(
                source="Microsoft Global ML Building Footprints (CDLA-Permissive-2.0)",
                observation_period="2026-02 quadkey release",
                geographic_coverage=f"{len(features)} buildings intersecting AOI",
                method=method_detail,
                confidence_or_limitation="Commercially permissive ML satellite building polygons (CDLA-Permissive-2.0).",
                mode=mode,  # type: ignore[arg-type]
            ),
        }

    @staticmethod
    def _unavailable_payload(reason: str) -> dict[str, Any]:
        return {
            "available": False,
            "buildings": [],
            "provenance": DataProvenance(
                source="Microsoft Global ML Building Footprints (CDLA-Permissive-2.0)",
                observation_period="Not cached for AOI",
                geographic_coverage="India quadkey partitions",
                method="MS ML Buildings cache lookup",
                confidence_or_limitation=reason,
                mode="LIVE",
            ),
        }

    def _find_containing_auto_dir(self, polygon_wgs84: BaseGeometry, exact_key: str) -> Path | None:
        exact_dir = self.auto_dir / exact_key
        if (exact_dir / "ms_buildings.geojson").exists():
            return exact_dir
        index_file = self.auto_dir / "index_ms.json"
        if not index_file.exists():
            return None
        try:
            index_data = json.loads(index_file.read_text(encoding="utf-8"))
            for key, cached_bbox in index_data.items():
                if len(cached_bbox) == 4 and box(*cached_bbox).buffer(1e-5).contains(polygon_wgs84):
                    cand = self.auto_dir / key
                    if (cand / "ms_buildings.geojson").exists():
                        return cand
        except Exception:
            pass
        return None

    def _register_auto_bbox(self, bbox_key: str, bbox: tuple[float, float, float, float]) -> None:
        index_file = self.auto_dir / "index_ms.json"
        data: dict[str, list[float]] = {}
        if index_file.exists():
            try:
                data = json.loads(index_file.read_text(encoding="utf-8"))
            except Exception:
                data = {}
        data[bbox_key] = [round(float(v), 5) for v in bbox]
        index_file.write_text(json.dumps(data, indent=2), encoding="utf-8")
