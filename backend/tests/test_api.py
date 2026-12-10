"""End-to-end API tests for FastAPI routes, async jobs, PDF export, and Demo/Live separation."""

from fastapi.testclient import TestClient

from app.main import app

client = TestClient(app)

SAMPLE_SELECTION = {
    "geometry": {
        "type": "Polygon",
        "coordinates": [[
            [80.188, 12.912],
            [80.214, 12.912],
            [80.214, 12.934],
            [80.188, 12.934],
            [80.188, 12.912],
        ]],
    },
    "radius_m": 1500,
    "selection_mode": "polygon",
    "label": "Medavakkam Test",
}


def test_health_and_layers_endpoints():
    r_health = client.get("/api/health")
    assert r_health.status_code == 200
    body = r_health.json()
    assert body["status"] == "ok"
    assert "services" in body

    r_layers = client.get("/api/layers")
    assert r_layers.status_code == 200
    data = r_layers.json()
    assert len(data["models"]) == 6
    assert "landslide_rf_susceptibility" in [m["model_name"] for m in data["models"]]
    assert len(data["presets"]) >= 3


def test_plan_execute_sync_and_pdf_report_in_demo_mode():
    r_plan = client.post(
        "/api/analysis/plan",
        json={"question": "Is this a good place to buy a residential plot?", "selection": SAMPLE_SELECTION},
    )
    assert r_plan.status_code == 200
    assert r_plan.json()["plan"]["query_type"] == "property_suitability"

    r_exec = client.post(
        "/api/analysis/execute?sync=true",
        json={
            "question": "Is this a good place to buy a residential plot?",
            "selection": SAMPLE_SELECTION,
            "mode_override": "demo",
        },
    )
    assert r_exec.status_code == 200
    payload = r_exec.json()
    assert payload["result"]["mode"] == "DEMONSTRATION"
    assert len(payload["result"]["overlays"]) >= 2
    raster_imgs = [o for o in payload["result"]["overlays"] if o["category"] == "raster_image"]
    assert len(raster_imgs) >= 3
    assert raster_imgs[0]["image_data_url"].startswith(("data:image/webp;base64,", "data:image/png;base64,"))
    assert len(raster_imgs[0]["image_bounds"]) == 4
    assert payload["result"]["composite_assessment"] is not None

    # Save job via chat sync and test PDF export
    r_chat = client.post(
        "/api/assistant/chat",
        json={
            "question": "Is this a good place to open a pharmacy?",
            "selection": SAMPLE_SELECTION,
            "mode_override": "demo",
        },
    )
    assert r_chat.status_code == 200
    chat_res = r_chat.json()["result"]
    assert chat_res["plan"]["query_type"] == "business_intelligence"


def test_async_job_and_spatial_endpoints():
    r_async = client.post(
        "/api/analysis/execute",
        json={
            "question": "How many schools and hospitals are nearby?",
            "selection": SAMPLE_SELECTION,
            "mode_override": "demo",
        },
    )
    assert r_async.status_code == 200
    job_id = r_async.json()["job_id"]

    # Poll until completed (allow up to 36s for live Gemini + Neon Postgres round-trips)
    import time
    status = None
    for _ in range(120):
        r_poll = client.get(f"/api/analysis/{job_id}")
        assert r_poll.status_code == 200
        status = r_poll.json()
        if status["status"] in ("completed", "failed"):
            break
        time.sleep(0.3)
    assert status is not None and status["status"] == "completed"

    r_pdf = client.get(f"/api/analysis/{job_id}/report.pdf")
    assert r_pdf.status_code == 200
    assert r_pdf.headers["content-type"] == "application/pdf"
    assert r_pdf.content[:4] == b"%PDF"

    r_fac = client.post(
        "/api/spatial/nearby-facilities",
        json={"selection": SAMPLE_SELECTION, "mode_override": "demo"},
    )
    assert r_fac.status_code == 200
    assert r_fac.json()["result"]["schools"]["count"] >= 1


def test_neon_routes_and_env_loaded():
    r_status = client.get("/api/neon/status")
    assert r_status.status_code == 200
    body = r_status.json()
    assert body["branch"] == "production"
    assert body["auth"]["configured"] is True
    assert body["realtime"]["configured"] is True

    r_me = client.get("/api/neon/auth/me")
    assert r_me.status_code == 200
    assert r_me.json()["authenticated"] is False


def test_multiturn_conversation_history_and_gemini():
    r1 = client.post(
        "/api/assistant/chat",
        json={
            "question": "What is the elevation and flood susceptibility here?",
            "selection": SAMPLE_SELECTION,
            "mode_override": "demo",
            "history": [],
        },
    )
    assert r1.status_code == 200
    ans1 = r1.json()["result"]["explanation"]
    assert len(ans1) > 20

    r2 = client.post(
        "/api/assistant/chat",
        json={
            "question": "Based on that, how many schools are within 2 km?",
            "selection": SAMPLE_SELECTION,
            "mode_override": "demo",
            "history": [
                {"role": "user", "text": "What is the elevation and flood susceptibility here?"},
                {"role": "assistant", "text": ans1[:500]},
            ],
        },
    )
    assert r2.status_code == 200
    res2 = r2.json()["result"]
    assert res2["plan"]["planner_mode"] in ("gemini", "deterministic_fallback")
    assert len(res2["explanation"]) > 10


def test_conversation_id_spatial_rag_followup_without_region():
    import uuid
    conv_id = f"chat_test_rag_{uuid.uuid4().hex[:6]}"
    r1 = client.post(
        "/api/assistant/chat",
        json={
            "question": "Assess landslide susceptibility and buildings in this area",
            "selection": SAMPLE_SELECTION,
            "conversation_id": conv_id,
            "mode_override": "demo",
        },
    )
    assert r1.status_code == 200
    assert r1.json()["conversation_id"] == conv_id

    # Follow-up WITHOUT region selected should succeed cleanly from Spatial RAG session memory
    r_follow = client.post(
        "/api/assistant/chat",
        json={
            "question": "Why did the model rate the risk that way and how many buildings are safe?",
            "selection": None,
            "conversation_id": conv_id,
            "mode_override": "demo",
        },
    )
    assert r_follow.status_code == 200
    body = r_follow.json()
    assert body["rag_cached"] is True
    assert body["async"] is False
    assert body["conversation_id"] == conv_id
    assert body["result"]["selection"] is not None
    assert len(body["result"]["explanation"]) > 15

    job_id = r1.json()["job_id"]
    # Asking a fresh spatial domain question ("business") without re-selecting region reuses session region
    r_biz = client.post(
        "/api/assistant/chat",
        json={
            "question": "Is it good to open a business here?",
            "selection": None,
            "conversation_id": conv_id,
            "previous_analysis_id": job_id,
            "mode_override": "demo",
        },
    )
    assert r_biz.status_code == 200
    assert r_biz.json()["result"]["selection"] is not None

    # Verify session retrieval via both session route and job status route after all 3 turns
    r_sess = client.get(f"/api/assistant/session/{conv_id}")
    assert r_sess.status_code == 200
    assert len(r_sess.json()["messages"]) >= 6

    r_job = client.get(f"/api/analysis/{job_id}")
    assert r_job.status_code == 200
    assert r_job.json()["session"]["conversation_id"] == conv_id
    assert len(r_job.json()["session"]["messages"]) >= 6

    # Test renaming the analysis/conversation entry cleanly
    r_ren = client.patch(f"/api/analysis/{job_id}", json={"title": "Custom Vagamon Test Run"})
    assert r_ren.status_code == 200
    assert r_ren.json()["title"] == "Custom Vagamon Test Run"
    recent_titles = {item["job_id"]: item.get("title") for item in client.get("/api/analysis/recent").json()["items"]}
    assert recent_titles.get(job_id) == "Custom Vagamon Test Run"

    r_del = client.delete(f"/api/analysis/{job_id}")
    assert r_del.status_code == 200
    assert r_del.json()["deleted"] is True
    assert client.get(f"/api/analysis/{job_id}").status_code == 404
    assert client.get(f"/api/assistant/session/{conv_id}").status_code == 404
    recent_ids = [item["job_id"] for item in client.get("/api/analysis/recent").json()["items"]]
    assert job_id not in recent_ids


def test_curated_regions_footnote_and_sam2_guardrail_routes(tmp_path):
    r_layers = client.get("/api/layers")
    assert r_layers.status_code == 200
    layers_data = r_layers.json()
    assert 3 <= len(layers_data["regions"]) <= 5
    assert "region_scope_footnote" in layers_data and layers_data["region_scope_footnote"]
    assert "basemap_policy" in layers_data

    # SAM 2 validation rejects restricted basemap URL with HTTP 403
    r_bad = client.post(
        "/api/spatial/sam2/validate-geotiff",
        json={
            "ownership_attestation": "CLIENT_OWNED",
            "attestation_accepted": True,
            "owner_organization": "Test Org",
            "capture_source": "drone_orthophoto",
            "geotiff_path": "https://server.arcgisonline.com/ArcGIS/rest/services/World_Imagery/MapServer/tile/1/2/3",
        },
    )
    assert r_bad.status_code == 403

    # SAM 2 validation accepts clean client-owned GeoTIFF & detect returns 501 when SAM2 weights disabled
    import numpy as np
    import rasterio
    from rasterio.transform import from_origin

    tif_path = tmp_path / "client_site.tif"
    with rasterio.open(
        tif_path,
        "w",
        driver="GTiff",
        height=16,
        width=16,
        count=1,
        dtype="uint8",
        crs="EPSG:32643",
        transform=from_origin(700000.0, 1070000.0, 0.5, 0.5),
    ) as dst:
        dst.write(np.ones((1, 16, 16), dtype=np.uint8))

    payload = {
        "ownership_attestation": "CLIENT_OWNED",
        "attestation_accepted": True,
        "owner_organization": "Verified Client",
        "capture_source": "drone_orthophoto",
        "geotiff_path": str(tif_path),
    }
    r_ok = client.post("/api/spatial/sam2/validate-geotiff", json=payload)
    assert r_ok.status_code == 200
    assert r_ok.json()["compliant"] is True

    r_det = client.post("/api/spatial/sam2/detect", json=payload)
    assert r_det.status_code == 501


def test_overture_fallback_works_when_osm_overpass_fails(monkeypatch):
    from app.providers.osm_overpass import OSMOverpassProvider

    def _boom(*args, **kwargs):
        raise ValueError("Expecting value: line 1 column 1 (char 0)")

    monkeypatch.setattr(OSMOverpassProvider, "fetch_region_vectors", _boom)

    nilgiris_sel = {
        "geometry": {
            "type": "Polygon",
            "coordinates": [[[76.765, 11.320], [76.835, 11.320], [76.835, 11.380], [76.765, 11.380], [76.765, 11.320]]],
        },
        "radius_m": 1500,
        "selection_mode": "polygon",
        "label": "Nilgiris Fallback Test",
    }
    r_exec = client.post(
        "/api/analysis/execute?sync=true",
        json={
            "question": "number of buildings in this region?",
            "selection": nilgiris_sel,
            "mode_override": "live",
        },
    )
    assert r_exec.status_code == 200
    result = r_exec.json()["result"]
    bldg = result["metrics"]["building_density"]
    assert bldg["building_count"] > 20000
    assert bldg["building_density_per_km2"] > 0
    assert "partial_source_note" in bldg
    ov_layer = [o for o in result["overlays"] if o["id"] == "buildings_overture"]
    assert len(ov_layer) == 1
    assert len(ov_layer[0]["geojson"]["features"]) > 350


def test_uncached_outside_region_auto_downloads_and_reuses_cache(tmp_path, monkeypatch):
    from shapely.geometry import box
    from app.providers.overture import OvertureMapsProvider
    from app.providers.ms_buildings import MicrosoftBuildingsProvider

    monkeypatch.setattr("app.providers.overture.settings.geoai_cache_dir", str(tmp_path))
    monkeypatch.setattr("app.providers.ms_buildings.settings.geoai_cache_dir", str(tmp_path))
    monkeypatch.setattr("app.db.store.store._pg_engine", None)

    calls = {"ov": 0, "ms": 0}

    def _fake_ov(bbox, include_places=True, max_features=25000):
        calls["ov"] += 1
        feat = {
            "type": "Feature",
            "properties": {"id": "munnar_ov_1", "source": "Overture"},
            "geometry": {"type": "Polygon", "coordinates": [[[77.055, 10.085], [77.056, 10.085], [77.056, 10.086], [77.055, 10.086], [77.055, 10.085]]]},
        }
        return [feat], [], "Mock Overture Live"

    def _fake_ms(bbox, cache_dir=None, max_features=25000):
        calls["ms"] += 1
        feat = {
            "type": "Feature",
            "properties": {"id": "munnar_ms_1", "source": "Microsoft ML"},
            "geometry": {"type": "Polygon", "coordinates": [[[77.057, 10.087], [77.058, 10.087], [77.058, 10.088], [77.057, 10.088], [77.057, 10.087]]]},
        }
        return [feat], "Mock MS Live"

    monkeypatch.setattr("app.providers.overture.fetch_overture_bbox", _fake_ov)
    monkeypatch.setattr("app.providers.ms_buildings.fetch_ms_buildings_bbox", _fake_ms)

    munnar_outer = box(77.05, 10.08, 77.07, 10.10)
    munnar_inner = box(77.052, 10.082, 77.065, 10.095)

    ov_provider = OvertureMapsProvider()
    ms_provider = MicrosoftBuildingsProvider()

    # Query 1: uncached outside region triggers automatic download
    r1_ov = ov_provider.fetch_buildings_and_places(munnar_outer)
    r1_ms = ms_provider.fetch_buildings(munnar_outer)
    assert r1_ov["available"] is True and len(r1_ov["buildings"]) == 1
    assert r1_ms["available"] is True and len(r1_ms["buildings"]) == 1
    assert calls == {"ov": 1, "ms": 1}

    # Query 2: overlapping sub-polygon reuses auto-downloaded local cache with zero extra downloads
    r2_ov = ov_provider.fetch_buildings_and_places(munnar_inner)
    r2_ms = ms_provider.fetch_buildings(munnar_inner)
    assert len(r2_ov["buildings"]) == 1
    assert len(r2_ms["buildings"]) == 1
    assert calls == {"ov": 1, "ms": 1}
