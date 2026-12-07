"""Direct modular spatial analysis endpoints."""

from __future__ import annotations

from typing import Any, Literal

from fastapi import APIRouter
from pydantic import BaseModel, Field

from app.config import settings
from app.providers.demo_chennai import DemoChennaiSatelliteProvider, DemoChennaiVectorProvider
from app.providers.osm_overpass import OSMOverpassProvider
from app.providers.overture import OvertureMapsProvider
from app.providers.satellite_stac import PlanetaryComputerSTACProvider
from app.schemas.geometry import GeometrySelection
from app.spatial.engine import (
    calculate_building_density,
    calculate_flood_exposure,
    calculate_historical_landcover_change,
    calculate_nearest_waterbody,
    find_nearby_amenities,
)

router = APIRouter(prefix="/api/spatial", tags=["Spatial Engine"])


class SpatialBaseRequest(BaseModel):
    selection: GeometrySelection
    mode_override: Literal["auto", "live", "demo"] | None = None
    start_year: int = Field(default=2018, ge=2015, le=2026)
    end_year: int = Field(default=2025, ge=2015, le=2026)


def _get_vectors(selection: GeometrySelection, mode_override: str | None) -> tuple[Any, dict[str, Any]]:
    poly = selection.to_analysis_polygon()
    mode = mode_override or settings.geoai_mode
    if mode == "demo":
        return poly, {"vec": DemoChennaiVectorProvider().fetch_region_vectors(poly), "overture": []}
    vec = OSMOverpassProvider().fetch_region_vectors(poly)
    ov = OvertureMapsProvider().fetch_buildings_and_places(poly)
    return poly, {"vec": vec, "overture": ov.get("buildings", [])}


@router.post("/building-density")
def endpoint_building_density(req: SpatialBaseRequest) -> dict[str, Any]:
    poly, data = _get_vectors(req.selection, req.mode_override)
    vec = data["vec"]
    res = calculate_building_density(
        poly,
        vec.buildings,
        overture_buildings=data["overture"],
        source_label=vec.provenance.source,
        data_timestamp=vec.provenance.data_timestamp,
    )
    res.pop("features", None)
    return {"result": res, "provenance": vec.provenance.model_dump()}


@router.post("/nearby-facilities")
def endpoint_nearby_facilities(req: SpatialBaseRequest) -> dict[str, Any]:
    poly, data = _get_vectors(req.selection, req.mode_override)
    vec = data["vec"]
    res = find_nearby_amenities(
        poly,
        vec.amenities,
        radius_m=req.selection.radius_m,
        source_label=vec.provenance.source,
        data_timestamp=vec.provenance.data_timestamp,
    )
    return {"result": res, "provenance": vec.provenance.model_dump()}


@router.post("/historical-landcover")
def endpoint_historical_landcover(req: SpatialBaseRequest) -> dict[str, Any]:
    poly = req.selection.to_analysis_polygon()
    mode = req.mode_override or settings.geoai_mode
    if mode == "demo":
        raster = DemoChennaiSatelliteProvider().fetch_demo_rasters(poly, req.start_year, req.end_year)
    else:
        raster = PlanetaryComputerSTACProvider().fetch_optical_and_terrain(poly, req.start_year, req.end_year)
    res = calculate_historical_landcover_change(raster, req.start_year, req.end_year)
    return {"result": res, "provenance": raster.provenance.model_dump()}


@router.post("/flood-analysis")
def endpoint_flood_analysis(req: SpatialBaseRequest) -> dict[str, Any]:
    poly, data = _get_vectors(req.selection, req.mode_override)
    vec = data["vec"]
    wb = calculate_nearest_waterbody(poly, vec.waterbodies)
    mode = req.mode_override or settings.geoai_mode
    if mode == "demo":
        raster = DemoChennaiSatelliteProvider().fetch_demo_rasters(poly, req.start_year, req.end_year)
    else:
        raster = PlanetaryComputerSTACProvider().fetch_optical_and_terrain(poly, req.start_year, req.end_year)
    flood = calculate_flood_exposure(raster, nearest_waterbody_m=wb.get("min_distance_m"))
    return {
        "result": flood,
        "nearest_waterbody": wb.get("nearest_waterbody"),
        "provenance": [vec.provenance.model_dump(), raster.provenance.model_dump()],
    }
