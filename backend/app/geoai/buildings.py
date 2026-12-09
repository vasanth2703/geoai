"""Model 2: Building Footprint Integration & Spatial Deduplication."""

from __future__ import annotations

from typing import Any

from shapely.geometry import mapping, shape
from shapely.geometry.base import BaseGeometry

from app.geoai.registry import GeoAIModelSpec, registry
from app.schemas.geometry import geodesic_area_and_perimeter, project_to_utm


def deduplicate_building_footprints(
    osm_buildings: list[dict[str, Any]],
    overture_buildings: list[dict[str, Any]],
    satellite_buildings: list[dict[str, Any]] | None = None,
    ms_buildings: list[dict[str, Any]] | None = None,
    iou_threshold: float = 0.35,
) -> dict[str, Any]:
    """Merge multi-source building footprints without double-counting overlapping structures."""
    merged_geoms: list[tuple[BaseGeometry, dict[str, Any], Any]] = []
    # Spatial hash grid (~0.0005 deg ≈ 55m cells) for fast O(N) duplicate lookup
    grid: dict[tuple[int, int], list[int]] = {}
    cell_size = 0.0005

    def _add_source(features: list[dict[str, Any]], source_tag: str) -> int:
        added = 0
        for feat in features:
            try:
                g = shape(feat["geometry"])
            except Exception:
                continue
            if g.is_empty or not g.is_valid:
                continue
            c = g.centroid
            gx, gy = int(c.x // cell_size), int(c.y // cell_size)
            candidate_indices: list[int] = []
            for dx in (-1, 0, 1):
                for dy in (-1, 0, 1):
                    candidate_indices.extend(grid.get((gx + dx, gy + dy), ()))

            duplicate = False
            for idx in candidate_indices:
                existing_g, _, ex_c = merged_geoms[idx]
                if c.distance(ex_c) < 0.00004:
                    duplicate = True
                    break
                if not g.intersects(existing_g):
                    continue
                inter_area = g.intersection(existing_g).area
                union_area = g.union(existing_g).area
                iou = (inter_area / union_area) if union_area > 0 else 0.0
                if iou >= iou_threshold:
                    duplicate = True
                    break
            if not duplicate:
                props = dict(feat.get("properties", {}))
                props["dedup_source"] = source_tag
                new_idx = len(merged_geoms)
                merged_geoms.append((g, props, c))
                grid.setdefault((gx, gy), []).append(new_idx)
                added += 1
        return added

    osm_added = _add_source(osm_buildings, "osm")
    overture_added = _add_source(overture_buildings, "overture")
    ms_added = _add_source(ms_buildings or [], "ms_buildings")
    sat_added = _add_source(satellite_buildings or [], "satellite_detection")

    total_area_m2 = 0.0
    features_out: list[dict[str, Any]] = []
    for idx, (g, props, _) in enumerate(merged_geoms):
        a_m2, _ = geodesic_area_and_perimeter(g)
        total_area_m2 += a_m2
        props["footprint_area_m2"] = round(a_m2, 1)
        props["feature_id"] = props.get("id", f"bldg_{idx}")
        features_out.append({"type": "Feature", "properties": props, "geometry": mapping(g)})

    return {
        "model_name": "building_fusion_dedup",
        "version": "0.2.0",
        "building_count": len(features_out),
        "total_building_area_m2": round(total_area_m2, 1),
        "source_contributions": {
            "osm_unique": osm_added,
            "overture_unique": overture_added,
            "ms_buildings_unique": ms_added,
            "satellite_unique": sat_added,
        },
        "features": features_out,
    }


def infer_buildings_in_aoi(
    aoi_wgs84: BaseGeometry,
    osm_buildings: list[dict[str, Any]],
    overture_buildings: list[dict[str, Any]],
    ms_buildings: list[dict[str, Any]] | None = None,
    ndbi: Any | None = None,
) -> dict[str, Any]:
    """Run deduplicated building count and density calculation for an AOI."""
    dedup = deduplicate_building_footprints(osm_buildings, overture_buildings, ms_buildings=ms_buildings)
    aoi_utm, epsg = project_to_utm(aoi_wgs84)
    aoi_area_km2 = max(aoi_utm.area / 1_000_000.0, 1e-6)
    density_per_km2 = dedup["building_count"] / aoi_area_km2
    built_coverage_pct = (dedup["total_building_area_m2"] / (aoi_area_km2 * 1_000_000.0)) * 100.0

    # If vector footprints are sparse (e.g., unmapped areas), expose NDBI built-up proxy separately without inventing counts
    ndbi_built_pct = None
    if ndbi is not None:
        import numpy as np
        ndbi_built_pct = round(float(np.mean(ndbi > 0.08) * 100.0), 2)

    return {
        **dedup,
        "aoi_area_km2": round(aoi_area_km2, 4),
        "utm_epsg": epsg,
        "building_density_per_km2": round(density_per_km2, 1),
        "vector_built_coverage_pct": round(built_coverage_pct, 2),
        "satellite_ndbi_built_proxy_pct": ndbi_built_pct,
    }


registry.register(
    GeoAIModelSpec(
        name="building_fusion_dedup",
        version="0.1.0",
        description="Multi-source building footprint integration (OSM + Overture + satellite built-up proxy) with IoU spatial deduplication.",
        input_requirements=["aoi_wgs84", "osm_buildings", "overture_buildings", "optional ndbi"],
        output_schema={"building_count": "int", "building_density_per_km2": "float", "total_building_area_m2": "float"},
        validation_info="Spatial deduplication threshold IoU >= 0.35 or centroid distance < ~4.5 m; relies on vector completeness where aerial/YOLO footprints are not run.",
        inference_fn=infer_buildings_in_aoi,
        metadata={"dedup_iou_threshold": 0.35},
    )
)
