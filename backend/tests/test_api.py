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
    assert raster_imgs[0]["image_data_url"].startswith("data:image/png;base64,")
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

    r_del = client.delete(f"/api/analysis/{job_id}")
    assert r_del.status_code == 200
    assert r_del.json()["deleted"] is True
    assert client.get(f"/api/analysis/{job_id}").status_code == 404
    recent_ids = [item["job_id"] for item in client.get("/api/analysis/recent").json()["items"]]
    assert job_id not in recent_ids
