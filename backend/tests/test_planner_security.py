"""Tests for QueryPlan schema enforcement, geometry limits, and tool allowlisting."""

import pytest
from pydantic import ValidationError

from app.agent.planner import create_query_plan
from app.schemas.geometry import GeoJSONGeometry, GeometrySelection
from app.schemas.planner import APPROVED_TOOL_REGISTRY, QueryPlan


def test_pure_vector_question_skips_satellite_models():
    sel = GeometrySelection(
        geometry=GeoJSONGeometry(type="Point", coordinates=[80.2025, 12.9225]),
        radius_m=2000,
        selection_mode="point",
    )
    plan = create_query_plan("How many hospitals are within 2 km?", sel)
    assert plan.query_type == "vector_proximity"
    assert "nearby_amenities" in plan.required_analyses
    assert "flood_exposure" not in plan.required_analyses
    assert "landcover_change" not in plan.required_analyses


def test_property_question_selects_full_suite():
    sel = GeometrySelection(
        geometry=GeoJSONGeometry(type="Point", coordinates=[80.2025, 12.9225]),
        radius_m=1500,
        selection_mode="point",
    )
    plan = create_query_plan("Is this a suitable location to buy a residential plot?", sel)
    assert plan.query_type == "property_suitability"
    assert {"historical_water", "flood_exposure", "elevation", "nearby_amenities"}.issubset(set(plan.required_analyses))


def test_invalid_coordinates_and_oversized_area_rejected():
    with pytest.raises(ValidationError):
        GeoJSONGeometry(type="Point", coordinates=[250.0, 12.9])

    # Huge polygon (>100 km2 limit)
    with pytest.raises(ValidationError):
        GeoJSONGeometry(
            type="Polygon",
            coordinates=[[[79.5, 12.5], [80.5, 12.5], [80.5, 13.5], [79.5, 13.5], [79.5, 12.5]]],
        )


def test_invalid_tool_or_analysis_rejected_by_schema():
    with pytest.raises(ValidationError):
        QueryPlan(
            query_type="general_spatial",
            required_analyses=["drop_database_table"],  # type: ignore[list-item]
        )
    assert "calculate_geometry_area" in APPROVED_TOOL_REGISTRY


def test_basemap_compliance_blocks_commercial_tile_sources():
    from app.geoai.compliance import ComplianceViolationError, assert_not_restricted_basemap_source

    for bad_url in [
        "https://server.arcgisonline.com/ArcGIS/rest/services/World_Imagery/MapServer/tile/15/100/200",
        "https://tile.openstreetmap.org/14/1234/5678.png",
        "https://mt0.google.com/vt/lyrs=s&x=1&y=2&z=3",
        "https://api.mapbox.com/v4/mapbox.satellite/{z}/{x}/{y}.png",
    ]:
        with pytest.raises(ComplianceViolationError):
            assert_not_restricted_basemap_source(bad_url)

    # Open data releases are allowed
    assert_not_restricted_basemap_source("https://minedbuildings.z5.web.core.windows.net/global-buildings/dataset-links.csv")


def test_sam2_geotiff_guardrail_enforces_client_ownership(tmp_path):
    import numpy as np
    import rasterio
    from rasterio.transform import from_origin
    from app.geoai.compliance import ComplianceViolationError
    from app.geoai.sam2_guardrail import ClientGeoTIFFValidationRequest, validate_client_geotiff_request

    clean_tif = tmp_path / "client_drone_ortho.tif"
    arr = np.ones((1, 32, 32), dtype=np.uint8) * 120
    with rasterio.open(
        clean_tif,
        "w",
        driver="GTiff",
        height=32,
        width=32,
        count=1,
        dtype="uint8",
        crs="EPSG:32643",
        transform=from_origin(700000.0, 1070000.0, 0.25, 0.25),
    ) as dst:
        dst.write(arr)
        dst.update_tags(TIFFTAG_SOFTWARE="DroneDeploy Client Survey", TIFFTAG_COPYRIGHT="Client Owned 2026")

    res = validate_client_geotiff_request(
        ClientGeoTIFFValidationRequest(
            ownership_attestation="CLIENT_OWNED",
            attestation_accepted=True,
            owner_organization="GeoAI Client Survey Team",
            capture_source="drone_orthophoto",
            geotiff_path=str(clean_tif),
        )
    )
    assert res["compliant"] is True
    assert res["crs"] == "EPSG:32643"
    assert res["sha256"]

    # Reject TIFF containing restricted commercial basemap marker
    vendor_tif = tmp_path / "esri_export.tif"
    with rasterio.open(
        vendor_tif,
        "w",
        driver="GTiff",
        height=32,
        width=32,
        count=1,
        dtype="uint8",
        crs="EPSG:32643",
        transform=from_origin(700000.0, 1070000.0, 0.25, 0.25),
    ) as dst:
        dst.write(arr)
        dst.update_tags(TIFFTAG_COPYRIGHT="Esri, Maxar, Earthstar Geographics")

    with pytest.raises(ComplianceViolationError):
        validate_client_geotiff_request(
            ClientGeoTIFFValidationRequest(
                ownership_attestation="CLIENT_OWNED",
                attestation_accepted=True,
                owner_organization="Test",
                capture_source="drone_orthophoto",
                geotiff_path=str(vendor_tif),
            )
        )

    # Reject remote HTTP URLs
    with pytest.raises(ComplianceViolationError):
        validate_client_geotiff_request(
            ClientGeoTIFFValidationRequest(
                ownership_attestation="CLIENT_OWNED",
                attestation_accepted=True,
                owner_organization="Test",
                capture_source="drone_orthophoto",
                geotiff_path="https://server.arcgisonline.com/ArcGIS/rest/services/World_Imagery/MapServer/tile/1/2/3",
            )
        )
