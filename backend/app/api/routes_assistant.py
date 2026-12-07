"""Conversational Spatial RAG Assistant endpoint with per-conversation session memory."""

from __future__ import annotations

import uuid
from typing import Any

from fastapi import APIRouter, HTTPException

from app.agent.orchestrator import execute_analysis_sync, start_async_analysis
from app.agent.planner import create_query_plan
from app.agent.synthesizer import answer_followup_from_rag
from app.db.store import store
from app.schemas.analysis import AnalysisResult, AssistantChatRequest, ExecuteRequest
from app.schemas.geometry import GeometrySelection

router = APIRouter(prefix="/api/assistant", tags=["AI Assistant"])


def _needs_fresh_execution(question: str, prev_analyses: list[str]) -> bool:
    """Detect whether a follow-up requires a new spatial tool/layer not yet computed in this conversation."""
    q = question.lower()
    if any(k in q for k in ("compare", "region b", "2018 vs", "vegetation change", "urban development", "historical water", "open a ", "pharmacy", "grocery", "business")):
        if "landcover_change" not in prev_analyses and any(k in q for k in ("2018", "vegetation", "urban", "historical water")):
            return True
        if "business_suitability" not in prev_analyses and any(k in q for k in ("open a ", "pharmacy", "grocery", "business")):
            return True
        if "compare" in q and "region_comparison" not in prev_analyses:
            return True
    if any(k in q for k in ("flood", "waterlog")) and "flood_exposure" not in prev_analyses:
        return True
    if any(k in q for k in ("landslide", "slope", "vagamon")) and "landslide_susceptibility" not in prev_analyses:
        return True
    return False


@router.get("/session/{conversation_id}")
def get_conversation_session(conversation_id: str) -> dict[str, Any]:
    session = store.get_conversation_session(conversation_id)
    if not session:
        raise HTTPException(status_code=404, detail=f"Conversation session '{conversation_id}' not found.")
    return session


@router.post("/chat")
def assistant_chat(req: AssistantChatRequest, async_job: bool = False) -> dict[str, Any]:
    conv_id = req.conversation_id or f"chat_{uuid.uuid4().hex[:10]}"
    session = store.get_conversation_session(conv_id)

    # Hydrate session from previous_analysis_id if the user clicked an older Recent Analysis
    if (not session or not session.get("latest_result")) and req.previous_analysis_id:
        prev_job = store.get_job(req.previous_analysis_id)
        if prev_job and prev_job.get("result"):
            res_dict = prev_job["result"]
            session = {
                "conversation_id": conv_id,
                "latest_job_id": req.previous_analysis_id,
                "latest_selection": res_dict.get("selection"),
                "latest_result": res_dict,
                "messages": [
                    {"role": "user", "text": res_dict.get("question", "")},
                    {"role": "assistant", "text": res_dict.get("explanation", "")},
                ],
            }

    has_prior = bool(session and session.get("latest_result"))
    restored_sel: GeometrySelection | None = None
    if has_prior:
        raw_sel = (session or {}).get("latest_selection") or ((session or {}).get("latest_result") or {}).get("selection")
        if raw_sel:
            try:
                restored_sel = GeometrySelection.model_validate(raw_sel)
            except Exception:
                restored_sel = None

    same_selection = (
        has_prior
        and req.selection is not None
        and req.comparison_selection is None
        and restored_sel is not None
        and req.selection.model_dump() == restored_sel.model_dump()
    )
    prev_analyses = list(((session or {}).get("latest_result") or {}).get("plan", {}).get("required_analyses", []))
    needs_fresh = _needs_fresh_execution(req.question, prev_analyses)

    # Fast-path Spatial RAG follow-up when no new uncomputed tool is needed
    if has_prior and not needs_fresh and (req.selection is None or same_selection):
        prev_res = AnalysisResult.model_validate(session["latest_result"])  # type: ignore[index]
        followup_text = answer_followup_from_rag(
            req.question,
            conv_id,
            session,  # type: ignore[arg-type]
            history=req.history,
        )
        updated_res = prev_res.model_copy(
            update={
                "question": req.question,
                "conversation_id": conv_id,
                "selection": prev_res.selection or restored_sel,
                "explanation": followup_text,
            }
        )
        store.save_conversation_turn(
            conv_id,
            req.question,
            followup_text,
            selection=(prev_res.selection or restored_sel).model_dump() if (prev_res.selection or restored_sel) else None,
            result=updated_res.model_dump(),
        )
        return {
            "async": False,
            "rag_cached": True,
            "conversation_id": conv_id,
            "job_id": updated_res.analysis_id,
            "plan": updated_res.plan.model_dump(),
            "result": updated_res.model_dump(),
        }

    # If follow-up needs a fresh analysis (e.g. "good to do business here?") and map selection was detached,
    # reuse the conversation's previous region automatically!
    effective_selection = req.selection or restored_sel
    if effective_selection is None:
        raise HTTPException(
            status_code=400,
            detail="No region selected and no prior region found for this conversation. Select a location on the map first.",
        )

    plan = create_query_plan(
        req.question,
        effective_selection,
        has_comparison=req.comparison_selection is not None,
        history=req.history,
    )
    exec_req = ExecuteRequest(
        question=req.question,
        selection=effective_selection,
        comparison_selection=req.comparison_selection,
        history=req.history,
        conversation_id=conv_id,
        mode_override=req.mode_override,
        plan=plan,
    )
    reuse_job_id = (session or {}).get("latest_job_id") if (has_prior and (req.selection is None or same_selection)) else None

    if async_job:
        job_id = start_async_analysis(exec_req, job_id=reuse_job_id)
        return {
            "async": True,
            "rag_cached": False,
            "conversation_id": conv_id,
            "job_id": job_id,
            "plan": plan.model_dump(),
            "acknowledgement": (
                f"I will analyze {', '.join(a.replace('_', ' ') for a in plan.required_analyses)} "
                "for your selected area."
            ),
        }

    result = execute_analysis_sync(exec_req, job_id=reuse_job_id or f"job_{uuid.uuid4().hex[:10]}")
    return {
        "async": False,
        "rag_cached": False,
        "conversation_id": conv_id,
        "job_id": result.analysis_id,
        "plan": result.plan.model_dump(),
        "result": result.model_dump(),
    }
