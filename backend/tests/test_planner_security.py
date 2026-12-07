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
