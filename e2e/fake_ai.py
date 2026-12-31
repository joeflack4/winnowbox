"""A stand-in for the AI providers people connect, for the end-to-end tests (``AI_STANDIN_URL``). No network and no
model: it answers with words taken from what it is sent. Any key that starts with ``demo-`` works. All made up."""

from __future__ import annotations

import base64
import hashlib
import html
import json
import secrets
from urllib.parse import urlencode

from fastapi import FastAPI, Request
from fastapi.responses import HTMLResponse, JSONResponse, RedirectResponse, Response

from app.ai.providers import PROVIDERS
from app.fresh_start.llm import FakeProvider
from app.runner.model import SkillStandIn


def add_fake_ai(app: FastAPI, *, app_origin: str) -> None:
    codes: dict[str, str] = {}  # one-time code -> the S256 challenge it was made with

    def refused(request: Request, provider: str) -> Response | None:
        key = request.headers.get("authorization", "").removeprefix("Bearer ")
        key = request.headers.get("x-api-key") or request.headers.get("x-goog-api-key") or key
        if provider not in PROVIDERS or not key.startswith("demo-"):
            return JSONResponse({"error": {"type": "authentication_error"}}, status_code=401)
        return None

    @app.get("/openrouter/auth")
    async def consent(callback_url: str, state: str, code_challenge: str) -> Response:
        if not callback_url.startswith(app_origin + "/"):
            return Response(status_code=400)
        code = secrets.token_urlsafe(16)
        codes[code] = code_challenge
        back = html.escape(f"{callback_url}?{urlencode({'code': code, 'state': state})}")
        return HTMLResponse(
            '<!doctype html><html lang="en"><head><meta charset="utf-8"><title>OpenRouter (test stand-in)</title>'
            '<link rel="icon" href="data:,"></head><body><p><strong>Stand-in for OpenRouter (test)</strong></p>'
            f'<main><h1>Allow Winnowbox to use your account?</h1><p><a href="{back}">Authorize</a></p></main></body></html>'
        )

    @app.post("/openrouter/auth/keys")
    async def exchange(request: Request) -> Response:
        body = await request.json()
        digest = hashlib.sha256(str(body.get("code_verifier", "")).encode()).digest()
        challenge = codes.pop(str(body.get("code", "")), None)
        if challenge != base64.urlsafe_b64encode(digest).decode().rstrip("="):
            return JSONResponse({"error": {"code": 403}}, status_code=403)
        return JSONResponse({"key": "demo-openrouter-key-S1GN"})

    @app.get("/{provider}/models")
    @app.get("/{provider}/key")
    @app.get("/{provider}/me")
    @app.get("/{provider}/whoami-v2")
    async def check(provider: str, request: Request) -> Response:
        return refused(request, provider) or JSONResponse({"data": []})

    @app.post("/{provider}/chat/completions")
    async def chat(provider: str, request: Request) -> Response:
        if (no := refused(request, provider)) is not None:
            return no
        body = await request.json()
        system, user = (m["content"] for m in body["messages"])
        schema = body["response_format"]["json_schema"]["schema"]
        if "ok" in schema["properties"]:
            text = json.dumps({"ok": True})
        else:
            model = FakeProvider() if "answers" in schema["properties"] else SkillStandIn()
            text = (await model.complete(system=system, user=user, schema=schema, max_tokens=1, seconds=1)).text
        return JSONResponse({"choices": [{"message": {"content": text}}], "usage": {}})
