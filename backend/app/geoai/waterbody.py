"""Model 3: Waterbody Detection (Optical NDWI/MNDWI + SAR fusion)."""

from __future__ import annotations

from typing import Any

import numpy as np
from shapely.geometry import Polygon, mapping
from shapely.ops import unary_union

from app.geoai.registry import GeoAIModelSpec, registry
from app.schemas.geometry import geodesic_area_and_perimeter


def _mask_to_polygons(mask: np.ndarray, lon_grid: np.ndarray, lat_grid: np.ndarray, max_polys: int = 80) -> list[dict[str, Any]]:
    """Convert contiguous grid cells where mask is True into clean GeoJSON polygons."""
    rows, cols = mask.shape
    if rows < 2 or cols < 2:
        return []
    dlon = abs(float(lon_grid[0, 1] - lon_grid[0, 0]))
    dlat = abs(float(lat_grid[0, 0] - lat_grid[1, 0]))
    cells: list[Polygon] = []
    ys, xs = np.where(mask)
    for y, x in zip(ys, xs):
        cx = float(lon_grid[y, x])
        cy = float(lat_grid[y, x])
        cells.append(
            Polygon([
                (cx - dlon / 2, cy - dlat / 2),
                (cx + dlon / 2, cy - dlat / 2),
                (cx + dlon / 2, cy + dlat / 2),
                (cx - dlon / 2, cy + dlat / 2),
            ])
        )
    if not cells:
        return []
    merged = unary_union(cells)
    geoms = list(merged.geoms) if merged.geom_type == "MultiPolygon" else [merged]
    geoms = sorted(geoms, key=lambda g: g.area, reverse=True)[:max_polys]
    features: list[dict[str, Any]] = []
    for idx, g in enumerate(geoms):
        area_m2, _ = geodesic_area_and_perimeter(g)
        features.append(
            {
                "type": "Feature",
                "properties": {"id": f"water_poly_{idx}", "area_ha": round(area_m2 / 10000.0, 2)},
                "geometry": mapping(g),
            }
        )
    return features


def infer_waterbodies(
    water_prob: np.ndarray,
    lon_grid: np.ndarray,
    lat_grid: np.ndarray,
    sar_vv_db: np.ndarray | None = None,
    observation_period: str = "2025",
    threshold: float = 0.50,
) -> dict[str, Any]:
    """Fuse optical water probability with optional SAR backscatter to map water-associated land cover."""
    if sar_vv_db is not None:
        sar_water_prob = np.clip((-13.5 - sar_vv_db) / 7.5, 0.0, 1.0)
        fused_prob = 0.65 * water_prob + 0.35 * sar_water_prob
    else:
        fused_prob = water_prob

    mask = fused_prob >= threshold
    water_pct = round(float(np.mean(mask) * 100.0), 2)
    polygons = _mask_to_polygons(mask, lon_grid, lat_grid)
    total_ha = round(sum(f["properties"]["area_ha"] for f in polygons), 2)

    return {
        "model_name": "waterbody_sar_optical",
        "version": "0.1.0",
        "observation_period": observation_period,
        "water_probability_mean": round(float(np.mean(fused_prob)), 3),
        "water_coverage_pct": water_pct,
        "water_area_ha": total_ha,
        "water_mask": mask,
        "water_prob_grid": fused_prob,
        "water_polygons": polygons,
    }


registry.register(
    GeoAIModelSpec(
        name="waterbody_sar_optical",
        version="0.1.0",
        description="Fuses Sentinel-2 MNDWI/NDWI water probability with Sentinel-1 SAR backscatter for surface-water detection.",
        input_requirements=["water_prob", "lon_grid", "lat_grid", "optional sar_vv_db"],
        output_schema={"water_coverage_pct": "float", "water_area_ha": "float", "water_polygons": "list[Feature]"},
        validation_info="Weighted optical-SAR fusion; reduces cloud blindness while mitigating dark-asphalt SAR false positives.",
        inference_fn=infer_waterbodies,
        metadata={"fusion_weights": {"optical": 0.65, "sar": 0.35}},
    )
)
