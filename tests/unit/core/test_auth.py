"""Passwords, sessions, cookies, the agent token and sign-in throttling."""

from __future__ import annotations

import asyncio
from datetime import UTC, datetime, timedelta

import pytest
from fastapi import Depends, FastAPI, Request, Response
from fastapi.testclient import TestClient
from starlette.requests import Request as StarletteRequest

from app.core.auth import (
    LOGIN_PER_ADDRESS_LIMIT,
    LOGIN_PER_EMAIL_LIMIT,
    LOGIN_WINDOW,
    SESSIONS_KEPT,
    SESSIONS_PER_HOUR,
    SessionData,
    _read_session,
    change_password,
    client_address,
    end_session,
    hash_agent_token,
    hash_password,
    make_session_cookie,
    prepare_owner,
    require_agent,
    require_session,
    session_cache,
    session_cookie_name,
    sign_in,
    sign_up,
    verify_password,
)
from app.core.config import Config, CoreSecrets
from app.core.db import OWNER_ID, Database
from app.core.errors import ApiError, install_error_handlers

from .conftest import make_config, put_session

T0 = datetime(2031, 5, 5, 12, 0, tzinfo=UTC)
CONFIG = make_config(
    core=CoreSecrets(
        password_hash=hash_password("correct horse", n=2**4), session_key="k" * 40, owner_email="owner@example.com"
    )
)
OPEN = CONFIG.model_copy(update={"signups_open": True})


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
    assert client_address(request_with([(b"x-forwarded-for", b"2001:DB8:0:0::1")])) == "2001:db8::/64"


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
        make_session_cookie(response, put_session(app), config)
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


def test_unknown_cookies_are_refused_without_a_lookup() -> None:
    c = TestClient(make_app(make_config()), base_url="http://localhost:8000")
    c.post("/set")
    for bad in ("", "a.b", "x" * 101):  # none of these can be a session, so the database isn't asked
        c.cookies.clear()
        c.cookies.set("winnowbox_session", bad)
        assert c.get("/me").status_code == 401


def test_csrf_token_is_stable_per_session_and_differs_between_sessions() -> None:
    c1 = TestClient(make_app(make_config()), base_url="http://localhost:8000")
    c2 = TestClient(make_app(make_config()), base_url="http://localhost:8000")
    c1.post("/set")
    c2.post("/set")
    assert c1.get("/me").json() == c1.get("/me").json()
    assert c1.get("/me").json() != c2.get("/me").json()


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


# ---------------------------------------------------------------- sign-in (database)

EMAIL = "owner@example.com"
RIGHT = "correct horse"


@pytest.fixture
async def db(dsn: str) -> Database:
    database = Database(dsn)
    await prepare_owner(database, CONFIG)
    return database


async def attempt(db: Database, address: str, password: str = RIGHT, *, email: str = EMAIL, now: datetime = T0) -> str:
    return (await sign_in(db, CONFIG, address=address, email=email, password=password, now=now)).token


async def fail_code(
    db: Database, address: str, password: str = "no", *, email: str = EMAIL, now: datetime = T0
) -> ApiError:
    with pytest.raises(ApiError) as e:
        await attempt(db, address, password, email=email, now=now)
    return e.value


async def test_sign_in_gives_a_session_that_ends_after_14_days_or_at_sign_out(db: Database) -> None:
    token = await attempt(db, "10.0.0.1", email=" Owner@Example.com ")
    session = await _read_session(db, token, T0)
    assert session is not None and session.user.is_owner and session.user.email == EMAIL
    session_cache(db).clear()
    assert await _read_session(db, token, T0 + timedelta(days=14)) is None
    assert await _read_session(db, token, T0) is not None
    await end_session(db, token, OWNER_ID)
    assert await _read_session(db, token, T0) is None


async def test_wrong_password_and_unknown_email_look_the_same(db: Database) -> None:
    a = await fail_code(db, "10.0.0.1")
    b = await fail_code(db, "10.0.0.2", email="nobody@example.com")
    assert (
        (a.status_code, a.code, a.message)
        == (b.status_code, b.code, b.message)
        == (401, "invalid_credentials", a.message)
    )


async def test_an_address_is_stopped_after_five_wrong_tries_until_the_window_passes(db: Database) -> None:
    for i in range(LOGIN_PER_ADDRESS_LIMIT):
        assert (await fail_code(db, "10.0.0.1", email=f"p{i}@example.com")).status_code == 401
    refused = await fail_code(db, "10.0.0.1", RIGHT)
    assert refused.status_code == 429 and int(refused.headers["Retry-After"]) == 15 * 60 + 1
    assert await attempt(db, "10.0.0.2")  # another address isn't stopped
    assert await attempt(db, "10.0.0.1", now=T0 + LOGIN_WINDOW)


async def test_a_stranger_cannot_lock_the_owner_out_of_a_browser_they_use(db: Database) -> None:
    known = await sign_in(db, CONFIG, address="10.0.0.1", email=EMAIL, password=RIGHT, now=T0)
    for i in range(LOGIN_PER_EMAIL_LIMIT):
        assert (await fail_code(db, f"10.9.0.{i}")).status_code == 401
    refused = await fail_code(db, "10.9.0.99", RIGHT)  # guessing from many addresses stops...
    assert refused.status_code == 429
    async with db.system() as conn:
        assert "10.9.0" not in str(await (await conn.execute("select * from login_failures")).fetchall())
    again = await sign_in(  # ...and the owner's own browser still gets in, from anywhere
        db, CONFIG, address="10.0.0.77", email=EMAIL, password=RIGHT, now=T0, device=known.device
    )
    assert again.device == known.device and await _read_session(db, again.token, T0)
    session = await _read_session(db, known.token, T0)
    assert session is not None  # and can change the password
    await change_password(db, CONFIG, session.user, address="b", current=RIGHT, new="a new password", now=T0)


async def test_right_passwords_are_limited_too(db: Database) -> None:
    for _ in range(SESSIONS_PER_HOUR):
        await attempt(db, "10.0.0.1")
    assert (await fail_code(db, "10.0.0.1", RIGHT)).status_code == 429
    later = T0 + timedelta(hours=2)
    await attempt(db, "10.0.0.1", now=later)
    async with db.system() as conn:
        row = await (await conn.execute("select count(*) as n from sessions")).fetchone()
    assert row == {"n": SESSIONS_KEPT}


async def test_guesses_at_the_same_moment_cannot_pass_the_limit(db: Database) -> None:
    results = await asyncio.gather(*(attempt(db, "10.0.0.1", f"no{i}") for i in range(12)), return_exceptions=True)
    codes = [r.status_code for r in results if isinstance(r, ApiError)]
    assert codes.count(401) == LOGIN_PER_ADDRESS_LIMIT and codes.count(429) == 12 - LOGIN_PER_ADDRESS_LIMIT


async def test_the_owner_keeps_a_password_chosen_in_the_app(db: Database) -> None:
    token = await attempt(db, "10.0.0.1")
    other = await attempt(db, "10.0.0.1")
    session = await _read_session(db, token, T0)
    assert session is not None
    with pytest.raises(ApiError) as e:
        await change_password(db, CONFIG, session.user, address="a", current="wrong", new="a new password", now=T0)
    assert e.value.status_code == 403
    new = await change_password(db, CONFIG, session.user, address="a", current=RIGHT, new="a new password", now=T0)
    assert await _read_session(db, other, T0) is None and await _read_session(db, new, T0) is not None
    await prepare_owner(db, CONFIG)  # a restart
    assert (await fail_code(db, "10.0.0.3", RIGHT)).status_code == 401
    assert await attempt(db, "10.0.0.1", "a new password")


async def test_sign_up_limits_and_refusals(db: Database) -> None:
    async def up(email: str, address: str = "10.0.0.7", config: Config = OPEN, password: str = "long enough") -> str:
        try:
            await sign_up(db, config, address=address, email=email, password=password, features=["inbox"], now=T0)
        except ApiError as e:
            return e.code
        return "ok"

    assert await up("a@example.com", config=CONFIG) == "signups_closed"
    assert await up("not an address") == "validation_error"
    assert await up("a@example.com") == "ok"
    assert await up("A@example.com") == "email_taken"
    assert await up(EMAIL) == "email_taken"
    assert [await up(f"b{i}@example.com") for i in range(3)] == ["ok", "ok", "rate_limited"]
