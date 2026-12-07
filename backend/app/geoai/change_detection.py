"""Model 4: Temporal Change Detection (2018 -> 2025 Land-Cover Transitions)."""

from __future__ import annotations

from typing import Any

import numpy as np

from app.geoai.landcover import infer_landcover
from app.geoai.registry import GeoAIModelSpec, registry
from app.geoai.waterbody import _mask_to_polygons


def infer_temporal_change(
    ndvi_start: np.ndarray,
    water_start: np.ndarray,
    ndbi_start: np.ndarray,
    ndvi_end: np.ndarray,
    water_end: np.ndarray,
    ndbi_end: np.ndarray,
    lon_grid: np.ndarray,
    lat_grid: np.ndarray,
    start_year: int = 2018,
    end_year: int = 2025,
) -> dict[str, Any]:
    """Compare multi-year land-cover maps and flag potential land-cover conversions neutrally."""
    lc_start = infer_landcover(ndvi_start, water_start, ndbi_start)
    lc_end = infer_landcover(ndvi_end, water_end, ndbi_end)

    c0 = lc_start["class_map"]
    c1 = lc_end["class_map"]
    total = float(c0.size) if c0.size > 0 else 1.0

    water_to_built = (c0 == 0) & (c1 == 2)
    veg_to_built = (c0 == 1) & (c1 == 2)
    bare_to_built = (c0 == 3) & (c1 == 2)
    built_expansion = (c0 != 2) & (c1 == 2)

    transition_features = _mask_to_polygons(water_to_built, lon_grid, lat_grid, max_polys=40)
    for feat in transition_features:
        feat["properties"]["transition_label"] = "Potential historical water-associated to built-up conversion"

    return {
        "model_name": "temporal_landcover_change",
        "version": "0.1.0",
        "start_year": start_year,
        "end_year": end_year,
        "start_landcover_pct": lc_start["class_percentages"],
        "end_landcover_pct": lc_end["class_percentages"],
        "transitions_pct": {
            "potential_water_to_builtup_pct": round(float(np.sum(water_to_built) / total * 100.0), 2),
            "vegetation_to_builtup_pct": round(float(np.sum(veg_to_built) / total * 100.0), 2),
            "bare_land_to_builtup_pct": round(float(np.sum(bare_to_built) / total * 100.0), 2),
            "total_builtup_expansion_pct": round(float(np.sum(built_expansion) / total * 100.0), 2),
        },
        "mean_ndvi_delta": round(float(np.mean(ndvi_end - ndvi_start)), 3),
        "potential_water_conversion_features": transition_features,
        "terminology_note": (
            "Reported transitions indicate potential land-cover conversion of historical water-associated "
            "or vegetated surfaces; they do not establish legal encroachment status."
        ),
    }


registry.register(
    GeoAIModelSpec(
        name="temporal_landcover_change",
        version="0.1.0",
        description="Bi-temporal land-cover transition detector comparing start and end observation periods.",
        input_requirements=["ndvi_start/end", "water_start/end", "ndbi_start/end", "lon_grid", "lat_grid"],
        output_schema={"transitions_pct": "dict[str, float]", "mean_ndvi_delta": "float", "potential_water_conversion_features": "list[Feature]"},
        validation_info="Post-classification comparison over spectral/SAR baseline; seasonal water variability may influence single-scene dates.",
        inference_fn=infer_temporal_change,
        metadata={"default_window": "2018-2025"},
    )
)
