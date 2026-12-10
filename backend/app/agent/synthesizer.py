"""Evidence-grounded answer synthesizer, structured report builder, and PDF exporter."""

from __future__ import annotations

import io
import json
from typing import Any

from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import getSampleStyleSheet
from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer

from app.agent.ai_gateway import call_gateway_chat
from app.config import settings
from app.db.store import store
from app.schemas.analysis import AnalysisResult, CompositeAssessment, ScoreComponent
from app.schemas.planner import QueryPlan


def build_composite_assessment(plan: QueryPlan, metrics: dict[str, Any]) -> CompositeAssessment | None:
    """Compute a transparent, weight-disclosed suitability indicator for property or business queries."""
    if plan.query_type not in ("property_suitability", "business_intelligence"):
        return None

    components: list[ScoreComponent] = []

    if plan.query_type == "property_suitability":
        flood = metrics.get("flood_exposure", {})
        if flood.get("available"):
            susc = float(flood.get("mean_susceptibility_index", 0.5))
            norm = round(max(0.0, (1.0 - susc) * 100.0), 1)
            components.append(ScoreComponent(factor="Flood Resilience (Terrain + SAR proxy)", weight=0.35, raw_value=f"Susceptibility {susc:.2f} ({flood.get('susceptibility_band')})", normalized_score=norm))
        else:
            components.append(ScoreComponent(factor="Flood Resilience", weight=0.35, raw_value="Unavailable", normalized_score=0.0, available=False))

        chg = metrics.get("landcover_change", {})
        if chg.get("available"):
            w2b = float(chg.get("transitions_pct", {}).get("potential_water_to_builtup_pct", 0.0))
            norm = round(max(0.0, 100.0 - w2b * 4.0), 1)
            components.append(ScoreComponent(factor="Historical Water Stability", weight=0.25, raw_value=f"{w2b}% potential water->built conversion", normalized_score=norm))
        else:
            components.append(ScoreComponent(factor="Historical Water Stability", weight=0.25, raw_value="Unavailable", normalized_score=0.0, available=False))

        fac = metrics.get("nearby_amenities", {})
        schools = fac.get("schools", {}).get("count", 0)
        hospitals = fac.get("hospitals", {}).get("count", 0)
        fac_score = min(100.0, schools * 15.0 + hospitals * 20.0)
        components.append(ScoreComponent(factor="Essential Amenities (Schools & Hospitals)", weight=0.20, raw_value=f"{schools} schools, {hospitals} hospitals", normalized_score=round(fac_score, 1)))

        road = metrics.get("road_accessibility", {})
        density = float(road.get("road_density_km_per_km2", 0.0))
        road_score = min(100.0, density * 12.0)
        components.append(ScoreComponent(factor="Road Accessibility", weight=0.20, raw_value=f"{density} km/km² ({road.get('accessibility_tier')})", normalized_score=round(road_score, 1)))
        title = "Exploratory Residential Plot Suitability Index"
    else:
        bldg = metrics.get("building_density", {})
        dens = float(bldg.get("building_density_per_km2", 0.0))
        demand_score = min(100.0, dens / 8.0)
        components.append(ScoreComponent(factor="Residential/Built Demand Density", weight=0.35, raw_value=f"{dens} buildings/km²", normalized_score=round(demand_score, 1)))

        fac = metrics.get("nearby_amenities", {})
        target = plan.target_business_type or "shop"
        bucket_key = {"pharmacy": "pharmacies", "hospital": "hospitals", "school": "schools"}.get(target, "shops")
        rivals = int(fac.get(bucket_key, {}).get("count", 0))
        comp_score = max(10.0, 100.0 - rivals * 18.0)
        components.append(ScoreComponent(factor=f"Competitor Headroom ({bucket_key})", weight=0.25, raw_value=f"{rivals} existing {bucket_key} nearby", normalized_score=round(comp_score, 1)))

        road = metrics.get("road_accessibility", {})
        road_dens = float(road.get("road_density_km_per_km2", 0.0))
        components.append(ScoreComponent(factor="Street Visibility & Access", weight=0.20, raw_value=f"{road_dens} km/km²", normalized_score=round(min(100.0, road_dens * 12.0), 1)))

        flood = metrics.get("flood_exposure", {})
        if flood.get("available"):
            susc = float(flood.get("mean_susceptibility_index", 0.5))
            components.append(ScoreComponent(factor="Flood Safety for Ground-Floor Retail", weight=0.20, raw_value=f"Susceptibility {susc:.2f}", normalized_score=round(max(0.0, (1.0 - susc) * 100.0), 1)))
        else:
            components.append(ScoreComponent(factor="Flood Safety", weight=0.20, raw_value="Unavailable", normalized_score=0.0, available=False))
        title = f"Exploratory Commercial Site Index ({target.title()})"

    avail_weights = sum(c.weight for c in components if c.available)
    avail_pct = round(avail_weights * 100.0, 1)
    overall = round(sum(c.weight * c.normalized_score for c in components if c.available) / avail_weights, 1) if avail_weights > 0 else None

    return CompositeAssessment(
        title=title,
        overall_score=overall,
        methodology="Weighted linear normalization over available spatial & GeoAI indicators.",
        components=components,
        data_availability_pct=avail_pct,
        confidence_note=(
            "Full indicator coverage available."
            if avail_pct >= 99.0
            else f"Partial data coverage ({avail_pct}% weight available); score re-normalized over available layers only."
        ),
    )


def build_structured_report(
    geometry_summary: dict[str, Any],
    metrics: dict[str, Any],
    mode: str,
) -> dict[str, Any]:
    """Build structured sections matching Section 9 of the architecture specification."""
    area = metrics.get("area", geometry_summary)
    bldg = metrics.get("building_density", {})
    lc = metrics.get("landcover", {})
    chg = metrics.get("landcover_change", {})
    elev = metrics.get("elevation", {})
    slope = metrics.get("slope", {})
    wb = metrics.get("waterbody_proximity", {})
    flood = metrics.get("flood_exposure", {})
    landslide = metrics.get("landslide_susceptibility", {})
    road = metrics.get("road_accessibility", {})
    fac = metrics.get("nearby_amenities", {})

    positives: list[str] = []
    risks: list[str] = []
    missing: list[str] = []

    if mode == "DEMONSTRATION":
        missing.append("Running in DEMONSTRATION MODE (illustrative Chennai test dataset, not live satellite/OSM telemetry).")

    if flood.get("available"):
        band = flood.get("susceptibility_band", "Unknown")
        if band == "High":
            risks.append(f"Modelled flood susceptibility is High (mean index {flood.get('mean_susceptibility_index')}, {flood.get('modelled_high_susceptibility_pct')}% high-risk area).")
        elif band == "Low":
            positives.append(f"Modelled terrain-SAR flood susceptibility is Low (mean index {flood.get('mean_susceptibility_index')}).")
    elif "flood_exposure" in metrics:
        missing.append("Satellite/DEM flood exposure data unavailable for this query.")

    if landslide.get("available"):
        l_band = landslide.get("susceptibility_band", "Unknown")
        hi_pct = landslide.get("high_susceptibility_pct", 0.0)
        exp_roads = landslide.get("exposed_roads_km_high_risk", 0.0)
        if l_band == "High":
            risks.append(
                f"Modelled landslide susceptibility is High ({hi_pct}% high-risk terrain, {exp_roads} km of roads exposed)."
            )
        elif l_band == "Moderate":
            risks.append(
                f"Modelled landslide susceptibility is Moderate ({hi_pct}% high-risk terrain, mean index {landslide.get('mean_susceptibility_index')})."
            )
        else:
            positives.append(
                f"Modelled landslide susceptibility is Low (mean index {landslide.get('mean_susceptibility_index')}, mean slope {landslide.get('mean_slope_deg_30m')}°)."
            )
        if not landslide.get("within_vagamon_training_domain"):
            missing.append(landslide.get("transferability_note", "Cross-region inference is uncalibrated for local rainfall/lithology."))
    elif "landslide_susceptibility" in metrics:
        missing.append("DEM elevation unavailable for landslide susceptibility modelling.")

    if chg.get("available"):
        w2b = chg.get("transitions_pct", {}).get("potential_water_to_builtup_pct", 0.0)
        if w2b >= 3.0:
            risks.append(f"{w2b}% of the analyzed area shows potential historical water-associated to built-up conversion.")
        else:
            positives.append(f"Low potential water-to-built-up conversion ({w2b}%) in the analyzed window.")

    if wb:
        dist = wb.get("min_distance_m")
        if wb.get("intersects_mapped_waterbody"):
            risks.append("Selected boundary intersects a mapped waterbody or drainage channel.")
        elif dist is not None and dist < 250:
            risks.append(f"Close proximity ({dist} m) to mapped waterbody: {wb.get('nearest_waterbody', {}).get('name')}.")
        elif dist is not None:
            positives.append(f"Nearest mapped waterbody is {dist} m away ({wb.get('nearest_waterbody', {}).get('name')}).")

    if road:
        if road.get("accessibility_tier") == "High":
            positives.append(f"High road accessibility ({road.get('road_density_km_per_km2')} km/km², nearest major road {road.get('nearest_major_road_m')} m).")
        elif road.get("road_segments_count", 0) == 0:
            missing.append("No road segments returned in vector source; could reflect sparse OSM coverage rather than zero physical roads.")

    if fac:
        s_cnt = fac.get("schools", {}).get("count", 0)
        h_cnt = fac.get("hospitals", {}).get("count", 0)
        if s_cnt > 0 or h_cnt > 0:
            positives.append(f"Nearby essential facilities: {s_cnt} school(s) and {h_cnt} hospital/clinic(s) within {fac.get('radius_m')} m.")
        else:
            missing.append("Zero schools/hospitals found in vector source within search radius (verify whether OSM coverage is incomplete).")

    return {
        "location_overview": {
            "area_km2": area.get("area_km2"),
            "area_hectares": area.get("area_hectares"),
            "utm_epsg": area.get("utm_epsg"),
            "building_count": bldg.get("building_count"),
            "building_density_per_km2": bldg.get("building_density_per_km2"),
            "surrounding_landcover_pct": lc.get("class_percentages") if lc.get("available") else None,
        },
        "historical_land_intelligence": {
            "start_year": chg.get("start_year"),
            "end_year": chg.get("end_year"),
            "transitions_pct": chg.get("transitions_pct") if chg.get("available") else None,
            "mean_ndvi_delta": chg.get("mean_ndvi_delta") if chg.get("available") else None,
            "note": chg.get("terminology_note"),
        },
        "environmental_analysis": {
            "elevation_m": elev if elev.get("available") else None,
            "slope_deg": {k: v for k, v in slope.items() if k != "slope_grid"} if slope.get("available") else None,
            "nearest_waterbody": wb.get("nearest_waterbody"),
            "observed_historical_inundation_pct": flood.get("observed_historical_inundation_pct") if flood.get("available") else None,
            "modelled_flood_susceptibility": flood.get("susceptibility_band") if flood.get("available") else None,
            "landslide_susceptibility": {
                k: v for k, v in landslide.items() if k not in ("susc_grid_4326", "high_susceptibility_polygons")
            } if landslide.get("available") else None,
        },
        "accessibility": {
            "nearest_road_m": road.get("nearest_road_m"),
            "nearest_major_road_m": road.get("nearest_major_road_m"),
            "road_density_km_per_km2": road.get("road_density_km_per_km2"),
            "schools_count": fac.get("schools", {}).get("count") if fac else None,
            "hospitals_count": fac.get("hospitals", {}).get("count") if fac else None,
            "pharmacies_count": fac.get("pharmacies", {}).get("count") if fac else None,
            "shops_count": fac.get("shops", {}).get("count") if fac else None,
        },
        "summary": {
            "positive_indicators": positives,
            "risk_indicators": risks,
            "missing_information": missing,
            "recommended_further_checks": [
                "Verify survey number and FMB / A-Register waterbody classification on TamilNilam / TNGIS.",
                "Inspect multi-year high-resolution imagery and consult local residents on peak monsoon stagnation.",
                "Conduct physical site survey before financial or legal commitment.",
            ],
        },
    }


def synthesize_explanation(
    question: str,
    mode: str,
    plan: QueryPlan,
    report: dict[str, Any],
    composite: CompositeAssessment | None,
    provenance_list: list[dict[str, Any]],
    history: list[dict[str, str]] | None = None,
) -> str:
    """Generate a precise, evidence-backed explanation via Gemini using spatial evidence and chat history."""
    evidence_bundle = {
        "mode": mode,
        "question": question,
        "conversation_history": (history or [])[-6:],
        "query_type": plan.query_type,
        "structured_report": report,
        "composite_assessment": composite.model_dump() if composite else None,
        "sources": [
            {
                "source": p["source"],
                "period": p["observation_period"],
                "method": p["method"],
                "mode": p["mode"],
                "limitation": p["confidence_or_limitation"],
            }
            for p in provenance_list
        ],
    }

    system_rules = (
        "You are GeoAI, a senior Geospatial & Terrain Intelligence advisor. Write a crisp, executive-ready, "
        "decision-oriented brief grounded strictly in the provided spatial evidence and conversation context.\n"
        "Strict formatting & quality rules:\n"
        "1. Start with a 2-sentence Executive Verdict giving a clear recommendation and the single most important number.\n"
        "2. Organize findings under short clean section headings (e.g., Built Environment, Terrain & Hazard, Infrastructure & Access, Key Guidance) with concise bullet points.\n"
        "3. Use plain clean text without unnecessary symbols: NEVER wrap labels in backticks, NEVER write raw asterisks in the middle of phrases, and use clean Unicode units (km², ha, m, °, buildings/km²).\n"
        "4. NEVER expose internal technical phrases like 'JSON payload', 'schema', 'API failed', 'Null', or snake_case key names. State missing checks naturally (e.g., 'Street-level pharmacy tags were incomplete in OpenStreetMap for this query').\n"
        "5. When landslide susceptibility is included: contrast regional mean vs localized steep scarps (>30°), highlight Safe vs Danger/Caution buildings and exposed road km, and end with 2 concrete drainage/retaining-wall precautions.\n"
        "6. Distinguish missing vector coverage from verified zero counts, note DEMONSTRATION mode or cross-region calibration limits when applicable, and state briefly that GeoAI is advisory rather than statutory clearance."
    )

    if settings.ai_gateway_configured:
        gw_text = call_gateway_chat(
            system_rules,
            f"EVIDENCE:\n{json.dumps(evidence_bundle, default=str)}",
            json_mode=False,
        )
        if gw_text:
            return gw_text

    if settings.gemini_configured:
        try:
            from google import genai

            client = genai.Client(api_key=settings.gemini_api_key)
            prompt = f"{system_rules}\n\nEVIDENCE:\n{json.dumps(evidence_bundle, default=str)}"
            resp = client.models.generate_content(model=settings.gemini_model, contents=prompt)
            if resp.text:
                return resp.text.strip()
        except Exception:
            pass

    # Deterministic evidence-grounded synthesis
    ov = report["location_overview"]
    env = report["environmental_analysis"]
    acc = report["accessibility"]
    hist = report["historical_land_intelligence"]
    summ = report["summary"]

    lines = [
        f"**Execution Mode:** `{mode}` | **Query Category:** `{plan.query_type}`",
        f"**Analyzed Region:** {ov.get('area_km2')} km² ({ov.get('area_hectares')} ha, projected via `EPSG:{ov.get('utm_epsg')}`).",
    ]
    if ov.get("building_count") is not None:
        lines.append(
            f"**Built Environment:** {ov['building_count']} deduplicated building footprints "
            f"({ov.get('building_density_per_km2')} buildings/km²)."
        )
    if env.get("elevation_m"):
        el = env["elevation_m"]
        lines.append(f"**Terrain:** Elevation ranges from {el['min_m']} m to {el['max_m']} m (mean {el['mean_m']} m).")
    if env.get("modelled_flood_susceptibility"):
        lines.append(
            f"**Flood & Water Context:** Modelled susceptibility is **{env['modelled_flood_susceptibility']}** "
            f"(observed historical water indicator: {env.get('observed_historical_inundation_pct')}%)."
        )
    if env.get("landslide_susceptibility"):
        ls = env["landslide_susceptibility"]
        danger_cnt = int(ls.get("exposed_buildings_high_risk", 0) or 0) + int(ls.get("exposed_buildings_moderate_risk", 0) or 0)
        safe_cnt = int(ls.get("safe_buildings_count", 0) or 0)
        lines.append(
            f"**Landslide & Terrain Intelligence (`{ls.get('model_name')}`):** Overall risk is **{ls.get('susceptibility_band')}** "
            f"(mean {ls.get('mean_susceptibility_index')}, localized peak **{ls.get('max_susceptibility_index')}**; "
            f"High: {ls.get('high_susceptibility_pct')}%, Moderate: {ls.get('moderate_susceptibility_pct')}%, Low: {ls.get('low_susceptibility_pct')}%). "
            f"30m UTM mean slope {ls.get('mean_slope_deg_30m')}° (max {ls.get('max_slope_deg_30m')}°); "
            f"Exposure: **{ls.get('exposed_roads_km_high_risk')} km** of roads in high-risk zones, "
            f"**{danger_cnt}** buildings in caution/danger zones (`p >= 0.35`) vs **{safe_cnt}** in safe low-risk ground (`p < 0.35`)."
        )
        lines.append(
            "**Actionable Terrain Guidance:** Avoid siting structures or cutting slopes on localized escarpments exceeding 30° without retaining walls and lined stormwater drainage; verify district hazard zonation on site."
        )
    if hist.get("transitions_pct"):
        tr = hist["transitions_pct"]
        lines.append(
            f"**Historical Change ({hist.get('start_year')}–{hist.get('end_year')}):** "
            f"{tr.get('potential_water_to_builtup_pct')}% potential water-associated to built-up conversion; "
            f"mean NDVI delta {hist.get('mean_ndvi_delta')}."
        )
    if acc.get("schools_count") is not None or acc.get("hospitals_count") is not None:
        lines.append(
            f"**Nearby Facilities & Access:** {acc.get('schools_count', 0)} schools, "
            f"{acc.get('hospitals_count', 0)} hospitals/clinics, {acc.get('pharmacies_count', 0)} pharmacies, "
            f"road density {acc.get('road_density_km_per_km2')} km/km²."
        )
    if composite and composite.overall_score is not None:
        lines.append(
            f"**{composite.title}:** **{composite.overall_score}/100** "
            f"(data availability: {composite.data_availability_pct}%). *{composite.disclaimer}*"
        )
    if summ["risk_indicators"]:
        lines.append("**Key Risk Indicators:** " + " ".join(summ["risk_indicators"]))
    if summ["missing_information"]:
        lines.append("**Data Notes & Limitations:** " + " ".join(summ["missing_information"]))

    return "\n\n".join(lines)


def answer_followup_from_rag(
    question: str,
    conversation_id: str,
    session_data: dict[str, Any],
    history: list[dict[str, str]] | None = None,
) -> str:
    """Answer follow-up turns via Hybrid Spatial RAG (Session Memory + PostGIS spatial_rag_evidence)."""
    latest_res = session_data.get("latest_result") or {}
    prior_msgs = history or session_data.get("messages") or []
    sel_geom = ((session_data.get("latest_selection") or latest_res.get("selection") or {}).get("geometry"))
    nearby_evidence = store.query_spatial_rag_evidence(sel_geom, limit=3)

    rag_payload = {
        "conversation_id": conversation_id,
        "follow_up_question": question,
        "recent_conversation_turns": prior_msgs[-8:],
        "nearby_postgis_rag_evidence": nearby_evidence,
        "previous_analysis": {
            "mode": latest_res.get("mode"),
            "geometry_summary": latest_res.get("geometry_summary"),
            "structured_report": latest_res.get("structured_report"),
            "composite_assessment": latest_res.get("composite_assessment"),
            "metrics": latest_res.get("metrics"),
            "provenance": latest_res.get("provenance"),
        },
    }
    rules = (
        "You are GeoAI answering a follow-up question via Hybrid Spatial RAG (session evidence + nearby PostGIS spatial memory).\n"
        "Rules:\n"
        "1. Lead with a direct, precise answer grounded strictly in the stored session & PostGIS evidence.\n"
        "2. Cite exact metrics, units (km², ha, m, °), CRS, and source datasets cleanly without internal technical jargon (never mention 'JSON payload', 'schema', or 'Null').\n"
        "3. Use clean headings and short bullets without stray markdown symbols or LaTeX math.\n"
        "4. If a requested factor wasn't computed in the stored analysis, clearly recommend running that specific check on the active polygon."
    )
    if settings.gemini_configured:
        try:
            from google import genai

            client = genai.Client(api_key=settings.gemini_api_key)
            resp = client.models.generate_content(
                model=settings.gemini_model,
                contents=f"{rules}\n\nSESSION_EVIDENCE:\n{json.dumps(rag_payload, default=str)}",
            )
            if resp.text:
                return resp.text.strip()
        except Exception:
            pass

    # Deterministic RAG fallback summarizing stored evidence cleanly
    rep = latest_res.get("structured_report") or {}
    ov = rep.get("location_overview") or {}
    env = rep.get("environmental_analysis") or {}
    acc = rep.get("accessibility") or {}
    parts = [
        f"**Session Memory (`{conversation_id}` — No Model Re-run):** Based on the analyzed **{ov.get('area_km2')} km²** region (`EPSG:{ov.get('utm_epsg')}`):",
    ]
    if env.get("landslide_susceptibility"):
        ls = env["landslide_susceptibility"]
        parts.append(
            f"• **Landslide Risk:** {ls.get('susceptibility_band')} (mean {ls.get('mean_susceptibility_index')}, peak {ls.get('max_susceptibility_index')}); "
            f"{ls.get('high_susceptibility_pct')}% High, {ls.get('moderate_susceptibility_pct')}% Moderate, {ls.get('low_susceptibility_pct')}% Low; "
            f"{ls.get('exposed_buildings_high_risk')} high-risk & {ls.get('exposed_buildings_moderate_risk', 0)} moderate-risk buildings vs {ls.get('safe_buildings_count', 0)} safe buildings."
        )
    if ov.get("building_count") is not None:
        parts.append(f"• **Buildings & Access:** {ov.get('building_count')} buildings ({ov.get('building_density_per_km2')}/km²), road density {acc.get('road_density_km_per_km2')} km/km², {acc.get('schools_count', 0)} schools, {acc.get('hospitals_count', 0)} hospitals.")
    if latest_res.get("explanation"):
        parts.append("• **Prior Summary Context:** " + latest_res["explanation"].split("\n")[0])
    return "\n\n".join(parts)


def export_analysis_pdf(result: AnalysisResult) -> bytes:
    """Render an AnalysisResult into a clean downloadable PDF report."""
    buf = io.BytesIO()
    doc = SimpleDocTemplate(buf, pagesize=A4, title=f"GeoAI Report {result.analysis_id}")
    styles = getSampleStyleSheet()
    story: list[Any] = [
        Paragraph("GeoAI — Spatial Intelligence Assistant Report", styles["Title"]),
        Spacer(1, 8),
        Paragraph(f"<b>Analysis ID:</b> {result.analysis_id} | <b>Mode:</b> {result.mode}", styles["Normal"]),
        Paragraph(f"<b>Question:</b> {result.question}", styles["Normal"]),
        Paragraph(f"<b>Generated At:</b> {result.created_at}", styles["Normal"]),
        Spacer(1, 12),
        Paragraph("Executive Summary", styles["Heading2"]),
    ]

    for para in result.explanation.split("\n\n"):
        clean = para.replace("**", "").replace("`", "")
        story.append(Paragraph(clean, styles["Normal"]))
        story.append(Spacer(1, 6))

    story.append(Spacer(1, 10))
    story.append(Paragraph("Structured Indicators", styles["Heading2"]))
    for section, payload in result.structured_report.items():
        story.append(Paragraph(f"<b>{section.replace('_', ' ').title()}:</b> {json.dumps(payload, default=str)}", styles["Normal"]))
        story.append(Spacer(1, 4))

    story.append(Spacer(1, 10))
    story.append(Paragraph("Data Sources & Provenance", styles["Heading2"]))
    for p in result.provenance:
        story.append(
            Paragraph(
                f"• <b>{p.source}</b> ({p.mode}) — Period: {p.observation_period} | Limitations: {p.confidence_or_limitation}",
                styles["Normal"],
            )
        )
        story.append(Spacer(1, 4))

    doc.build(story)
    return buf.getvalue()
