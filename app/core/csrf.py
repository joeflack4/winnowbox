"""CSRF defences for state-changing routes (guide 11.2): an ``Origin`` check plus a session token."""

from __future__ import annotations

import hmac

from fastapi import Depends, Request

from app.core.auth import SessionData, require_session
from app.core.config import Config
from app.core.errors import ApiError

__all__ = ["CSRF_HEADER", "SAFE_METHODS", "require_csrf", "require_origin"]

CSRF_HEADER = "x-csrf-token"
SAFE_METHODS = frozenset({"GET", "HEAD", "OPTIONS"})


async def require_origin(request: Request) -> None:
    """``Origin`` must be the app's own origin (``PUBLIC_BASE_URL``). Used alone by login."""
    if request.method in SAFE_METHODS:
        return
    config: Config = request.app.state.config
    origin = request.headers.get("origin")
    if origin is None or origin.rstrip("/") != config.origin:
        raise ApiError(403, "origin_not_allowed", "Request origin is not allowed")


async def require_csrf(request: Request, session: SessionData = Depends(require_session)) -> None:  # noqa: B008
    """Session first (401), then ``Origin`` (403 ``origin_not_allowed``), then the token (403 ``csrf_failed``)."""
    if request.method in SAFE_METHODS:
        return
    await require_origin(request)
    token = request.headers.get(CSRF_HEADER, "")
    if not token or not hmac.compare_digest(token.encode(), session.csrf_token.encode()):
        raise ApiError(403, "csrf_failed", "Missing or wrong CSRF token")
