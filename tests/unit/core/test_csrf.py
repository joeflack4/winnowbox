"""Origin and CSRF token checks."""

from __future__ import annotations

from datetime import UTC, datetime

from fastapi import Depends, FastAPI
from fastapi.testclient import TestClient

from app.core.auth import SessionData, _make_cookie_value, require_session
from app.core.config import Config
from app.core.csrf import require_csrf, require_origin
from app.core.errors import install_error_handlers

from .conftest import make_config

URL = "https://app.example.com"


def make_client(config: Config | None = None) -> tuple[TestClient, str]:
    config = config or make_config(public_base_url=URL)
    app = FastAPI()
    app.state.config = config
    install_error_handlers(app)

    @app.get("/read", dependencies=[Depends(require_csrf)])
    async def read() -> dict[str, bool]:
        return {"ok": True}

    @app.post("/write", dependencies=[Depends(require_csrf)])
    async def write() -> dict[str, bool]:
        return {"ok": True}

    @app.post("/login-like", dependencies=[Depends(require_origin)])
    async def login_like() -> dict[str, bool]:
        return {"ok": True}

    @app.get("/token")
    async def token(session: SessionData = Depends(require_session)) -> dict[str, str]:  # noqa: B008
        return {"t": session.csrf_token}

    client = TestClient(app, base_url=config.origin)
    key = (config.core.session_key or "").encode()
    client.cookies.set(
        "__Host-winnowbox_session" if config.secure_cookies else "winnowbox_session",
        _make_cookie_value(key, datetime.now(UTC)),
    )
    return client, client.get("/token").json()["t"]


def test_good_request_passes() -> None:
    c, token = make_client()
    assert c.post("/write", headers={"Origin": URL, "X-CSRF-Token": token}).status_code == 200


def test_no_session_is_401_before_anything_else() -> None:
    c, _ = make_client()
    c.cookies.clear()
    r = c.post("/write", headers={"Origin": "https://evil.example.net"})
    assert (r.status_code, r.json()["error"]["code"]) == (401, "unauthorized")


def test_wrong_origin_missing_origin_and_lookalikes() -> None:
    c, token = make_client()
    for origin in (
        "https://evil.example.net",
        "http://app.example.com",
        "https://app.example.com.evil.net",
        "null",
        "https://app.example.com:444",
    ):
        r = c.post("/write", headers={"Origin": origin, "X-CSRF-Token": token})
        assert (r.status_code, r.json()["error"]["code"]) == (403, "origin_not_allowed"), origin
    r = c.post("/write", headers={"X-CSRF-Token": token})
    assert (r.status_code, r.json()["error"]["code"]) == (403, "origin_not_allowed")


def test_trailing_slash_origin_is_tolerated() -> None:
    c, token = make_client()
    assert c.post("/write", headers={"Origin": URL + "/", "X-CSRF-Token": token}).status_code == 200


def test_missing_or_wrong_token() -> None:
    c, token = make_client()
    for headers in (
        {},
        {"X-CSRF-Token": ""},
        {"X-CSRF-Token": "wrong"},
        {"X-CSRF-Token": token + "x"},
        {"X-CSRF-Token": token[:-1]},
    ):
        r = c.post("/write", headers={"Origin": URL, **headers})
        assert (r.status_code, r.json()["error"]["code"]) == (403, "csrf_failed")


def test_a_token_from_another_session_is_refused() -> None:
    c1, _ = make_client()
    _, token2 = make_client()
    assert c1.post("/write", headers={"Origin": URL, "X-CSRF-Token": token2}).status_code == 403


def test_safe_methods_skip_the_checks() -> None:
    c, _ = make_client()
    assert c.get("/read").status_code == 200


def test_login_style_check_is_origin_only() -> None:
    c, _ = make_client()
    assert c.post("/login-like", headers={"Origin": URL}).status_code == 200
    assert c.post("/login-like", headers={"Origin": "https://evil.example.net"}).status_code == 403


def test_localhost_http_origin() -> None:
    config = make_config(public_base_url="http://localhost:8000")
    c, token = make_client(config)
    assert c.post("/write", headers={"Origin": "http://localhost:8000", "X-CSRF-Token": token}).status_code == 200
    assert c.post("/write", headers={"Origin": "http://localhost:8001", "X-CSRF-Token": token}).status_code == 403
