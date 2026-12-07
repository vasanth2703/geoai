"""Gemini LLM query understanding + strict JSON QueryPlan validation with deterministic fallback."""

from __future__ import annotations

import json
import re
from typing import Any

from app.agent.ai_gateway import call_gateway_chat
from app.config import settings
from app.schemas.geometry import GeometrySelection
from app.schemas.planner import APPROVED_TOOL_REGISTRY, QueryPlan, TimePeriod

PLANNER_SYSTEM_PROMPT = f"""
You are the Spatial Query Planner for GeoAI — Spatial Intelligence Assistant.
Convert the user's question and selected geometry into a STRICT JSON object matching this schema:
{{
  "query_type": "property_suitability" | "business_intelligence" | "environmental_intelligence" | "vector_proximity" | "terrain_flood" | "region_comparison" | "general_spatial",
  "geometry_type": "Point" | "Circle" | "Polygon" | "MultiPolygon",
  "analysis_radius_m": number (50..10000),
  "required_analyses": list of 1..12 items from [
    "historical_water", "flood_exposure", "landslide_susceptibility", "building_density", "nearby_amenities",
    "elevation", "road_accessibility", "landcover", "landcover_change",
    "vegetation_change", "business_suitability", "waterbody_proximity", "region_comparison"
  ],
  "target_business_type": string or null (e.g. "pharmacy", "grocery", "clinic", "school"),
  "time_period": {{"start_year": int (2015..2026), "end_year": int (2015..2026)}},
  "output_format": ["statistics", "map_layers", "explanation", "report"],
  "reasoning_summary": short explanation of why these analyses were selected
}}

Rules:
- For simple vector questions (e.g., "how many hospitals within 2 km"), ONLY select vector analyses like "nearby_amenities" or "waterbody_proximity". Do NOT activate satellite models unnecessarily.
- For landslide, slope failure, hillslope instability, terrain hazard, or Vagamon queries, include "landslide_susceptibility", "elevation", "road_accessibility", "building_density", "nearby_amenities".
- For residential plot suitability, include "historical_water", "flood_exposure", "elevation", "waterbody_proximity", "building_density", "nearby_amenities", "road_accessibility".
- Default time_period when user does not specify years: {{"start_year": 2018, "end_year": 2025}}.
- Approved tools available downstream: {list(APPROVED_TOOL_REGISTRY.keys())}
- Return ONLY raw JSON without markdown fences.
""".strip()


def _extract_radius_m(question: str, default_radius_m: float) -> float:
    m_km = re.search(r"(\d+(?:\.\d+)?)\s*(?:km|kilometer|kilometre)", question.lower())
    if m_km:
        return min(max(float(m_km.group(1)) * 1000.0, 50.0), 10000.0)
    m_m = re.search(r"(\d+(?:\.\d+)?)\s*(?:m|meter|metre)\b", question.lower())
    if m_m:
        return min(max(float(m_m.group(1)), 50.0), 10000.0)
    return min(max(default_radius_m, 50.0), 10000.0)


def _extract_years(question: str) -> TimePeriod:
    years = sorted({int(y) for y in re.findall(r"\b(201[5-9]|202[0-6])\b", question)})
    if len(years) >= 2:
        return TimePeriod(start_year=years[0], end_year=years[-1])
    if len(years) == 1:
        y = years[0]
        return TimePeriod(start_year=y, end_year=2025 if y < 2025 else y)
    return TimePeriod(start_year=2018, end_year=2025)


def _deterministic_plan(
    question: str, selection: GeometrySelection, has_comparison: bool = False
) -> QueryPlan:
    q = question.lower()
    radius_m = _extract_radius_m(question, selection.radius_m)
    time_period = _extract_years(question)
    geom_type_map = {"point": "Point", "circle": "Circle", "polygon": "Polygon"}
    gtype = geom_type_map.get(selection.selection_mode, selection.geometry.type)

    if has_comparison or "compare" in q:
        return QueryPlan(
            query_type="region_comparison",
            geometry_type=gtype,  # type: ignore[arg-type]
            analysis_radius_m=radius_m,
            required_analyses=[
                "region_comparison",
                "building_density",
                "nearby_amenities",
                "elevation",
                "waterbody_proximity",
                "flood_exposure",
            ],
            time_period=time_period,
            planner_mode="deterministic_fallback",
            reasoning_summary="Selected multi-factor region comparison across density, facilities, terrain, and flood indicators.",
        )

    # Business intelligence / commercial site selection
    biz_match = re.search(r"\b(pharmacy|pharmacies|medical|grocery|supermarket|clinic|hospital|cafe|restaurant|shop|store)\b", q)
    if biz_match or any(k in q for k in ("open a", "business", "competition", "competing", "retail", "commercial")):
        btype = biz_match.group(1) if biz_match else "shop"
        if btype in ("pharmacies", "medical"):
            btype = "pharmacy"
        elif btype in ("grocery", "supermarket", "store"):
            btype = "shop"
        elif btype == "clinic":
            btype = "hospital"
        return QueryPlan(
            query_type="business_intelligence",
            geometry_type=gtype,  # type: ignore[arg-type]
            analysis_radius_m=radius_m,
            required_analyses=[
                "business_suitability",
                "building_density",
                "nearby_amenities",
                "road_accessibility",
                "flood_exposure",
            ],
            target_business_type=btype,
            time_period=time_period,
            planner_mode="deterministic_fallback",
            reasoning_summary=f"Activated demand density, competitor saturation ({btype}), road access, and flood safety checks.",
        )

    # Pure vector proximity questions (do NOT run heavy satellite models unnecessarily)
    is_pure_amenity = any(k in q for k in ("how many", "find nearby", "nearby", "within")) and any(
        k in q for k in ("hospital", "school", "pharmacy", "pharmacies", "shop", "waterbod", "lake", "pond", "road")
    )
    if is_pure_amenity and not any(k in q for k in ("buy", "residential", "plot", "flood", "vegetation", "land cover", "landcover", "urban", "2018", "elevation")):
        reqs: list[Any] = []
        if any(k in q for k in ("hospital", "school", "pharmacy", "pharmacies", "shop", "facilit", "amenit")):
            reqs.append("nearby_amenities")
        if any(k in q for k in ("waterbod", "lake", "pond", "river", "marsh")):
            reqs.append("waterbody_proximity")
        if any(k in q for k in ("building", "density")):
            reqs.append("building_density")
        if any(k in q for k in ("road", "access")):
            reqs.append("road_accessibility")
        if not reqs:
            reqs = ["nearby_amenities"]
        return QueryPlan(
            query_type="vector_proximity",
            geometry_type=gtype,  # type: ignore[arg-type]
            analysis_radius_m=radius_m,
            required_analyses=reqs,
            time_period=time_period,
            planner_mode="deterministic_fallback",
            reasoning_summary="Pure vector proximity question detected; skipped unnecessary satellite raster models.",
        )

    # Residential / property suitability
    if any(k in q for k in ("buy", "plot", "residential", "home", "house", "suitable", "property", "apartment")):
        return QueryPlan(
            query_type="property_suitability",
            geometry_type=gtype,  # type: ignore[arg-type]
            analysis_radius_m=radius_m,
            required_analyses=[
                "historical_water",
                "flood_exposure",
                "elevation",
                "waterbody_proximity",
                "building_density",
                "nearby_amenities",
                "road_accessibility",
            ],
            time_period=time_period,
            planner_mode="deterministic_fallback",
            reasoning_summary="Property suitability requires historical water, flood exposure, elevation, density, facilities, and access.",
        )

    # Environmental / temporal change intelligence
    if any(k in q for k in ("vegetation", "ndvi", "urban", "2018", "transition", "land cover", "land-cover", "landcover", "historical water", "previously a waterbody", "wetland")):
        reqs = ["landcover", "landcover_change", "historical_water"]
        if "vegetation" in q:
            reqs.append("vegetation_change")
        return QueryPlan(
            query_type="environmental_intelligence",
            geometry_type=gtype,  # type: ignore[arg-type]
            analysis_radius_m=radius_m,
            required_analyses=reqs,
            time_period=time_period,
            planner_mode="deterministic_fallback",
            reasoning_summary="Activated multi-year satellite land-cover, historical water, and transition detection.",
        )

    # Landslide susceptibility & hillslope terrain risk
    if any(k in q for k in ("landslide", "landslip", "mudslide", "slope failure", "hillslope", "hill slope", "vagamon", "terrain stability")):
        reqs: list[Any] = ["landslide_susceptibility", "elevation", "road_accessibility", "building_density", "nearby_amenities"]
        if any(k in q for k in ("flood", "rain", "water")):
            reqs.append("flood_exposure")
        return QueryPlan(
            query_type="terrain_flood",
            geometry_type=gtype,  # type: ignore[arg-type]
            analysis_radius_m=radius_m,
            required_analyses=reqs,
            time_period=time_period,
            planner_mode="deterministic_fallback",
            reasoning_summary="Activated Vagamon-calibrated 30m UTM Random Forest landslide susceptibility, DEM terrain derivatives, and road/building exposure.",
        )

    # Flood / elevation focused
    if any(k in q for k in ("flood", "inundat", "waterlog", "elevation", "slope", "terrain")):
        return QueryPlan(
            query_type="terrain_flood",
            geometry_type=gtype,  # type: ignore[arg-type]
            analysis_radius_m=radius_m,
            required_analyses=["elevation", "waterbody_proximity", "flood_exposure", "historical_water"],
            time_period=time_period,
            planner_mode="deterministic_fallback",
            reasoning_summary="Activated DEM elevation, slope, waterbody proximity, and SAR/terrain flood exposure.",
        )

    # General spatial summary
    return QueryPlan(
        query_type="general_spatial",
        geometry_type=gtype,  # type: ignore[arg-type]
        analysis_radius_m=radius_m,
        required_analyses=[
            "building_density",
            "nearby_amenities",
            "waterbody_proximity",
            "road_accessibility",
            "landcover",
            "elevation",
        ],
        time_period=time_period,
        planner_mode="deterministic_fallback",
        reasoning_summary="General spatial overview combining vector features, land cover, and elevation.",
    )


def create_query_plan(
    question: str,
    selection: GeometrySelection,
    has_comparison: bool = False,
    history: list[dict[str, str]] | None = None,
) -> QueryPlan:
    """Use Neon AI Gateway or Gemini structured planning when available; validate strictly."""
    user_payload = {
        "question": question,
        "conversation_history": (history or [])[-6:],
        "geometry_type": selection.geometry.type,
        "selection_mode": selection.selection_mode,
        "default_radius_m": selection.radius_m,
        "has_comparison_geometry": has_comparison,
    }

    if settings.ai_gateway_configured:
        raw_gw = call_gateway_chat(PLANNER_SYSTEM_PROMPT, json.dumps(user_payload), json_mode=True)
        if raw_gw:
            try:
                parsed = json.loads(raw_gw)
                parsed["planner_mode"] = "gemini"
                return QueryPlan.model_validate(parsed)
            except Exception:
                pass

    if not settings.gemini_configured:
        return _deterministic_plan(question, selection, has_comparison=has_comparison)

    try:
        from google import genai
        from google.genai import types

        client = genai.Client(api_key=settings.gemini_api_key)
        response = client.models.generate_content(
            model=settings.gemini_model,
            contents=f"{PLANNER_SYSTEM_PROMPT}\n\nINPUT:\n{json.dumps(user_payload)}",
            config=types.GenerateContentConfig(
                temperature=0.1,
                response_mime_type="application/json",
            ),
        )
        raw_text = (response.text or "").strip()
        parsed = json.loads(raw_text)
        parsed["planner_mode"] = "gemini"
        return QueryPlan.model_validate(parsed)
    except Exception:
        return _deterministic_plan(question, selection, has_comparison=has_comparison)
