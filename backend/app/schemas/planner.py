"""Strict QueryPlan schema and controlled geospatial tool allowlist."""

from __future__ import annotations

from typing import Literal
from pydantic import BaseModel, Field, field_validator


ApprovedAnalysisType = Literal[
    "historical_water",
    "flood_exposure",
    "landslide_susceptibility",
    "building_density",
    "nearby_amenities",
    "elevation",
    "road_accessibility",
    "landcover",
    "landcover_change",
    "vegetation_change",
    "business_suitability",
    "waterbody_proximity",
    "region_comparison",
]

ApprovedQueryCategory = Literal[
    "property_suitability",
    "business_intelligence",
    "environmental_intelligence",
    "vector_proximity",
    "terrain_flood",
    "region_comparison",
    "general_spatial",
]

ApprovedOutputFormat = Literal["statistics", "map_layers", "explanation", "report"]


APPROVED_TOOL_REGISTRY: dict[str, str] = {
    "calculate_geometry_area": "Compute geodesic/UTM area and perimeter of the selected region.",
    "create_buffer": "Generate metric UTM buffer around point or polygon.",
    "count_buildings": "Count deduplicated building footprints from OSM/Overture/GeoAI.",
    "calculate_building_density": "Calculate buildings/km² and built-up coverage ratio.",
    "find_nearby_amenities": "Retrieve nearby schools, hospitals, pharmacies, shops, transit.",
    "calculate_nearest_waterbody": "Find distance and identity of nearest lakes/tanks/streams.",
    "calculate_road_accessibility": "Compute road length density, primary road distance, intersections.",
    "calculate_landcover_statistics": "Run GeoAI land-cover classification and class percentages.",
    "calculate_historical_landcover_change": "Run multi-year change detection (2018 vs 2025).",
    "calculate_elevation_statistics": "Retrieve DEM elevation min/mean/max and relative elevation.",
    "calculate_slope": "Compute terrain slope distribution in degrees.",
    "calculate_flood_exposure": "Fuse Sentinel-1 SAR, DEM terrain, and water proximity for flood risk.",
    "calculate_landslide_susceptibility": "Run Vagamon-calibrated Random Forest landslide susceptibility & road/building exposure on 30m UTM DEM.",
    "compare_selected_regions": "Compare two selected geometries across identical metrics.",
    "generate_geojson_overlay": "Produce styled GeoJSON overlays for MapLibre visualization.",
}


class TimePeriod(BaseModel):
    start_year: int = Field(default=2018, ge=2015, le=2026)
    end_year: int = Field(default=2025, ge=2015, le=2026)

    @field_validator("end_year")
    @classmethod
    def end_not_before_start(cls, v: int, info) -> int:
        start = info.data.get("start_year", 2018)
        if v < start:
            return start
        return v


class QueryPlan(BaseModel):
    """Structured analysis plan validated before execution."""

    query_type: ApprovedQueryCategory
    geometry_type: Literal["Point", "Circle", "Polygon", "MultiPolygon"] = "Polygon"
    analysis_radius_m: float = Field(default=1000.0, ge=50.0, le=10000.0)
    required_analyses: list[ApprovedAnalysisType] = Field(min_length=1, max_length=12)
    target_business_type: str | None = Field(default=None, max_length=60)
    time_period: TimePeriod = Field(default_factory=TimePeriod)
    output_format: list[ApprovedOutputFormat] = Field(
        default_factory=lambda: ["statistics", "map_layers", "explanation", "report"]
    )
    planner_mode: Literal["gemini", "deterministic_fallback"] = "deterministic_fallback"
    reasoning_summary: str = Field(default="", max_length=500)
