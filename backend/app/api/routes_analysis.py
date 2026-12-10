"""Analysis planning, async execution, job polling, PDF export, and n8n webhook routes."""

from __future__ import annotations

import uuid
from typing import Any

import httpx
from fastapi import APIRouter, HTTPException, Query
from fastapi.responses import Response
from pydantic import BaseModel

from app.agent.orchestrator import execute_analysis_sync, start_async_analysis
from app.agent.planner import create_query_plan
from app.agent.synthesizer import export_analysis_pdf
from app.config import settings
from app.db.store import store
from app.schemas.analysis import AnalysisResult, ExecuteRequest, JobStatusResponse, PlanRequest
from app.schemas.geometry import GeometrySelection
from app.spatial.regions import match_target_region

router = APIRouter(prefix="/api/analysis", tags=["Analysis"])


class SaveLocationRequest(BaseModel):
    label: str
    selection: GeometrySelection


class RenameAnalysisRequest(BaseModel):
    title: str


@router.post("/plan")
def plan_analysis(req: PlanRequest) -> dict[str, Any]:
    plan = create_query_plan(
        req.question, req.selection, has_comparison=req.comparison_selection is not None
    )
    return {"plan": plan.model_dump()}


@router.post("/execute")
def execute_analysis(req: ExecuteRequest, sync: bool = Query(default=False)) -> dict[str, Any]:
    if settings.restrict_to_target_regions:
        poly = req.selection.to_analysis_polygon()
        if match_target_region(poly) is None:
            raise HTTPException(
                status_code=400,
                detail=(
                    "Query geometry lies outside the 5 pre-cached target Indian regions. "
                    "Select a region from the dropdown or disable restrict_to_target_regions."
                ),
            )
    if sync:
        job_id = f"job_{uuid.uuid4().hex[:10]}"
        result = execute_analysis_sync(req, job_id=job_id)
        return {"job_id": job_id, "status": "completed", "result": result.model_dump()}
    job_id = start_async_analysis(req)
    return {"job_id": job_id, "status": "queued"}


@router.get("/recent")
def list_recent_analyses(limit: int = Query(default=15, ge=1, le=50)) -> dict[str, Any]:
    return {"items": store.list_recent_jobs(limit=limit)}


@router.get("/{analysis_id}")
def get_analysis_job(analysis_id: str) -> dict[str, Any]:
    job = store.get_job(analysis_id)
    if not job:
        raise HTTPException(status_code=404, detail=f"Analysis job '{analysis_id}' not found.")
    res = job.get("result") or {}
    cid = res.get("conversation_id")
    sess = store.get_conversation_session(cid) if cid else None
    if not sess:
        sess = store.get_conversation_by_job_id(analysis_id)
    if sess:
        job["session"] = {
            "conversation_id": sess["conversation_id"],
            "messages": sess.get("messages") or [],
        }
    return job


@router.patch("/{analysis_id}")
def rename_analysis_job(analysis_id: str, req: RenameAnalysisRequest) -> dict[str, Any]:
    clean = req.title.strip()
    if not clean:
        raise HTTPException(status_code=400, detail="Title cannot be empty.")
    updated = store.rename_job(analysis_id, clean)
    if not updated:
        raise HTTPException(status_code=404, detail=f"Analysis job '{analysis_id}' not found.")
    return {"renamed": True, "job_id": analysis_id, "title": clean[:160]}


@router.delete("/{analysis_id}")
def delete_analysis_job(analysis_id: str) -> dict[str, Any]:
    deleted = store.delete_job(analysis_id)
    if not deleted:
        raise HTTPException(status_code=404, detail=f"Analysis job '{analysis_id}' not found.")
    return {"deleted": True, "job_id": analysis_id}


@router.get("/{analysis_id}/report.pdf")
def download_pdf_report(analysis_id: str) -> Response:
    job = store.get_job(analysis_id)
    if not job or not job.get("result"):
        raise HTTPException(status_code=404, detail="Completed analysis result not found.")
    result = AnalysisResult.model_validate(job["result"])
    pdf_bytes = export_analysis_pdf(result)
    return Response(
        content=pdf_bytes,
        media_type="application/pdf",
        headers={"Content-Disposition": f'attachment; filename="geoai-report-{analysis_id}.pdf"'},
    )


@router.post("/{analysis_id}/send-n8n")
def trigger_n8n_report(analysis_id: str, email: str | None = None) -> dict[str, Any]:
    job = store.get_job(analysis_id)
    if not job or not job.get("result"):
        raise HTTPException(status_code=404, detail="Completed analysis result not found.")
    if not settings.n8n_webhook_url.strip():
        return {
            "dispatched": False,
            "reason": "N8N_WEBHOOK_URL is not configured in environment. Download the PDF locally instead.",
        }
    try:
        resp = httpx.post(
            settings.n8n_webhook_url.strip(),
            json={"analysis_id": analysis_id, "email": email, "result": job["result"]},
            timeout=10.0,
        )
        resp.raise_for_status()
        return {"dispatched": True, "status_code": resp.status_code}
    except Exception as exc:
        raise HTTPException(status_code=502, detail=f"n8n webhook request failed: {exc}") from exc


saved_router = APIRouter(prefix="/api/saved-locations", tags=["Saved Locations"])


@saved_router.get("")
def get_saved_locations() -> dict[str, Any]:
    return {"items": store.list_saved_locations()}


@saved_router.post("")
def create_saved_location(req: SaveLocationRequest) -> dict[str, Any]:
    loc_id = f"loc_{uuid.uuid4().hex[:8]}"
    item = store.save_location(
        loc_id=loc_id,
        label=req.label,
        geometry=req.selection.geometry.model_dump(),
        radius_m=req.selection.radius_m,
        selection_mode=req.selection.selection_mode,
    )
    return {"item": item}
