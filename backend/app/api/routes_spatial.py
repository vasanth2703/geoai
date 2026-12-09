"""Direct modular spatial analysis endpoints."""

from __future__ import annotations

from typing import Any, Literal

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field

from app.config import settings
from app.db.store import store
from app.geoai.compliance import ComplianceViolationError
from app.geoai.sam2_guardrail import ClientGeoTIFFValidationRequest, validate_client_geotiff_request
from app.providers.demo_chennai import DemoChennaiSatelliteProvider, DemoChennaiVectorProvider
from app.providers.ms_buildings import MicrosoftBuildingsProvider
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
        return poly, {"vec": DemoChennaiVectorProvider().fetch_region_vectors(poly), "overture": [], "ms_buildings": []}
    vec = None
    try:
        vec = OSMOverpassProvider().fetch_region_vectors(poly)
    except Exception:
        vec = None
    ov = OvertureMapsProvider().fetch_buildings_and_places(poly)
    ms = MicrosoftBuildingsProvider().fetch_buildings(poly)
    return poly, {"vec": vec, "overture": ov.get("buildings", []), "ms_buildings": ms.get("buildings", [])}


@router.post("/building-density")
def endpoint_building_density(req: SpatialBaseRequest) -> dict[str, Any]:
    poly, data = _get_vectors(req.selection, req.mode_override)
    vec = data["vec"]
    ov_res = OvertureMapsProvider().fetch_buildings_and_places(poly) if vec is None else None
    fallback_prov = vec.provenance if vec is not None else ov_res["provenance"]
    res = calculate_building_density(
        poly,
        vec.buildings if vec is not None else [],
        overture_buildings=data["overture"],
        ms_buildings=data["ms_buildings"],
        source_label=fallback_prov.source,
        data_timestamp=fallback_prov.data_timestamp,
    )
    res.pop("features", None)
    return {"result": res, "provenance": fallback_prov.model_dump()}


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


@router.post("/sam2/validate-geotiff")
def validate_sam2_geotiff(req: ClientGeoTIFFValidationRequest) -> dict[str, Any]:
    """Validate strict client-owned GeoTIFF provenance before any future SAM 2 execution."""
    import uuid

    audit_id = f"audit_{uuid.uuid4().hex[:10]}"
    source_ref = (req.geotiff_path or req.s3_object_key or "").strip()
    try:
        report = validate_client_geotiff_request(req)
        store.record_imagery_audit(
            audit_id=audit_id,
            owner_organization=req.owner_organization,
            ownership_attestation=req.ownership_attestation,
            capture_source=req.capture_source,
            source_ref=report["source_ref"],
            compliant=True,
            sha256=report.get("sha256"),
            crs=report.get("crs"),
        )
        return {"audit_id": audit_id, **report}
    except ComplianceViolationError as exc:
        store.record_imagery_audit(
            audit_id=audit_id,
            owner_organization=req.owner_organization,
            ownership_attestation=req.ownership_attestation,
            capture_source=req.capture_source,
            source_ref=source_ref,
            compliant=False,
            rejection_reason=str(exc),
        )
        raise HTTPException(status_code=403, detail=str(exc)) from exc
    except FileNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc


@router.post("/sam2/detect")
def run_sam2_geotiff_detection(req: ClientGeoTIFFValidationRequest) -> dict[str, Any]:
    """Gated SAM 2 inference endpoint: strictly blocked unless client-owned imagery & GPU runner enabled."""
    validation = validate_sam2_geotiff(req)
    if not settings.enable_sam2_geotiff:
        raise HTTPException(
            status_code=501,
            detail=(
                "Client GeoTIFF compliance validation passed, but GEOAI_ENABLE_SAM2=false in this deployment. "
                "Vector footprints use Overture Maps + Microsoft ML Building Footprints."
            ),
        )
    return {
        "status": "ready",
        "audit_id": validation["audit_id"],
        "message": "Client-owned GeoTIFF verified for SAM 2 execution.",
    }
