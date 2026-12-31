"""Application factory: wiring, health, static files and security headers.

WP0 owns this file and later packages do not edit it:

- Every router module in ``app/api`` is already included (all under ``/api``). A package adds
  routes by filling in its own module's ``router``.
- Start-up and shutdown work (config, database pool, adapters) goes in an optional module
  ``app/core/lifecycle.py`` (WP1) with ``async def startup(app) -> None`` and
  ``async def shutdown(app) -> None``. The lifespan below calls them when the module exists.
  They put what routes need on ``app.state``.
- ``GET /api/health`` is defined here and touches nothing.

Run with ``uvicorn app.main:create_app --factory`` (see the Dockerfile).
"""

from __future__ import annotations

import importlib
import importlib.util
import os
from collections.abc import AsyncIterator, Awaitable, Callable, MutableMapping
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Any

from fastapi import APIRouter, FastAPI
from fastapi.responses import FileResponse, JSONResponse, PlainTextResponse, Response

from app import __version__
from app.api import (
    account,
    actions,
    agent,
    ai,
    billing,
    classification,
    freshstart,
    gmail_connection,
    google,
    hosted,
    images,
    inbox,
    labels,
    local_ai,
    owner,
    runs,
    session,
    settings,
    skill_library,
    testhooks,
    threads,
)
from app.api import help as help_routes
from app.api.schemas import Health
from app.core.errors import install_error_handlers

Scope = MutableMapping[str, Any]
Message = MutableMapping[str, Any]
Receive = Callable[[], Awaitable[Message]]
Send = Callable[[Message], Awaitable[None]]

#: Routers included in this order. ``testhooks`` is added only when ``TEST_HOOKS=1``.
ROUTERS: tuple[APIRouter, ...] = (
    session.router,
    skill_library.router,
    hosted.router,
    account.router,
    google.router,
    gmail_connection.router,
    inbox.router,
    threads.router,
    images.router,
    labels.router,
    actions.router,
    runs.router,
    settings.router,
    classification.router,
    agent.router,
    billing.router,
    freshstart.router,
    ai.router,
    local_ai.router,
    owner.router,
    help_routes.router,
)

DEFAULT_WEB_DIST = Path(__file__).resolve().parent.parent / "web" / "dist"

#: A model on the person's own computer (web/src/features/local-ai): the page asks it itself. Only this computer, by
#: number, any port (people change it), and only the five paths Ollama and LM Studio are asked. http: it is this
#: computer. Keep in step with LOCAL_AI_PATHS in web/src/features/local-ai/client.ts.
LOCAL_AI_PATHS = ("/api/tags", "/api/show", "/api/chat", "/v1/models", "/v1/chat/completions")
LOCAL_AI_SOURCES = " ".join(f"http://127.0.0.1:*{path}" for path in LOCAL_AI_PATHS)

CSP = (
    "default-src 'self'; script-src 'self'; style-src 'self' 'unsafe-inline'; img-src 'self' data:; "
    f"font-src 'self'; connect-src 'self' {LOCAL_AI_SOURCES}; object-src 'none'; base-uri 'none'; form-action 'self'; "
    "frame-ancestors 'none'"
)
# 'unsafe-inline' is allowed for styles only: Radix and React set style attributes. Scripts stay strict.

#: With the bot check on, and only then: Cloudflare's script and the frame it opens (app/core/turnstile.py).
TURNSTILE_CSP = CSP.replace("script-src 'self'", "script-src 'self' https://challenges.cloudflare.com") + (
    "; frame-src https://challenges.cloudflare.com"
)

SECURITY_HEADERS: dict[bytes, bytes] = {
    b"content-security-policy": CSP.encode(),
    b"x-content-type-options": b"nosniff",
    b"referrer-policy": b"same-origin",
    b"strict-transport-security": b"max-age=31536000; includeSubDomains",
    b"x-frame-options": b"DENY",
}


class SecurityHeadersMiddleware:
    """Pure ASGI middleware: adds the section 11.2 headers to every HTTP response."""

    def __init__(self, app: Callable[[Scope, Receive, Send], Awaitable[None]]) -> None:
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return

        config = getattr(getattr(scope.get("app"), "state", None), "config", None)
        bot_check = getattr(config, "turnstile_secrets", None) is not None

        async def send_with_headers(message: Message) -> None:
            if message["type"] == "http.response.start":
                present = {k.lower() for k, _ in message["headers"]}
                message["headers"] = [
                    *message["headers"],
                    *(
                        (k, TURNSTILE_CSP.encode() if bot_check and k == b"content-security-policy" else v)
                        for k, v in SECURITY_HEADERS.items()
                        if k not in present
                    ),
                ]
            await send(message)

        await self.app(scope, receive, send_with_headers)


#: The largest request anyone may send. The largest right one (all classification rules) is about 1.6 MB.
MAX_BODY_BYTES = 2 * 1024 * 1024


#: The largest request to the help assistant: a question, or a customer's message.
MAX_HELP_BODY_BYTES = help_routes.MAX_BODY_BYTES


class BodyLimitMiddleware:
    """Refuses large bodies before anything reads them: routes parse the body before they check who is asking."""

    def __init__(self, app: Any) -> None:
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return
        length = dict(scope["headers"]).get(b"content-length", b"0")
        most = MAX_HELP_BODY_BYTES if scope["path"].startswith("/api/help/") else MAX_BODY_BYTES
        if not length.isdigit() or int(length) > most:
            await _error(413, "validation_error", "That's too large")(scope, receive, send)
            return
        seen = 0
        refused = False

        async def counted() -> Message:
            nonlocal seen, refused
            message = await receive()
            seen += len(message.get("body", b""))
            if seen > most:  # sent in pieces, without saying how large it is
                if not refused:
                    refused = True
                    await _error(413, "validation_error", "That's too large")(scope, receive, send)
                return {"type": "http.disconnect"}  # the route stops reading, and its own answer goes nowhere
            return message

        async def unless_refused(message: Message) -> None:
            if not refused:
                await send(message)

        await self.app(scope, counted, unless_refused)


def _lifecycle() -> Any | None:
    if importlib.util.find_spec("app.core.lifecycle") is None:
        return None
    return importlib.import_module("app.core.lifecycle")


@asynccontextmanager
async def _lifespan(app: FastAPI) -> AsyncIterator[None]:
    hooks = _lifecycle()
    if hooks is not None:
        await hooks.startup(app)
    try:
        yield
    finally:
        if hooks is not None:
            await hooks.shutdown(app)


def _error(status: int, code: str, message: str) -> JSONResponse:
    return JSONResponse({"error": {"code": code, "message": message}}, status_code=status)


def _add_static(app: FastAPI, dist: Path) -> None:
    dist = dist.resolve()

    @app.get("/robots.txt", include_in_schema=False)
    async def robots() -> PlainTextResponse:
        return PlainTextResponse("User-agent: *\nDisallow: /\n")

    @app.get("/{path:path}", include_in_schema=False)
    async def spa(path: str) -> Response:
        if path == "api" or path.startswith("api/"):
            return _error(404, "not_found", "No such route")
        index = dist / "index.html"
        if not index.is_file():
            return PlainTextResponse("The web app is not built. Run `npm run build` in web/.", status_code=503)
        if path:
            candidate = (dist / path).resolve()
            if candidate.is_file() and candidate.is_relative_to(dist):
                headers = {"Cache-Control": "public, max-age=31536000, immutable"} if path.startswith("assets/") else {}
                return FileResponse(candidate, headers=headers)
        headers = {"Cache-Control": "no-cache"}
        if path in ("gmail/callback", "ai/openrouter/callback"):  # one-time codes: they go along to nothing
            headers |= {"Cache-Control": "no-store", "Referrer-Policy": "no-referrer"}
        return FileResponse(index, headers=headers)


def create_app(*, web_dist: Path | None = None) -> FastAPI:
    """Build the app. ``web_dist`` overrides the built web app folder (env ``WEB_DIST`` also does)."""
    test_hooks = os.environ.get("TEST_HOOKS") == "1"
    if test_hooks and os.environ.get("GMAIL_MODE", "demo") == "real":
        raise RuntimeError("TEST_HOOKS=1 is refused when GMAIL_MODE=real")

    app = FastAPI(
        title="Winnowbox",
        version=__version__,
        lifespan=_lifespan,
        docs_url=None,
        redoc_url=None,
        openapi_url=None,  # the contract is docs/api/openapi.yaml; tests read app.openapi()
    )
    app.add_middleware(BodyLimitMiddleware)
    app.add_middleware(SecurityHeadersMiddleware)  # outermost, so refusals have the headers too
    install_error_handlers(app)

    health = APIRouter()

    @health.get(
        "/health",
        response_model=Health,
        responses={},
        operation_id="getHealth",
        tags=["session"],
        summary="Liveness check. No session. Touches nothing.",
    )
    async def get_health() -> Health:
        return Health(ok=True)

    app.include_router(health, prefix="/api")
    for router in ROUTERS:
        app.include_router(router, prefix="/api")
    if test_hooks:
        app.include_router(testhooks.router, prefix="/api")

    dist = web_dist or Path(os.environ.get("WEB_DIST", DEFAULT_WEB_DIST))
    _add_static(app, dist)
    return app


__all__ = ["CSP", "ROUTERS", "SecurityHeadersMiddleware", "create_app"]
