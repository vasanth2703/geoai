"""Model 5: Multi-Factor Flood Susceptibility & Inundation Exposure Analysis."""

from __future__ import annotations

from typing import Any

import numpy as np

from app.geoai.registry import GeoAIModelSpec, registry
from app.geoai.waterbody import _mask_to_polygons


def infer_flood_exposure(
    elevation_m: np.ndarray,
    slope_deg: np.ndarray,
    water_prob_historical: np.ndarray,
    water_prob_recent: np.ndarray,
    lon_grid: np.ndarray,
    lat_grid: np.ndarray,
    nearest_waterbody_m: float | None = None,
    sar_vv_db: np.ndarray | None = None,
) -> dict[str, Any]:
    """
    Distinguish observed historical inundation indicators from modelled terrain-based flood susceptibility.
    Does not treat dark SAR pixels or low elevation in isolation as definitive flood risk.
    """
    # 1. Observed historical / recent water-associated persistence
    observed_inundation_mask = (water_prob_historical >= 0.45) | (water_prob_recent >= 0.50)
    if sar_vv_db is not None:
        # Guard against smooth roads/shadows by requiring flat low terrain alongside low SAR backscatter
        sar_dark = (sar_vv_db <= -15.0) & (slope_deg <= 2.5) & (elevation_m <= np.percentile(elevation_m, 45))
        observed_inundation_mask = observed_inundation_mask | sar_dark

    # 2. Modelled flood susceptibility index (0..1) combining low relative elevation, flat slope, and water persistence
    elev_p10 = float(np.percentile(elevation_m, 10))
    elev_p90 = max(float(np.percentile(elevation_m, 90)), elev_p10 + 1.0)
    low_elev_score = np.clip(1.0 - (elevation_m - elev_p10) / (elev_p90 - elev_p10), 0.0, 1.0)
    flat_slope_score = np.clip(1.0 - slope_deg / 5.0, 0.0, 1.0)
    prox_factor = 1.0 if (nearest_waterbody_m is not None and nearest_waterbody_m < 500.0) else 0.7

    susceptibility = np.clip(
        0.40 * low_elev_score + 0.25 * flat_slope_score + 0.35 * np.maximum(water_prob_historical, water_prob_recent) * prox_factor,
        0.0,
        1.0,
    )

    high_risk_mask = susceptibility >= 0.62
    high_risk_pct = round(float(np.mean(high_risk_mask) * 100.0), 2)
    observed_pct = round(float(np.mean(observed_inundation_mask) * 100.0), 2)
    mean_susc = round(float(np.mean(susceptibility)), 3)

    risk_band = "High" if (mean_susc >= 0.58 or high_risk_pct >= 25.0) else ("Moderate" if mean_susc >= 0.35 else "Low")
    flood_polygons = _mask_to_polygons(high_risk_mask, lon_grid, lat_grid, max_polys=40)
    for feat in flood_polygons:
        feat["properties"]["risk_class"] = "Modelled high flood susceptibility"

    return {
        "model_name": "flood_sar_dem_susceptibility",
        "version": "0.1.0",
        "observed_historical_inundation_pct": observed_pct,
        "modelled_high_susceptibility_pct": high_risk_pct,
        "mean_susceptibility_index": mean_susc,
        "susceptibility_band": risk_band,
        "current_flood_status": "Not observed in real time (uses archived/demo satellite observations only).",
        "high_susceptibility_polygons": flood_polygons,
        "limitations": (
            "Modelled susceptibility index combines DEM terrain, slope, and archived optical/SAR water indicators; "
            "it is not a calibrated hydrodynamic flood forecast or statutory flood-zone certificate."
        ),
    }


registry.register(
    GeoAIModelSpec(
        name="flood_sar_dem_susceptibility",
        version="0.1.0",
        description="Combines SAR dark-water filtering (with slope/elevation guards), DEM terrain, and historical water persistence.",
        input_requirements=["elevation_m", "slope_deg", "water_prob_historical", "water_prob_recent", "optional sar_vv_db"],
        output_schema={"observed_historical_inundation_pct": "float", "modelled_high_susceptibility_pct": "float", "susceptibility_band": "str"},
        validation_info="Heuristic multi-factor susceptibility index; distinguishes observed historical water from modelled susceptibility.",
        inference_fn=infer_flood_exposure,
        metadata={"weights": {"low_elevation": 0.40, "flat_slope": 0.25, "water_persistence": 0.35}},
    )
)
