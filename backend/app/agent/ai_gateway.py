"""Neon AI Gateway client (/v1 unified OpenAI-compatible dialect + /v1/models check)."""

from __future__ import annotations

from typing import Any

import httpx

from app.config import settings

_GATEWAY_ENABLED_CACHE: bool | None = None


def list_gateway_models() -> dict[str, Any]:
    """Query GET ${NEON_AI_GATEWAY_BASE_URL}/v1/models per neon-ai-gateway skill."""
    global _GATEWAY_ENABLED_CACHE
    if not settings.ai_gateway_configured:
        _GATEWAY_ENABLED_CACHE = False
        return {"ok": False, "detail": "NEON_AI_GATEWAY_* env vars not configured.", "enabled_models": []}
    url = f"{settings.neon_ai_gateway_base_url.rstrip('/')}/v1/models"
    try:
        resp = httpx.get(
            url,
            headers={"Authorization": f"Bearer {settings.neon_ai_gateway_token}"},
            timeout=10.0,
        )
        resp.raise_for_status()
        models = resp.json().get("data", [])
        enabled = [m["id"] for m in models if m.get("enabled")]
        _GATEWAY_ENABLED_CACHE = len(enabled) > 0
        reason = models[0].get("unavailable_reason") if (not enabled and models) else None
        return {
            "ok": len(enabled) > 0,
            "total_models": len(models),
            "enabled_models": enabled[:10],
            "unavailable_reason": reason,
        }
    except Exception as exc:
        _GATEWAY_ENABLED_CACHE = False
        return {"ok": False, "detail": str(exc), "enabled_models": []}


def call_gateway_chat(system_prompt: str, user_prompt: str, json_mode: bool = False) -> str | None:
    """Call Neon AI Gateway /v1/chat/completions; skips immediately if account has no enabled models."""
    global _GATEWAY_ENABLED_CACHE
    if not settings.ai_gateway_configured:
        return None
    if _GATEWAY_ENABLED_CACHE is None:
        list_gateway_models()
    if not _GATEWAY_ENABLED_CACHE:
        return None
    url = f"{settings.neon_ai_gateway_base_url.rstrip('/')}/v1/chat/completions"
    payload: dict[str, Any] = {
        "model": settings.neon_ai_gateway_model,
        "messages": [
            {"role": "system", "content": system_prompt},
            {"role": "user", "content": user_prompt},
        ],
        "temperature": 0.1 if json_mode else 0.3,
    }
    if json_mode:
        payload["response_format"] = {"type": "json_object"}
    try:
        resp = httpx.post(
            url,
            headers={"Authorization": f"Bearer {settings.neon_ai_gateway_token}"},
            json=payload,
            timeout=20.0,
        )
        resp.raise_for_status()
        data = resp.json()
        return data["choices"][0]["message"]["content"].strip()
    except Exception:
        return None
