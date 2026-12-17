"""Passwords, sessions, cookies, the agent token and sign-in throttling."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from typing import Any

import pytest
from fastapi import Depends, FastAPI, Request, Response
from fastapi.testclient import TestClient
from starlette.requests import Request as StarletteRequest

from app.core import clock
from app.core.auth import (
    LOGIN_OVERALL_LIMIT,
    LOGIN_PER_ADDRESS_LIMIT,
    LOGIN_WINDOW,
    SessionData,
    check_login,
    client_address,
    configure_auth,
    hash_agent_token,
    hash_password,
    make_session_cookie,
    require_agent,
    require_session,
    session_cookie_name,
    verify_password,
)
from app.core.config import Config, CoreSecrets
from app.core.errors import ApiError, install_error_handlers

from .conftest import Conn, connect, make_config

T0 = datetime(2031, 5, 5, 12, 0, tzinfo=UTC)


# ---------------------------------------------------------------- passwords


def test_hash_and_verify() -> None:
    h = hash_password("pw one", n=2**4)
    assert h.startswith("scrypt$16$8$1$")
    assert verify_password("pw one", h)
    assert not verify_password("pw two", h)
    assert not verify_password("", h)
    assert hash_password("pw one", n=2**4) != h  # a fresh salt each time


def test_default_hash_cost_is_strong() -> None:
    assert hash_password("x").startswith(f"scrypt${2**15}$8$1$")


@pytest.mark.parametrize(
    "bad", ["", "plain", "scrypt$x$8$1$a$b", "bcrypt$16$8$1$YQ$YQ", "scrypt$16$8$1$YQ", "scrypt$16$8$1$!!$!!"]
)
def test_malformed_hashes_never_match(bad: str) -> None:
    assert not verify_password("anything", bad)


def test_non_ascii_password() -> None:
    h = hash_password("pässwörd-日本", n=2**4)
    assert verify_password("pässwörd-日本", h) and not verify_password("passwörd-日本", h)


def test_password_check_is_constant_time_call() -> None:
    import inspect

    assert "compare_digest" in inspect.getsource(verify_password)


# ---------------------------------------------------------------- client address


def request_with(headers: list[tuple[bytes, bytes]], client: tuple[str, int] | None = ("10.0.0.9", 1234)) -> Request:
    return StarletteRequest(
        {"type": "http", "method": "GET", "path": "/", "headers": headers, "client": client, "query_string": b""}
    )


def test_client_address_uses_the_last_forwarded_entry() -> None:
    r = request_with([(b"x-forwarded-for", b"203.0.113.5, 198.51.100.7")])
    assert client_address(r) == "198.51.100.7"


def test_spoofed_leading_entries_do_not_change_the_address() -> None:
    real = "198.51.100.7"
    for spoof in ("1.1.1.1", "9.9.9.9, 8.8.8.8", "::1, 127.0.0.1"):
        assert client_address(request_with([(b"x-forwarded-for", f"{spoof}, {real}".encode())])) == real


def test_several_forwarded_headers_are_joined() -> None:
    r = request_with([(b"x-forwarded-for", b"1.1.1.1"), (b"x-forwarded-for", b"2.2.2.2, 198.51.100.7")])
    assert client_address(r) == "198.51.100.7"


def test_garbage_or_missing_header_falls_back_to_the_peer() -> None:
    assert client_address(request_with([(b"x-forwarded-for", b"1.1.1.1, not-an-ip")])) == "10.0.0.9"
    assert client_address(request_with([])) == "10.0.0.9"
    assert client_address(request_with([], client=None)) == "unknown"
    assert client_address(request_with([(b"x-forwarded-for", b" , ")])) == "10.0.0.9"


def test_ipv6_is_normalised() -> None:
    assert client_address(request_with([(b"x-forwarded-for", b"2001:DB8:0:0::1")])) == "2001:db8::1"


# ---------------------------------------------------------------- an app that uses the pieces


def make_app(config: Config) -> FastAPI:
    app = FastAPI()
    app.state.config = config
    install_error_handlers(app)

    @app.get("/me")
    async def me(session: SessionData = Depends(require_session)) -> dict[str, str]:  # noqa: B008
        return {"csrf": session.csrf_token}

    @app.post("/set")
    async def set_cookie(request: Request, response: Response) -> dict[str, str]:
        from app.core.auth import _make_cookie_value  # the same value check_login returns

        make_session_cookie(response, _make_cookie_value(config.core.session_key.encode(), T0), config)  # type: ignore[union-attr]
        return {}

    @app.get("/agent")
    async def agent(_: None = Depends(require_agent)) -> dict[str, bool]:
        return {"ok": True}

    return app


def test_cookie_flags_https() -> None:
    config = make_config(public_base_url="https://app.example.com")
    r = TestClient(make_app(config), base_url="https://app.example.com").post("/set")
    cookie = r.headers["set-cookie"]
    assert cookie.startswith("__Host-winnowbox_session=")
    for part in ("Secure", "HttpOnly", "SameSite=strict", "Path=/", "Max-Age=1209600"):
        assert part.lower() in cookie.lower()
    assert "domain" not in cookie.lower()  # the __Host- prefix forbids it


def test_cookie_flags_localhost_http() -> None:
    config = make_config(public_base_url="http://localhost:8000")
    r = TestClient(make_app(config), base_url="http://localhost:8000").post("/set")
    cookie = r.headers["set-cookie"]
    assert cookie.startswith("winnowbox_session=") and "secure" not in cookie.lower()
    assert "httponly" in cookie.lower() and "samesite=strict" in cookie.lower()


def test_session_round_trip_over_http_localhost_and_https() -> None:
    for url in ("http://localhost:8000", "https://app.example.com"):
        c = TestClient(make_app(make_config(public_base_url=url)), base_url=url)
        assert c.get("/me").status_code == 401
        assert c.post("/set").status_code == 200
        r = c.get("/me")
        assert r.status_code == 200 and len(r.json()["csrf"]) > 20


def test_cookie_name_depends_on_config_only() -> None:
    assert session_cookie_name(make_config(public_base_url="https://a.example.com")) == "__Host-winnowbox_session"
    assert session_cookie_name(make_config()) == "winnowbox_session"


def test_tampered_forged_and_expired_cookies_are_refused() -> None:
    config = make_config()
    c = TestClient(make_app(config), base_url="http://localhost:8000")
    c.post("/set")
    value = c.cookies.get("winnowbox_session")
    assert value is not None
    payload, sig = value.split(".")
    for bad in (f"{payload}.{sig[:-2]}xx", f"x{payload}.{sig}", payload, "", "a.b.c", f"{payload}."):
        c.cookies.clear()
        c.cookies.set("winnowbox_session", bad)
        assert c.get("/me").status_code == 401
    # A cookie signed with another key is refused.
    other = TestClient(make_app(make_config(core=CoreSecrets(session_key="z" * 40))), base_url="http://localhost:8000")
    other.post("/set")
    c.cookies.clear()
    c.cookies.set("winnowbox_session", other.cookies.get("winnowbox_session") or "")
    assert c.get("/me").status_code == 401


def test_cookie_expires_after_14_days(monkeypatch: pytest.MonkeyPatch) -> None:
    config = make_config()
    c = TestClient(make_app(config), base_url="http://localhost:8000")
    c.post("/set")  # signed as of T0
    monkeypatch.setattr(clock, "now", lambda: T0 + timedelta(days=14) - timedelta(seconds=1))
    assert c.get("/me").status_code == 200
    monkeypatch.setattr(clock, "now", lambda: T0 + timedelta(days=14))
    assert c.get("/me").status_code == 401


def test_changing_the_session_key_signs_everyone_out() -> None:
    config = make_config()
    app = make_app(config)
    c = TestClient(app, base_url="http://localhost:8000")
    c.post("/set")
    assert c.get("/me").status_code == 200
    app.state.config = make_config(core=CoreSecrets(session_key="n" * 40))
    assert c.get("/me").status_code == 401


def test_csrf_token_is_stable_per_session_and_differs_between_sessions() -> None:
    c1 = TestClient(make_app(make_config()), base_url="http://localhost:8000")
    c2 = TestClient(make_app(make_config()), base_url="http://localhost:8000")
    c1.post("/set")
    c2.post("/set")
    assert c1.get("/me").json() == c1.get("/me").json()
    assert c1.get("/me").json() != c2.get("/me").json()


def test_no_session_key_means_no_session() -> None:
    c = TestClient(make_app(make_config(core=CoreSecrets())), base_url="http://localhost:8000")
    c.cookies.set("winnowbox_session", "a.b")
    assert c.get("/me").status_code == 401


# ---------------------------------------------------------------- agent token


def test_agent_token() -> None:
    token = "agent-token-for-tests"
    config = make_config(core=CoreSecrets(agent_token_hash=hash_agent_token(token), session_key="k" * 40))
    c = TestClient(make_app(config))
    assert c.get("/agent", headers={"Authorization": f"Bearer {token}"}).status_code == 200
    assert c.get("/agent", headers={"Authorization": f"bearer {token}"}).status_code == 200
    for headers in (
        {},
        {"Authorization": "Bearer wrong"},
        {"Authorization": token},
        {"Authorization": "Bearer "},
        {"Authorization": "Basic abc"},
    ):
        r = c.get("/agent", headers=headers)
        assert r.status_code == 401 and r.json()["error"]["code"] == "unauthorized"
        assert r.headers["www-authenticate"] == "Bearer"


def test_agent_token_without_a_stored_hash_is_never_accepted() -> None:
    c = TestClient(make_app(make_config(core=CoreSecrets(session_key="k" * 40))))
    assert c.get("/agent", headers={"Authorization": "Bearer "}).status_code == 401
    assert c.get("/agent", headers={"Authorization": "Bearer x"}).status_code == 401


def test_agent_token_cannot_open_a_session_route() -> None:
    token = "agent-token-for-tests"
    config = make_config(core=CoreSecrets(agent_token_hash=hash_agent_token(token), session_key="k" * 40))
    assert TestClient(make_app(config)).get("/me", headers={"Authorization": f"Bearer {token}"}).status_code == 401


# ---------------------------------------------------------------- check_login (database)


async def attempt(conn: Conn, address: str, password: str, now: datetime) -> Any:
    return await check_login(conn, address=address, password=password, now=now, config=make_config())


async def fail_code(conn: Conn, address: str, password: str, now: datetime) -> ApiError:
    with pytest.raises(ApiError) as e:
        await attempt(conn, address, password, now)
    return e.value


async def test_login_success_returns_a_cookie_value(conn: Conn) -> None:
    value = await attempt(conn, "198.51.100.1", "correct horse", T0)
    assert "." in value and "correct" not in value


async def test_wrong_password_is_invalid_credentials(conn: Conn) -> None:
    e = await fail_code(conn, "198.51.100.1", "nope", T0)
    assert (e.status_code, e.code) == (401, "invalid_credentials")


async def test_lockout_after_five_failures_per_address(conn: Conn) -> None:
    for i in range(LOGIN_PER_ADDRESS_LIMIT):
        assert (await fail_code(conn, "198.51.100.1", "nope", T0 + timedelta(seconds=i))).code == "invalid_credentials"
    e = await fail_code(conn, "198.51.100.1", "nope", T0 + timedelta(seconds=10))
    assert (e.status_code, e.code) == (429, "rate_limited")
    # Even the right password is refused while locked out.
    assert (await fail_code(conn, "198.51.100.1", "correct horse", T0 + timedelta(seconds=11))).code == "rate_limited"
    # Another address is not affected.
    assert await attempt(conn, "198.51.100.2", "correct horse", T0 + timedelta(seconds=12))


async def test_retry_after_counts_down_to_the_oldest_failure_leaving_the_window(conn: Conn) -> None:
    for i in range(5):
        await fail_code(conn, "198.51.100.1", "nope", T0 + timedelta(seconds=i * 10))
    e = await fail_code(conn, "198.51.100.1", "nope", T0 + timedelta(seconds=100))
    expected = int((T0 + LOGIN_WINDOW - (T0 + timedelta(seconds=100))).total_seconds()) + 1
    assert int(e.headers["Retry-After"]) == expected


async def test_lockout_ends_when_the_window_passes(conn: Conn) -> None:
    for i in range(5):
        await fail_code(conn, "198.51.100.1", "nope", T0 + timedelta(seconds=i))
    assert (
        await fail_code(conn, "198.51.100.1", "correct horse", T0 + LOGIN_WINDOW - timedelta(seconds=1))
    ).code == "rate_limited"
    assert await attempt(conn, "198.51.100.1", "correct horse", T0 + LOGIN_WINDOW + timedelta(seconds=5))


async def test_overall_limit_across_addresses(conn: Conn) -> None:
    for i in range(LOGIN_OVERALL_LIMIT):
        await fail_code(conn, f"198.51.100.{i % 250}", "nope", T0 + timedelta(seconds=i))  # never 5 from one address
    e = await fail_code(conn, "203.0.113.200", "correct horse", T0 + timedelta(seconds=60))
    assert (e.status_code, e.code) == (429, "rate_limited")


async def test_success_clears_that_addresses_failures(conn: Conn) -> None:
    for i in range(4):
        await fail_code(conn, "198.51.100.1", "nope", T0 + timedelta(seconds=i))
    await attempt(conn, "198.51.100.1", "correct horse", T0 + timedelta(seconds=5))
    for i in range(4):  # four more are allowed again
        assert (
            await fail_code(conn, "198.51.100.1", "nope", T0 + timedelta(seconds=10 + i))
        ).code == "invalid_credentials"


async def test_failed_tries_are_committed_even_if_the_request_rolls_back(dsn: str) -> None:
    c = await connect(dsn)
    try:
        await fail_code(c, "198.51.100.1", "nope", T0)
        await c.rollback()  # what get_conn does when the route raises
    finally:
        await c.close()
    c2 = await connect(dsn)  # a "restart": new connection, nothing in memory
    try:
        cur = await c2.execute("select count(*) as n from login_failures")
        row = await cur.fetchone()
        assert row is not None and row["n"] == 1
    finally:
        await c2.close()


async def test_counters_survive_a_restart(dsn: str) -> None:
    for _ in range(5):
        c = await connect(dsn)
        try:
            await fail_code(c, "198.51.100.1", "nope", T0)
        finally:
            await c.close()
    c = await connect(dsn)
    try:
        assert (await fail_code(c, "198.51.100.1", "correct horse", T0 + timedelta(seconds=1))).code == "rate_limited"
    finally:
        await c.close()


async def test_concurrent_wrong_guesses_cannot_exceed_the_limit(dsn: str) -> None:
    import asyncio

    async def one(i: int) -> str:
        c = await connect(dsn)
        try:
            with pytest.raises(ApiError) as e:
                await check_login(
                    c, address="198.51.100.1", password="nope", now=T0 + timedelta(seconds=i), config=make_config()
                )
            return str(e.value.code)
        finally:
            await c.close()

    codes = await asyncio.gather(*(one(i) for i in range(12)))
    assert codes.count("invalid_credentials") == LOGIN_PER_ADDRESS_LIMIT
    assert codes.count("rate_limited") == 12 - LOGIN_PER_ADDRESS_LIMIT


async def test_addresses_are_stored_hashed(conn: Conn) -> None:
    await fail_code(conn, "198.51.100.77", "nope", T0)
    cur = await conn.execute("select addr_hash from login_failures")
    rows = await cur.fetchall()
    assert rows and "198.51.100.77" not in rows[0]["addr_hash"]


async def test_login_is_refused_when_no_password_is_configured(conn: Conn) -> None:
    config = make_config(core=CoreSecrets(session_key="k" * 40))
    with pytest.raises(ApiError) as e:
        await check_login(conn, address="198.51.100.1", password="anything", now=T0, config=config)
    assert e.value.code == "invalid_credentials"


async def test_check_login_uses_configure_auth_when_no_config_is_passed(conn: Conn) -> None:
    configure_auth(make_config())
    assert await check_login(conn, address="198.51.100.1", password="correct horse", now=T0)
