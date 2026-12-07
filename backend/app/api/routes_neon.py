"""Neon Cloud Primitives integration routes (Postgres, Auth, AI Gateway, Object Storage, Functions, Realtime)."""

from __future__ import annotations

from typing import Any

import httpx
from fastapi import APIRouter, Depends, HTTPException

from app.agent.ai_gateway import list_gateway_models
from app.agent.synthesizer import export_analysis_pdf
from app.auth.neon_jwt import verify_neon_bearer_token
from app.config import settings
from app.db.store import store
from app.schemas.analysis import AnalysisResult
from app.storage.neon_s3 import check_object_storage, upload_report_pdf

router = APIRouter(prefix="/api/neon", tags=["Neon Services"])


@router.get("/status")
def neon_services_status() -> dict[str, Any]:
    """Live diagnostic probe of all wired Neon services without exposing secrets."""
    pg_ok, pg_detail = store.ensure_postgres()
    s3_status = check_object_storage()
    gw_status = list_gateway_models()

    fn_url = settings.neon_function_url("hello")
    fn_status: dict[str, Any] = {"ok": False, "url": fn_url}
    if fn_url:
        try:
            r = httpx.get(fn_url, timeout=8.0)
            fn_status = {"ok": r.status_code < 400, "url": fn_url, "status_code": r.status_code}
        except Exception as exc:
            fn_status = {"ok": False, "url": fn_url, "detail": str(exc)}

    return {
        "branch": settings.neon_branch,
        "branch_id": settings.neon_branch_id,
        "postgres": {"ok": pg_ok, "detail": pg_detail, "backend": store.backend_name},
        "object_storage": s3_status,
        "ai_gateway": gw_status,
        "functions": fn_status,
        "auth": {
            "configured": settings.neon_auth_configured,
            "base_url": settings.neon_auth_base_url,
        },
        "realtime": {
            "configured": settings.neon_realtime_configured,
            "url": settings.neon_realtime_url,
        },
    }


@router.get("/auth/me")
def neon_auth_me(user_claims: dict[str, Any] | None = Depends(verify_neon_bearer_token)) -> dict[str, Any]:
    if not user_claims:
        return {"authenticated": False, "user": None}
    return {
        "authenticated": True,
        "user": {
            "sub": user_claims.get("sub"),
            "email": user_claims.get("email"),
            "name": user_claims.get("name"),
        },
    }


@router.post("/storage/{analysis_id}/upload-report")
def upload_report_to_neon_storage(analysis_id: str) -> dict[str, Any]:
    """Generate PDF report and upload it to Neon Object Storage, returning a presigned URL."""
    job = store.get_job(analysis_id)
    if not job or not job.get("result"):
        raise HTTPException(status_code=404, detail="Completed analysis result not found.")
    result = AnalysisResult.model_validate(job["result"])
    pdf_bytes = export_analysis_pdf(result)
    try:
        uploaded = upload_report_pdf(analysis_id, pdf_bytes)
        return {"uploaded": True, **uploaded}
    except Exception as exc:
        raise HTTPException(status_code=502, detail=f"Neon Object Storage upload failed: {exc}") from exc


@router.post("/realtime/seal")
def proxy_realtime_seal() -> dict[str, Any]:
    """Forward sealed live-query request to the branch's Neon Function (@neon/realtime/server)."""
    fn_url = settings.neon_function_url("hello")
    if not fn_url:
        raise HTTPException(status_code=503, detail="Neon Function URL not configured.")
    try:
        r = httpx.post(f"{fn_url.rstrip('/')}/api/realtime/seal", timeout=10.0)
        r.raise_for_status()
        return r.json()
    except Exception as exc:
        raise HTTPException(status_code=502, detail=f"Failed to seal live query via Neon Function: {exc}") from exc
