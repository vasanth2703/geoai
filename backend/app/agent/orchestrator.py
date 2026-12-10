"""Controlled Spatial Tool-Calling Orchestrator + Async Job Runner + Spatial RAG."""

from __future__ import annotations

import gc
import threading
import uuid
from datetime import datetime, timezone
from typing import Any

from app.agent.planner import create_query_plan
from app.agent.synthesizer import (
    build_composite_assessment,
    build_structured_report,
    synthesize_explanation,
)
from app.config import settings
from app.db.store import store
from app.providers.alphaearth import AlphaEarthEmbeddingProvider
from app.providers.base import RasterProviderResult, VectorProviderResult
from app.providers.demo_chennai import DemoChennaiSatelliteProvider, DemoChennaiVectorProvider
from app.providers.ms_buildings import MicrosoftBuildingsProvider
from app.providers.osm_overpass import OSMOverpassProvider
from app.providers.overture import OvertureMapsProvider
from app.providers.satellite_stac import PlanetaryComputerSTACProvider
from app.schemas.analysis import (
    AnalysisResult,
    AnalysisStage,
    DataProvenance,
    ExecuteRequest,
    MapOverlayLayer,
)
from app.schemas.geometry import GeometrySelection
from app.schemas.planner import QueryPlan
from app.spatial.regions import match_target_region
from app.spatial.engine import (
    calculate_building_density,
    calculate_elevation_statistics,
    calculate_flood_exposure,
    calculate_geometry_area,
    calculate_historical_landcover_change,
    calculate_landcover_statistics,
    calculate_landslide_susceptibility,
    calculate_nearest_waterbody,
    calculate_road_accessibility,
    calculate_slope,
    compare_selected_regions,
    find_nearby_amenities,
    generate_geojson_overlay,
    generate_raster_image_overlay,
    generate_rgb_image_overlay,
)


def _initial_stages() -> list[dict[str, str]]:
    return [
        AnalysisStage(name="Query Understanding & Planning", status="pending").model_dump(),
        AnalysisStage(name="Vector Data Retrieval (OSM / Overture)", status="pending").model_dump(),
        AnalysisStage(name="Satellite & DEM Retrieval", status="pending").model_dump(),
        AnalysisStage(name="GeoAI Model Inference & GIS Processing", status="pending").model_dump(),
        AnalysisStage(name="Validation & Report Synthesis", status="pending").model_dump(),
    ]


def _update_stage(stages: list[dict[str, str]], idx: int, status: str, detail: str = "") -> None:
    stages[idx]["status"] = status
    stages[idx]["detail"] = detail


def _sample_for_map(features: list[dict[str, Any]], max_count: int = 4000) -> list[dict[str, Any]]:
    """Uniformly stride features when large regions exceed WebGL vector budgets so boxes cover the whole AOI."""
    n = len(features)
    if n <= max_count:
        return features
    step = n / max_count
    return [features[int(i * step)] for i in range(max_count)]


def _needs_satellite(plan: QueryPlan) -> bool:
    sat_analyses = {"historical_water", "flood_exposure", "landslide_susceptibility", "elevation", "landcover", "landcover_change", "vegetation_change"}
    return any(a in sat_analyses for a in plan.required_analyses)


def _run_region_pipeline(
    selection: GeometrySelection,
    plan: QueryPlan,
    mode: str,
    stages: list[dict[str, str]] | None = None,
    job_id: str | None = None,
    question: str = "",
) -> tuple[dict[str, Any], list[MapOverlayLayer], list[DataProvenance], str]:
    """Execute controlled spatial and GeoAI tools for a single geometry."""
    poly = selection.to_analysis_polygon()
    area_info = calculate_geometry_area(poly)
    metrics: dict[str, Any] = {"area": area_info}
    overlays: list[MapOverlayLayer] = []
    provenance_list: list[DataProvenance] = []

    osm_provider = OSMOverpassProvider()
    overture_provider = OvertureMapsProvider()
    ms_provider = MicrosoftBuildingsProvider()
    stac_provider = PlanetaryComputerSTACProvider()
    alpha_provider = AlphaEarthEmbeddingProvider()
    demo_vec = DemoChennaiVectorProvider()
    demo_sat = DemoChennaiSatelliteProvider()

    # Stage 2: Vector retrieval
    if stages and job_id:
        _update_stage(stages, 1, "running", "Querying OSM/Overture vector providers...")
        store.upsert_job(job_id, "running", 30, "Vector Data Retrieval", stages, question)

    reqs = set(plan.required_analyses)
    need_buildings = "building_density" in reqs or "business_suitability" in reqs or "landslide_susceptibility" in reqs
    need_roads = "road_accessibility" in reqs or "business_suitability" in reqs or "landslide_susceptibility" in reqs
    need_amenities = "nearby_amenities" in reqs or "business_suitability" in reqs or "landslide_susceptibility" in reqs
    need_water = "waterbody_proximity" in reqs or "flood_exposure" in reqs or "historical_water" in reqs

    vector_res: VectorProviderResult | None = None
    vec_mode = "DEMONSTRATION" if mode == "demo" else "UNAVAILABLE"
    if mode == "demo":
        vector_res = demo_vec.fetch_region_vectors(poly)
    elif need_buildings or need_roads or need_amenities or need_water:
        try:
            vector_res = osm_provider.fetch_region_vectors(
                poly,
                include_buildings=need_buildings,
                include_roads=need_roads,
                include_amenities=need_amenities,
                include_water=need_water,
            )
            vec_mode = "LIVE"
        except Exception as exc:
            provenance_list.append(
                DataProvenance(
                    source="OpenStreetMap Overpass API",
                    observation_period="Attempted live request",
                    geographic_coverage=f"BBox {poly.bounds}",
                    method="Overpass query",
                    confidence_or_limitation=f"Overpass unavailable ({exc}); vector layers missing.",
                    mode="LIVE",
                )
            )

    overture_res = overture_provider.fetch_buildings_and_places(poly) if mode != "demo" else {"available": False, "buildings": [], "places": []}
    if overture_res.get("available"):
        provenance_list.append(overture_res["provenance"])

    ms_res = (
        ms_provider.fetch_buildings(poly)
        if (mode != "demo" and need_buildings)
        else {"available": False, "buildings": []}
    )
    if ms_res.get("available"):
        provenance_list.append(ms_res["provenance"])

    if vector_res:
        provenance_list.append(vector_res.provenance)

    has_precomputed_buildings = bool(overture_res.get("buildings") or ms_res.get("buildings"))
    if stages and job_id:
        vec_stage_label = (
            f"Vector source: {vec_mode}"
            if vector_res
            else ("Vector source: Overture/MS Cached (OSM Overpass unavailable)" if has_precomputed_buildings else "Vector source: Unavailable")
        )
        _update_stage(stages, 1, "completed", vec_stage_label)

    # Stage 3: Satellite retrieval (ONLY if plan requires satellite/DEM)
    raster_res: RasterProviderResult | None = None
    sat_mode = "SKIPPED"
    if _needs_satellite(plan):
        if stages and job_id:
            _update_stage(stages, 2, "running", "Retrieving Sentinel/DEM observations...")
            store.upsert_job(job_id, "running", 55, "Satellite & DEM Retrieval", stages, question)

        if mode == "demo":
            raster_res = demo_sat.fetch_demo_rasters(poly, plan.time_period.start_year, plan.time_period.end_year)
            sat_mode = "DEMONSTRATION"
        else:
            raster_res = stac_provider.fetch_optical_and_terrain(poly, plan.time_period.start_year, plan.time_period.end_year)
            sat_mode = "LIVE" if raster_res.available else "UNAVAILABLE"
            alpha_status = alpha_provider.fetch_embeddings_summary(poly, plan.time_period.start_year, plan.time_period.end_year)
            if not alpha_status["available"]:
                provenance_list.append(alpha_status["provenance"])

        provenance_list.append(raster_res.provenance)
        if stages and job_id:
            _update_stage(stages, 2, "completed" if raster_res.available else "failed", f"Satellite status: {sat_mode}")
    elif stages:
        _update_stage(stages, 2, "skipped", "Skipped raster models for pure vector query.")

    # Stage 4: Controlled GIS & GeoAI Execution
    if stages and job_id:
        _update_stage(stages, 3, "running", "Running GeoAI models & UTM spatial calculations...")
        store.upsert_job(job_id, "running", 78, "GeoAI Model Inference & GIS Processing", stages, question)

    reqs = set(plan.required_analyses)
    ndbi_arr = raster_res.bands.get("ndbi_end") if (raster_res and raster_res.available) else None
    fused_bldg_features: list[dict[str, Any]] | None = None

    if ("building_density" in reqs or "business_suitability" in reqs or "landslide_susceptibility" in reqs) and (
        vector_res is not None or has_precomputed_buildings
    ):
        bldg_prov = (
            vector_res.provenance
            if vector_res
            else (overture_res.get("provenance") if overture_res.get("available") else ms_res.get("provenance"))
        )
        source_parts = []
        if vector_res is not None:
            source_parts.append(vector_res.provenance.source)
        if overture_res.get("available"):
            source_parts.append("Overture Maps (ODbL)")
        if ms_res.get("available"):
            source_parts.append("Microsoft Global ML Buildings (CDLA-Permissive-2.0)")
        combined_source = " + ".join(source_parts) or "Vector Cache"

        bldg_res = calculate_building_density(
            poly,
            vector_res.buildings if vector_res else [],
            overture_buildings=overture_res.get("buildings", []),
            ms_buildings=ms_res.get("buildings", []),
            ndbi=ndbi_arr,
            source_label=combined_source,
            data_timestamp=(bldg_prov.data_timestamp if bldg_prov else None),
        )
        if vector_res is None:
            bldg_res["partial_source_note"] = (
                "OpenStreetMap Overpass API was unavailable for this query; "
                "building count reflects Overture Maps + Microsoft Global ML pre-cached footprints only."
            )
        fused_bldg_features = bldg_res.pop("features", [])
        metrics["building_density"] = bldg_res
        if fused_bldg_features and ("building_density" in reqs or "business_suitability" in reqs) and bldg_prov is not None:
            show_bldg_default = "landslide_susceptibility" not in reqs
            osm_feats = [f for f in fused_bldg_features if f.get("properties", {}).get("dedup_source") == "osm"]
            ov_feats = [f for f in fused_bldg_features if f.get("properties", {}).get("dedup_source") == "overture"]
            ms_feats = [f for f in fused_bldg_features if f.get("properties", {}).get("dedup_source") == "ms_buildings"]

            if osm_feats:
                osm_sampled = _sample_for_map(osm_feats, 1500)
                lbl = f"Buildings — OSM ({len(osm_feats):,})" + (f" [{len(osm_sampled):,} shown]" if len(osm_sampled) < len(osm_feats) else "")
                overlays.append(
                    generate_geojson_overlay("buildings", lbl, "vector", "#0f766e", osm_sampled, bldg_prov, visible=show_bldg_default)
                )
            if ov_feats:
                ov_sampled = _sample_for_map(ov_feats, 1500)
                ov_prov = overture_res.get("provenance") or bldg_prov
                lbl = f"Buildings — Overture Maps ({len(ov_feats):,})" + (f" [{len(ov_sampled):,} shown]" if len(ov_sampled) < len(ov_feats) else "")
                overlays.append(
                    generate_geojson_overlay("buildings_overture", lbl, "vector", "#0284c7", ov_sampled, ov_prov, visible=show_bldg_default)
                )
            if ms_feats:
                ms_sampled = _sample_for_map(ms_feats, 1500)
                ms_prov = ms_res.get("provenance") or bldg_prov
                lbl = f"Buildings — Microsoft ML ({len(ms_feats):,})" + (f" [{len(ms_sampled):,} shown]" if len(ms_sampled) < len(ms_feats) else "")
                overlays.append(
                    generate_geojson_overlay("buildings_ms", lbl, "vector", "#7c3aed", ms_sampled, ms_prov, visible=show_bldg_default)
                )

    if ("nearby_amenities" in reqs or "business_suitability" in reqs):
        if vector_res is not None:
            fac_res = find_nearby_amenities(
                poly,
                vector_res.amenities,
                radius_m=plan.analysis_radius_m,
                source_label=vector_res.provenance.source,
                data_timestamp=vector_res.provenance.data_timestamp,
                vector_available=True,
            )
            fac_features = fac_res.pop("features", [])
            metrics["nearby_amenities"] = fac_res
            if fac_features:
                overlays.append(
                    generate_geojson_overlay("amenities", "Nearby Facilities (Schools/Hospitals/Shops)", "vector", "#0284c7", fac_features, vector_res.provenance, visible=True)
                )
        else:
            metrics["nearby_amenities"] = {"data_available": False, "error": "Vector provider unavailable."}

    if "waterbody_proximity" in reqs or "flood_exposure" in reqs or "historical_water" in reqs:
        if vector_res is not None:
            wb_res = calculate_nearest_waterbody(poly, vector_res.waterbodies, max_search_m=max(3000.0, plan.analysis_radius_m))
            wb_features = wb_res.pop("features", [])
            metrics["waterbody_proximity"] = wb_res
            if wb_features:
                overlays.append(
                    generate_geojson_overlay("waterbodies", "Mapped Waterbodies & Channels", "vector", "#0ea5e9", wb_features, vector_res.provenance, visible=True)
                )

    if "road_accessibility" in reqs or "business_suitability" in reqs:
        if vector_res is not None:
            road_res = calculate_road_accessibility(poly, vector_res.roads)
            road_features = road_res.pop("features", [])
            metrics["road_accessibility"] = road_res
            if road_features:
                overlays.append(
                    generate_geojson_overlay("roads", "Road Network", "vector", "#f59e0b", road_features[:250], vector_res.provenance, visible=False)
                )

    if raster_res is not None:
        if raster_res.available and "ndvi_end" in raster_res.bands:
            bbox = poly.bounds
            b = raster_res.bands
            if "b02_end" in b and "b03_end" in b and "b04_end" in b:
                overlays.append(
                    generate_rgb_image_overlay(
                        "raster_rgb",
                        f"Sentinel-2 True-Color RGB ({plan.time_period.end_year})",
                        "#0ea5e9",
                        b["b04_end"],
                        b["b03_end"],
                        b["b02_end"],
                        bbox,
                        raster_res.provenance,
                        visible=("historical_water" in reqs or "flood_exposure" in reqs or ("landcover" in reqs and "vegetation_change" not in reqs)),
                    )
                )
            if "vegetation_change" in reqs or "landcover" in reqs or "landcover_change" in reqs:
                overlays.append(
                    generate_raster_image_overlay(
                        "raster_ndvi",
                        f"Sentinel-2 NDVI Band Visual ({plan.time_period.end_year})",
                        "#16a34a",
                        b["ndvi_end"],
                        bbox,
                        "ndvi",
                        -0.1,
                        0.75,
                        raster_res.provenance,
                        visible=("vegetation_change" in reqs or "landcover" in reqs),
                    )
                )
            if "historical_water" in reqs or "flood_exposure" in reqs:
                overlays.append(
                    generate_raster_image_overlay(
                        "raster_water_prob",
                        f"Sentinel-2 MNDWI Water Visual ({plan.time_period.end_year})",
                        "#0284c7",
                        b["water_prob_end"],
                        bbox,
                        "water",
                        0.0,
                        1.0,
                        raster_res.provenance,
                        visible=("historical_water" in reqs),
                    )
                )
            if "elevation_m" in b and ("elevation" in reqs or "landslide_susceptibility" in reqs or "flood_exposure" in reqs):
                overlays.append(
                    generate_raster_image_overlay(
                        "raster_elevation",
                        "Copernicus DEM Elevation Visual (m)",
                        "#ca8a04",
                        b["elevation_m"],
                        bbox,
                        "elevation",
                        float(b["elevation_m"].min()),
                        float(b["elevation_m"].max()),
                        raster_res.provenance,
                        visible=("elevation" in reqs and "flood_exposure" not in reqs and "landslide_susceptibility" not in reqs),
                    )
                )
            if "sar_vv_db" in b and ("flood_exposure" in reqs or "historical_water" in reqs):
                overlays.append(
                    generate_raster_image_overlay(
                        "raster_sar",
                        "Sentinel-1 SAR Backscatter (VV dB)",
                        "#9333ea",
                        -b["sar_vv_db"],
                        bbox,
                        "sar",
                        5.0,
                        22.0,
                        raster_res.provenance,
                        visible=False,
                    )
                )

        if "elevation" in reqs or "flood_exposure" in reqs:
            metrics["elevation"] = calculate_elevation_statistics(raster_res)
            slope_res = calculate_slope(raster_res)
            metrics["slope"] = {k: v for k, v in slope_res.items() if k != "slope_grid"}

        if "landcover" in reqs or "historical_water" in reqs:
            lc_res = calculate_landcover_statistics(raster_res)
            water_polys = lc_res.pop("water_polygons", [])
            metrics["landcover"] = lc_res
            if water_polys:
                overlays.append(
                    generate_geojson_overlay("sat_water", "Satellite Water-Associated Mask", "raster_derived", "#2563eb", water_polys, raster_res.provenance, visible=True)
                )

        if "landcover_change" in reqs or "vegetation_change" in reqs or "historical_water" in reqs:
            chg_res = calculate_historical_landcover_change(raster_res, plan.time_period.start_year, plan.time_period.end_year)
            conv_feats = chg_res.pop("potential_water_conversion_features", [])
            metrics["landcover_change"] = chg_res
            if conv_feats:
                overlays.append(
                    generate_geojson_overlay(
                        "water_conversion",
                        f"Potential Water->Built Conversion ({plan.time_period.start_year}–{plan.time_period.end_year})",
                        "raster_derived",
                        "#dc2626",
                        conv_feats,
                        raster_res.provenance,
                        visible=True,
                    )
                )

        if "flood_exposure" in reqs:
            nearest_wb_m = metrics.get("waterbody_proximity", {}).get("min_distance_m")
            flood_res = calculate_flood_exposure(raster_res, nearest_waterbody_m=nearest_wb_m)
            flood_feats = flood_res.pop("high_susceptibility_polygons", [])
            metrics["flood_exposure"] = flood_res
            if flood_feats:
                overlays.append(
                    generate_geojson_overlay(
                        "flood_susceptibility",
                        "Modelled Flood Susceptibility Zones",
                        "raster_derived",
                        "#ea580c",
                        flood_feats,
                        raster_res.provenance,
                        visible=True,
                    )
                )

        if "landslide_susceptibility" in reqs:
            ls_res = calculate_landslide_susceptibility(
                poly,
                raster_res,
                roads=vector_res.roads if vector_res else None,
                buildings=fused_bldg_features if fused_bldg_features is not None else (vector_res.buildings if vector_res else None),
                amenities=vector_res.amenities if vector_res else None,
            )
            ls_grid = ls_res.pop("susc_grid_4326", None)
            ls_polys = ls_res.pop("high_susceptibility_polygons", [])
            danger_bldgs = ls_res.pop("danger_buildings_features", [])
            safe_bldgs = ls_res.pop("safe_buildings_features", [])
            metrics["landslide_susceptibility"] = ls_res
            if ls_grid is not None and ls_res.get("available"):
                overlays.append(
                    generate_raster_image_overlay(
                        "raster_landslide",
                        "Landslide Susceptibility (RF Model, 30m UTM)",
                        "#dc2626",
                        ls_grid,
                        poly.bounds,
                        "landslide",
                        0.0,
                        1.0,
                        raster_res.provenance,
                        visible=True,
                    )
                )
            if ls_polys:
                overlays.append(
                    generate_geojson_overlay(
                        "landslide_zones",
                        "High Landslide Susceptibility Zones (p >= 0.65)",
                        "raster_derived",
                        "#b91c1c",
                        ls_polys,
                        raster_res.provenance,
                        visible=True,
                    )
                )
            if safe_bldgs:
                overlays.append(
                    generate_geojson_overlay(
                        "buildings_safe",
                        f"Safe-Zone Buildings (Low Risk, {len(safe_bldgs)})",
                        "vector",
                        "#10b981",
                        safe_bldgs,
                        vector_res.provenance if vector_res else raster_res.provenance,
                        visible=True,
                    )
                )
            if danger_bldgs:
                overlays.append(
                    generate_geojson_overlay(
                        "buildings_danger",
                        f"Danger/Caution Buildings (p >= 0.35, {len(danger_bldgs)})",
                        "vector",
                        "#ef4444",
                        danger_bldgs,
                        vector_res.provenance if vector_res else raster_res.provenance,
                        visible=True,
                    )
                )

    # Determine honest overall mode label (never mislabel a failed LIVE request as DEMONSTRATION)
    if mode == "demo":
        overall_mode = "DEMONSTRATION"
    else:
        overall_mode = "LIVE"

    # Release large intermediate raster/vector buffers promptly on constrained hosts (Render 512MB)
    gc.collect()
    return metrics, overlays, provenance_list, overall_mode


def _build_unique_title(request: ExecuteRequest, plan: QueryPlan, metrics: dict[str, Any]) -> str:
    """Create a distinct, human-readable title combining region, headline finding, and timestamp."""
    poly = request.selection.to_analysis_polygon()
    matched = match_target_region(poly)
    raw_label = (request.selection.label or (matched["name"] if matched else "") or "").strip()
    if raw_label:
        region_part = raw_label.split("—")[0].split(":")[0].strip()[:28]
    else:
        c = poly.centroid
        region_part = f"{c.y:.2f}°N, {c.x:.2f}°E"

    topic = plan.query_type.replace("_", " ").title()
    ls = metrics.get("landslide_susceptibility") or {}
    bldg = metrics.get("building_density") or {}
    if ls.get("available"):
        topic = f"Landslide ({ls.get('susceptibility_band')}, {ls.get('mean_susceptibility_index')})"
    elif bldg.get("building_count") is not None and "building_density" in plan.required_analyses:
        topic = f"Buildings ({int(bldg['building_count']):,})"
    elif metrics.get("flood_exposure", {}).get("available"):
        topic = f"Flood Risk ({metrics['flood_exposure'].get('susceptibility_band')})"
    elif metrics.get("nearby_amenities", {}).get("data_available"):
        fac = metrics["nearby_amenities"]
        topic = f"Facilities ({fac.get('schools', {}).get('count', 0)}S / {fac.get('hospitals', {}).get('count', 0)}H)"

    stamp = datetime.now(timezone.utc).strftime("%d %b %H:%M")
    return f"{region_part} — {topic} · {stamp}"


def execute_analysis_sync(request: ExecuteRequest, job_id: str | None = None) -> AnalysisResult:
    """Synchronous execution used by both async background jobs and direct tests."""
    effective_mode = request.mode_override or settings.geoai_mode
    if effective_mode == "auto":
        effective_mode = "live"

    stages = _initial_stages()
    if job_id:
        _update_stage(stages, 0, "running", "Understanding spatial intent with planner...")
        store.upsert_job(job_id, "running", 12, "Query Understanding & Planning", stages, request.question)

    plan = request.plan or create_query_plan(
        request.question,
        request.selection,
        has_comparison=request.comparison_selection is not None,
        history=request.history,
    )
    if job_id:
        _update_stage(stages, 0, "completed", f"Planned {len(plan.required_analyses)} analyses ({plan.planner_mode}).")

    cache_key = store.make_cache_key(
        {
            "cache_version": "v9_webp_rag_unique_titles",
            "q": request.question,
            "sel": request.selection.model_dump(),
            "cmp": request.comparison_selection.model_dump() if request.comparison_selection else None,
            "mode": effective_mode,
            "plan": plan.model_dump(),
        }
    )
    cached = store.get_cached(cache_key)
    if cached and not request.history and (not settings.gemini_configured or cached.get("plan", {}).get("planner_mode") == "gemini"):
        result = AnalysisResult.model_validate(cached)
        if result.selection is None:
            result.selection = request.selection
        if request.conversation_id:
            result.conversation_id = request.conversation_id
            store.save_conversation_turn(
                request.conversation_id,
                request.question,
                result.explanation,
                selection=request.selection.model_dump(),
                result=result.model_dump(),
            )
        if job_id:
            result.analysis_id = job_id
            unique_title = _build_unique_title(request, plan, result.metrics)
            for i in range(len(stages)):
                _update_stage(stages, i, "completed", "Served from spatial cache.")
            store.upsert_job(
                job_id,
                "completed",
                100,
                "Completed (Cached)",
                stages,
                request.question,
                result=result.model_dump(),
                geometry_geojson=request.selection.geometry.model_dump(),
                title=unique_title,
            )
        return result

    if cached:
        cached_res = AnalysisResult.model_validate(cached)
        metrics = cached_res.metrics
        overlays = cached_res.overlays
        provenance_list = cached_res.provenance
        overall_mode = cached_res.mode
    else:
        metrics, overlays, provenance_list, overall_mode = _run_region_pipeline(
            request.selection, plan, effective_mode, stages=stages, job_id=job_id, question=request.question
        )

        if request.comparison_selection is not None:
            cmp_metrics, _, _, _ = _run_region_pipeline(request.comparison_selection, plan, effective_mode)
            metrics["region_comparison"] = compare_selected_regions(
                request.selection.label or "Region A",
                metrics,
                request.comparison_selection.label or "Region B",
                cmp_metrics,
            )

    if job_id:
        _update_stage(stages, 3, "completed", f"Generated {len(overlays)} validated overlays.")
        _update_stage(stages, 4, "running", "Synthesizing evidence-backed report...")
        store.upsert_job(job_id, "running", 92, "Validation & Report Synthesis", stages, request.question)

    geom_summary = metrics.get("area", {})
    report = build_structured_report(geom_summary, metrics, overall_mode)
    composite = build_composite_assessment(plan, metrics)
    prov_dicts = [p.model_dump() for p in provenance_list]
    explanation = synthesize_explanation(
        request.question,
        overall_mode,
        plan,
        report,
        composite,
        prov_dicts,
        history=request.history,
    )

    analysis_id = job_id or f"geo_{uuid.uuid4().hex[:10]}"
    result = AnalysisResult(
        analysis_id=analysis_id,
        conversation_id=request.conversation_id,
        question=request.question,
        selection=request.selection,
        mode=overall_mode,  # type: ignore[arg-type]
        plan=plan,
        geometry_summary=geom_summary,
        metrics=metrics,
        overlays=overlays,
        provenance=provenance_list,
        structured_report=report,
        composite_assessment=composite,
        explanation=explanation,
    )

    store.set_cached(cache_key, result.model_dump())
    unique_title = _build_unique_title(request, plan, metrics)
    store.save_spatial_rag_evidence(
        evidence_id=analysis_id,
        city=(request.selection.label or "india")[:64],
        title=unique_title,
        summary=explanation[:1400],
        metadata={"query_type": plan.query_type, "mode": overall_mode, "area_km2": geom_summary.get("area_km2")},
        selection_geojson=request.selection.geometry.model_dump(),
    )
    if request.conversation_id:
        store.save_conversation_turn(
            request.conversation_id,
            request.question,
            result.explanation,
            selection=request.selection.model_dump(),
            result=result.model_dump(),
        )
    if job_id:
        _update_stage(stages, 4, "completed", "Analysis complete.")
        store.upsert_job(
            job_id,
            "completed",
            100,
            "Completed",
            stages,
            request.question,
            result=result.model_dump(),
            geometry_geojson=request.selection.geometry.model_dump(),
            title=unique_title,
        )
    return result


def start_async_analysis(request: ExecuteRequest, job_id: str | None = None) -> str:
    """Queue an analysis job and execute in a background worker thread."""
    job_id = job_id or f"job_{uuid.uuid4().hex[:10]}"
    stages = _initial_stages()
    store.upsert_job(
        job_id,
        "queued",
        5,
        "Queued",
        stages,
        request.question,
        geometry_geojson=request.selection.geometry.model_dump(),
    )

    def _worker() -> None:
        try:
            execute_analysis_sync(request, job_id=job_id)
        except Exception as exc:
            store.upsert_job(job_id, "failed", 100, "Failed", stages, request.question, error=str(exc))

    threading.Thread(target=_worker, daemon=True).start()
    return job_id
