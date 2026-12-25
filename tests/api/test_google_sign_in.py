"""Sign in with Google, against a fake Google: its token address and its keys are served by ``respx``.

Nothing here contacts Google. The fake checks what the real one would: the client's id and secret, the code, and
that the verifier matches the S256 challenge the browser was sent with.
"""

from __future__ import annotations

import base64
import hashlib
import json
from collections.abc import Iterator
from dataclasses import dataclass, field
from datetime import timedelta
from typing import Any
from urllib.parse import parse_qs, urlsplit

import httpx
import pytest
import respx
from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.asymmetric import padding, rsa

from app.core import clock
from app.core.auth import LOGIN_PER_ADDRESS_LIMIT
from app.core.config import config_for
from app.core.db import OWNER_ID
from app.core.google_signin import AUTH_URL, KEYS_URL, TOKEN_URL
from tests.conftest import ORIGIN, OWNER_EMAIL, PASSWORD, Wb, WbFactory
from tests.pgfixtures import system_connect

CLIENT_ID = "1234567890-abcdefg.apps.googleusercontent.com"
CLIENT_SECRET = "client-secret-for-tests"
CODE = "one-time-code-for-tests"
KID = "key-for-tests"
SUB = "109876543210987654321"
EMAIL = "new.person@example.com"
ENV = {"WINNOWBOX_GOOGLE": json.dumps({"client_id": CLIENT_ID, "client_secret": CLIENT_SECRET})}
OPEN = {**ENV, "SIGNUPS_OPEN": "1"}
FAILED = "/login?error=google"
COOKIE = "winnowbox_google"

GOOGLES_KEY = rsa.generate_private_key(public_exponent=65537, key_size=2048)
SOMEONE_ELSES_KEY = rsa.generate_private_key(public_exponent=65537, key_size=2048)


def b64(raw: bytes) -> str:
    return base64.urlsafe_b64encode(raw).decode().rstrip("=")


def signed(claims: dict[str, Any], *, key: rsa.RSAPrivateKey = GOOGLES_KEY, alg: str = "RS256") -> str:
    head = b64(json.dumps({"alg": alg, "kid": KID, "typ": "JWT"}).encode())
    body = b64(json.dumps(claims).encode())
    signature = key.sign(f"{head}.{body}".encode(), padding.PKCS1v15(), hashes.SHA256()) if alg == "RS256" else b""
    return f"{head}.{body}.{b64(signature)}"


@dataclass
class Google:
    """The fake. ``claims`` change what the next ID token says; ``token_status`` makes the token address fail."""

    mock: respx.MockRouter
    claims: dict[str, Any] = field(default_factory=dict)
    key: rsa.RSAPrivateKey = GOOGLES_KEY
    alg: str = "RS256"
    token_status: int = 200
    challenge: str = ""
    nonce: str = ""
    forms: list[dict[str, str]] = field(default_factory=list)

    def __post_init__(self) -> None:
        numbers = GOOGLES_KEY.public_key().public_numbers()
        jwk = {
            "kty": "RSA",
            "alg": "RS256",
            "use": "sig",
            "kid": KID,
            "n": b64(numbers.n.to_bytes(256, "big")),
            "e": b64(numbers.e.to_bytes(3, "big")),
        }
        self.keys = self.mock.get(KEYS_URL).mock(
            return_value=httpx.Response(200, json={"keys": [jwk]}, headers={"Cache-Control": "public, max-age=3600"})
        )
        self.token = self.mock.post(TOKEN_URL).mock(side_effect=self._token)

    def _token(self, request: httpx.Request) -> httpx.Response:
        form = {k: v[0] for k, v in parse_qs(request.content.decode()).items()}
        self.forms.append(form)
        challenge = b64(hashlib.sha256(form.get("code_verifier", "").encode()).digest())
        if self.token_status != 200:
            return httpx.Response(self.token_status, json={"error": "server_error"})
        if (
            form.get("grant_type") != "authorization_code"
            or form.get("code") != CODE
            or form.get("client_id") != CLIENT_ID
            or form.get("client_secret") != CLIENT_SECRET
            or form.get("redirect_uri") != f"{ORIGIN}/api/auth/google/callback"
            or challenge != self.challenge
        ):
            return httpx.Response(400, json={"error": "invalid_grant"})
        now = int(clock.now().timestamp())
        claims = {
            "iss": "https://accounts.google.com",
            "aud": CLIENT_ID,
            "azp": CLIENT_ID,
            "sub": SUB,
            "email": EMAIL,
            "email_verified": True,
            "nonce": self.nonce,
            "iat": now,
            "exp": now + 3600,
            **self.claims,
        }
        return httpx.Response(200, json={"id_token": signed(claims, key=self.key, alg=self.alg), "access_token": "x"})


@pytest.fixture
def google() -> Iterator[Google]:
    with respx.mock(assert_all_called=False) as mock:
        yield Google(mock)


def browser(wb: Wb) -> httpx.AsyncClient:
    """Another browser on the same app."""
    return httpx.AsyncClient(transport=httpx.ASGITransport(app=wb.app, raise_app_exceptions=False), base_url=ORIGIN)


async def start(client: httpx.AsyncClient, google: Google, **headers: str) -> dict[str, str]:
    """Choose "Continue with Google": returns what Google was asked, as the fake's consent page would read it."""
    r = await client.get("/api/auth/google/start", headers=headers)
    assert r.status_code == 303 and r.headers["location"].startswith(AUTH_URL + "?"), r.text
    asked = {k: v[0] for k, v in parse_qs(urlsplit(r.headers["location"]).query).items()}
    google.challenge, google.nonce = asked["code_challenge"], asked["nonce"]
    return asked


async def sign_in(client: httpx.AsyncClient, google: Google, **headers: str) -> httpx.Response:
    """The whole trip: to Google and back with its code."""
    asked = await start(client, google, **headers)
    return await client.get(
        "/api/auth/google/callback", params={"code": CODE, "state": asked["state"]}, headers=headers
    )


async def one(wb: Wb, sql: str, *params: Any) -> Any:
    async with await system_connect(wb.dsn) as conn:
        row = await (await conn.execute(sql, params)).fetchone()
    assert row is not None
    return next(iter(row.values()))


def refused(r: httpx.Response) -> bool:
    """Sent back to the sign-in page with nothing about the reason, and not signed in."""
    return r.status_code == 303 and r.headers["location"] == FAILED and "winnowbox_session" not in r.cookies


async def test_a_switched_off_account_is_refused(make_wb: WbFactory, google: Google) -> None:
    wb = await make_wb(login=False, env=OPEN)
    assert (await sign_in(wb.client, google)).headers["location"] == "/"
    async with await system_connect(wb.dsn) as conn:
        await conn.execute("update users set disabled_at = now() where google_sub = %s", (SUB,))
        await conn.execute("delete from sessions")
    other = browser(wb)
    r = await sign_in(other, google)
    assert (r.status_code, r.headers["location"]) == (303, "/login?error=switched_off")
    assert "winnowbox_session" not in r.cookies
    assert await one(wb, "select count(*) from sessions") == 0
    await other.aclose()


async def test_without_the_secret_the_routes_do_not_exist(make_wb: WbFactory, google: Google) -> None:
    wb = await make_wb(login=False)
    assert (await wb.client.get("/api/public-config")).json()["google_sign_in"] is False
    for path in ("/api/auth/google/start", "/api/auth/google/callback?code=x&state=y"):
        r = await wb.client.get(path)
        assert (r.status_code, r.json()["error"]["code"]) == (404, "not_found")
    assert not google.token.called and not google.keys.called

    on = await make_wb(login=False, env=ENV)
    assert (await on.client.get("/api/public-config")).json() == {
        "signups_open": False,
        "google_sign_in": True,
        "turnstile_site_key": None,
    }
    assert on.app.state.config.google_secrets is not None
    assert config_for(on.app.state.config, is_owner=False).google_secrets is None  # never in someone else's settings
    assert CLIENT_SECRET not in repr(on.app.state.config)


async def test_a_new_person_gets_an_account_and_signs_in_again(make_wb: WbFactory, google: Google) -> None:
    wb = await make_wb(login=False, env=OPEN)
    r = await wb.client.get("/api/auth/google/start")
    asked = {k: v[0] for k, v in parse_qs(urlsplit(r.headers["location"]).query).items()}
    assert asked["scope"] == "openid email profile" and asked["response_type"] == "code"
    assert asked["code_challenge_method"] == "S256" and asked["client_id"] == CLIENT_ID
    assert asked["redirect_uri"] == f"{ORIGIN}/api/auth/google/callback"
    assert len(asked["state"]) >= 40 and len(asked["nonce"]) >= 40 and asked["state"] != asked["nonce"]
    assert "access_type" not in asked and CLIENT_SECRET not in r.headers["location"]
    cookie = r.headers["set-cookie"].lower()
    assert cookie.startswith(COOKIE + "=") and "httponly" in cookie and "samesite=lax" in cookie
    assert "max-age=600" in cookie and "path=/" in cookie
    for secret in (asked["state"], asked["nonce"]):  # the browser's cookie is only a key to what the server keeps
        assert secret not in r.headers["set-cookie"]

    google.challenge, google.nonce = asked["code_challenge"], asked["nonce"]
    r = await wb.client.get("/api/auth/google/callback", params={"code": CODE, "state": asked["state"]})
    assert (r.status_code, r.headers["location"]) == (303, "/")
    cookies = " ".join(r.headers.get_list("set-cookie")).lower()
    assert "winnowbox_session=" in cookies and "samesite=strict" in cookies and "winnowbox_device=" in cookies
    assert len(google.forms) == 1 and len(google.forms[0]["code_verifier"]) >= 43

    user = (await wb.client.get("/api/session")).json()["user"]
    assert user == {
        "email": EMAIL,
        "is_owner": False,
        "features": ["inbox", "fresh_start"],
        "must_change_password": False,
        "mailbox": "sample",
        "has_password": False,
    }
    assert (await wb.client.get("/api/actions")).json()  # seeded, as a password sign-up is
    assert await one(wb, "select count(*) from users where google_sub = %s and password_hash is null", SUB) == 1
    assert await one(wb, "select count(*) from login_failures") == 0  # a good sign-in isn't a counted try
    assert await one(wb, "select count(*) from google_sign_in_states") == 0

    # Again, from another browser: the same account, found by Google's id even though the address changed there.
    google.claims = {"email": "renamed@example.com"}
    other = browser(wb)
    r = await sign_in(other, google)
    assert (r.status_code, r.headers["location"]) == (303, "/")
    assert (await other.get("/api/session")).json()["user"]["email"] == EMAIL
    assert await one(wb, "select count(*) from users") == 2
    assert google.keys.call_count == 1  # Google's keys are kept, not read at every sign-in

    # It has no password: none works, and the password change route can't give it one.
    csrf = (await other.get("/api/session")).json()["csrf_token"]
    r = await other.post(
        "/api/account/password",
        json={"current_password": "", "new_password": "a brand new password"},
        headers={"Origin": ORIGIN, "X-CSRF-Token": csrf},
    )
    assert r.status_code == 422
    r = await other.post(
        "/api/account/password",
        json={"current_password": "anything at all", "new_password": "a brand new password"},
        headers={"Origin": ORIGIN, "X-CSRF-Token": csrf},
    )
    assert (r.status_code, r.json()["error"]["code"]) == (403, "invalid_credentials")
    assert await one(wb, "select count(*) from users where password_hash is not null and not is_owner") == 0
    r = await browser(wb).post(
        "/api/login", json={"email": EMAIL, "password": "a brand new password"}, headers={"Origin": ORIGIN}
    )
    assert r.status_code == 401
    await other.aclose()


async def test_a_wrong_or_missing_state_is_refused(make_wb: WbFactory, google: Google) -> None:
    wb = await make_wb(login=False, env=OPEN)
    asked = await start(wb.client, google)
    r = await wb.client.get("/api/auth/google/callback", params={"code": CODE, "state": asked["state"][:-1] + "x"})
    assert refused(r)
    assert COOKIE + '=""' in r.headers["set-cookie"] or "max-age=0" in r.headers["set-cookie"].lower()
    # The right state no longer works either: it was used up by the wrong try.
    wb.client.cookies.clear()
    assert refused(await wb.client.get("/api/auth/google/callback", params={"code": CODE, "state": asked["state"]}))
    # A state from one browser is nothing in another, which has no cookie for it.
    asked = await start(wb.client, google)
    other = browser(wb)
    assert refused(await other.get("/api/auth/google/callback", params={"code": CODE, "state": asked["state"]}))
    await other.aclose()
    assert not google.token.called
    assert await one(wb, "select count(*) from users") == 1
    assert (await wb.client.get("/api/session")).status_code == 401


async def test_a_state_works_once_and_for_ten_minutes(make_wb: WbFactory, google: Google) -> None:
    wb = await make_wb(login=False, env=OPEN)
    asked = await start(wb.client, google)
    kept = wb.client.cookies[COOKIE]
    r = await wb.client.get("/api/auth/google/callback", params={"code": CODE, "state": asked["state"]})
    assert r.headers["location"] == "/"
    replay = browser(wb)  # someone who copied the cookie and the address Google sent the browser to
    replay.cookies.set(COOKIE, kept)
    assert refused(await replay.get("/api/auth/google/callback", params={"code": CODE, "state": asked["state"]}))
    assert google.token.call_count == 1
    await replay.aclose()

    late = browser(wb)
    asked = await start(late, google)
    clock.set_now(clock.now() + timedelta(minutes=10, seconds=1))
    assert refused(await late.get("/api/auth/google/callback", params={"code": CODE, "state": asked["state"]}))
    assert google.token.call_count == 1
    await late.aclose()


@pytest.mark.parametrize(
    "change",
    [
        {"claims": {"nonce": "someone-elses-nonce"}},
        {"claims": {"aud": "9999-other.apps.googleusercontent.com"}},
        {"claims": {"azp": "9999-other.apps.googleusercontent.com"}},
        {"claims": {"exp": 1_000_000_000}},
        {"claims": {"email_verified": False}},
        {"claims": {"email_verified": "true"}},
        {"claims": {"iss": "https://accounts.example.com"}},
        {"claims": {"sub": ""}},
        {"key": SOMEONE_ELSES_KEY},
        {"alg": "none"},
        {"alg": "HS256"},
        {"token_status": 500},
    ],
    ids=lambda change: next(iter(change.get("claims", change))),
)
async def test_a_bad_id_token_signs_nobody_in(make_wb: WbFactory, google: Google, change: dict[str, Any]) -> None:
    wb = await make_wb(login=False, env=OPEN)
    for name, value in change.items():
        setattr(google, name, value)
    r = await sign_in(wb.client, google)
    assert refused(r) and google.token.call_count == 1
    assert "set-cookie" not in r.headers or "winnowbox_session" not in r.headers["set-cookie"]
    assert await one(wb, "select count(*) from users") == 1
    assert await one(wb, "select count(*) from sessions") == 0
    assert await one(wb, "select count(*) from login_failures") == 1  # counted, as a wrong password is
    assert (await wb.client.get("/api/session")).status_code == 401


async def test_an_address_with_a_password_account_is_never_linked_by_its_address(
    make_wb: WbFactory, google: Google
) -> None:
    wb = await make_wb(login=False, env=OPEN)
    google.claims = {"email": OWNER_EMAIL.upper()}
    r = await sign_in(wb.client, google)
    assert r.status_code == 200 and r.headers["content-type"].startswith("text/html")
    assert "Sign in with your password" in r.text and OWNER_EMAIL not in r.text.lower()
    assert "winnowbox_session" not in " ".join(r.headers.get_list("set-cookie"))
    assert (await wb.client.get("/api/session")).status_code == 401
    assert await one(wb, "select google_sub from users where id = %s", OWNER_ID) is None
    assert await one(wb, "select count(*) from users") == 1
    await wb.login()  # the password still works, and the tries above did not count against it
    assert await one(wb, "select count(*) from login_failures") == 0


async def test_the_owner_is_linked_only_by_the_owners_command(
    make_wb: WbFactory, google: Google, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    import io

    from tests.scripts.conftest import load_script

    wb = await make_wb(login=False, env=ENV)  # sign-ups closed: linking doesn't need them
    script = load_script("owner_account")
    monkeypatch.setenv("DATABASE_URL", wb.dsn)
    monkeypatch.setattr("sys.stdin", io.StringIO("Owner.Google@Example.com\n"))
    assert script.main(["link-google"]) == 0
    assert "example.com" not in capsys.readouterr().out.lower()

    google.claims = {"email": "someone.else@example.com"}
    assert refused(await sign_in(wb.client, google))  # not the address the window is for
    google.claims = {"email": "owner.google@example.com"}
    r = await sign_in(browser(wb), google, **{"X-Forwarded-For": "203.0.113.20"})
    assert (r.status_code, r.headers["location"]) == (303, "/")
    assert await one(wb, "select google_sub from users where id = %s", OWNER_ID) == SUB
    assert await one(wb, "select google_link_email from users where id = %s", OWNER_ID) is None
    again = browser(wb)
    r = await sign_in(again, google, **{"X-Forwarded-For": "203.0.113.21"})
    user = (await again.get("/api/session")).json()["user"]
    assert (user["email"], user["is_owner"], user["mailbox"]) == (OWNER_EMAIL, True, "sample")
    await again.aclose()

    assert script.main(["unlink-google"]) == 0
    assert refused(await sign_in(browser(wb), google, **{"X-Forwarded-For": "203.0.113.22"}))


async def test_closed_sign_ups_make_no_account_but_existing_ones_sign_in(make_wb: WbFactory, google: Google) -> None:
    wb = await make_wb(login=False, env=ENV)
    assert refused(await sign_in(wb.client, google))
    assert await one(wb, "select count(*) from users") == 1
    async with await system_connect(wb.dsn) as conn:
        await conn.execute("insert into users (email, google_sub) values (%s, %s)", (EMAIL, SUB))
    r = await sign_in(browser(wb), google, **{"X-Forwarded-For": "203.0.113.30"})
    assert (r.status_code, r.headers["location"]) == (303, "/")


async def test_google_saying_no_and_too_many_tries(make_wb: WbFactory, google: Google) -> None:
    wb = await make_wb(login=False, env=OPEN)
    h = {"X-Forwarded-For": "203.0.113.40"}
    asked = await start(wb.client, google, **h)
    r = await wb.client.get(
        "/api/auth/google/callback", params={"error": "access_denied", "state": asked["state"]}, headers=h
    )
    assert refused(r) and not google.token.called
    for _ in range(LOGIN_PER_ADDRESS_LIMIT - 1):
        assert refused(await wb.client.get("/api/auth/google/callback?code=x&state=y", headers=h))
    # Five tries from this address: now even a good sign-in waits, and so does a password from there.
    assert refused(await sign_in(wb.client, google, **h))
    assert not google.token.called
    r = await wb.client.post(
        "/api/login", json={"email": OWNER_EMAIL, "password": PASSWORD}, headers={"Origin": ORIGIN, **h}
    )
    assert r.status_code == 429
    r = await sign_in(browser(wb), google, **{"X-Forwarded-For": "203.0.113.41"})  # someone else is not held up
    assert r.headers["location"] == "/"

    # Starting over and over doesn't fill the table: an address keeps its ten newest unfinished sign-ins.
    for _ in range(15):
        await start(wb.client, google, **h)
    assert await one(wb, "select count(*) from google_sign_in_states") == 10
