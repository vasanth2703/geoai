"""Neon Auth JWT verification using branch JWKS endpoint."""

from __future__ import annotations

from urllib.parse import urlparse
from typing import Any

import jwt
from fastapi import Header, HTTPException

from app.config import settings

_JWKS_CLIENT: jwt.PyJWKClient | None = None


def _get_jwks_client() -> jwt.PyJWKClient:
    global _JWKS_CLIENT
    if _JWKS_CLIENT is None:
        _JWKS_CLIENT = jwt.PyJWKClient(settings.neon_auth_jwks_url)
    return _JWKS_CLIENT


def verify_neon_bearer_token(authorization: str | None = Header(default=None)) -> dict[str, Any] | None:
    """Verify Authorization: Bearer <jwt> against NEON_AUTH_JWKS_URL when provided."""
    if not authorization:
        return None
    if not authorization.lower().startswith("bearer "):
        raise HTTPException(status_code=401, detail="Invalid Authorization header format.")
    if not settings.neon_auth_configured:
        raise HTTPException(status_code=503, detail="Neon Auth JWKS is not configured.")

    token = authorization.split(" ", 1)[1].strip()
    try:
        signing_key = _get_jwks_client().get_signing_key_from_jwt(token)
        parsed = urlparse(settings.neon_auth_base_url)
        issuer = f"{parsed.scheme}://{parsed.netloc}"
        payload = jwt.decode(
            token,
            signing_key.key,
            algorithms=["EdDSA", "RS256", "ES256"],
            issuer=issuer,
            options={"verify_aud": False},
        )
        return payload
    except Exception as exc:
        raise HTTPException(status_code=401, detail=f"Neon Auth token verification failed: {exc}") from exc
