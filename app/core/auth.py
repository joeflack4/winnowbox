"""Login, sessions and the agent token (guide 11.1).

- Password: scrypt hash, ``hmac.compare_digest`` for every comparison.
- Cookie: a signed value, 14 days, ``HttpOnly``, ``SameSite=Strict``, path ``/``. On an https
  ``PUBLIC_BASE_URL`` it is named ``__Host-winnowbox_session`` and ``Secure``. For local use and
  tests on plain ``http://localhost`` (the only http origin ``Config`` accepts) it is named
  ``winnowbox_session`` without ``Secure``, because browsers and cookie jars refuse ``Secure``
  cookies on http. The choice comes from configuration, never from the request, so production
  cannot be downgraded by a header.
- Failed logins are counted in the database (``login_failures``): 5 per client address and 30 in
  total in 15 minutes.
- The agent API uses a bearer token compared by sha256 hash.
"""

from __future__ import annotations

import base64
import hashlib
import hmac
import ipaddress
import json
import os
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Any

from fastapi import Request, Response
from psycopg import AsyncConnection

from app.core import clock
from app.core.config import Config
from app.core.errors import ApiError

__all__ = [
    "AGENT_TOKEN_PREFIX",
    "COOKIE_MAX_AGE",
    "LOGIN_OVERALL_LIMIT",
    "LOGIN_PER_ADDRESS_LIMIT",
    "LOGIN_WINDOW",
    "SessionData",
    "check_login",
    "clear_session_cookie",
    "client_address",
    "configure_auth",
    "hash_agent_token",
    "hash_password",
    "make_session_cookie",
    "require_agent",
    "require_session",
    "session_cookie_name",
    "verify_password",
]

SCRYPT_N = 2**15
SCRYPT_R = 8
SCRYPT_P = 1
SCRYPT_MAXMEM = 128 * 1024 * 1024
SALT_BYTES = 16

COOKIE_MAX_AGE = timedelta(days=14)
LOGIN_WINDOW = timedelta(minutes=15)
LOGIN_PER_ADDRESS_LIMIT = 5
LOGIN_OVERALL_LIMIT = 30
LOGIN_LOCK_KEY = 7_452_031_119
AGENT_TOKEN_PREFIX = "Bearer "  # noqa: S105 (an HTTP scheme, not a secret)

_b64 = base64.urlsafe_b64encode
_unb64 = base64.urlsafe_b64decode


def _enc(raw: bytes) -> str:
    return _b64(raw).decode().rstrip("=")


def _dec(text: str) -> bytes:
    return _unb64(text + "=" * (-len(text) % 4))


# ---------------------------------------------------------------- passwords


def _scrypt(password: str, salt: bytes, n: int, r: int, p: int) -> bytes:
    return hashlib.scrypt(password.encode(), salt=salt, n=n, r=r, p=p, maxmem=SCRYPT_MAXMEM, dklen=32)


def hash_password(password: str, *, n: int = SCRYPT_N) -> str:
    """A self-describing scrypt hash: ``scrypt$N$r$p$salt$hash``. ``n`` is lowered only by tests."""
    salt = os.urandom(SALT_BYTES)
    return f"scrypt${n}${SCRYPT_R}${SCRYPT_P}${_enc(salt)}${_enc(_scrypt(password, salt, n, SCRYPT_R, SCRYPT_P))}"


def verify_password(password: str, stored_hash: str) -> bool:
    """Constant-time check of ``password`` against ``hash_password`` output. Bad hashes give ``False``."""
    try:
        scheme, n, r, p, salt, digest = stored_hash.split("$")
        if scheme != "scrypt":
            return False
        expected = _dec(digest)
        actual = _scrypt(password, _dec(salt), int(n), int(r), int(p))
    except (ValueError, TypeError):
        return False
    return hmac.compare_digest(actual, expected)


def hash_agent_token(token: str) -> str:
    """Hex sha256 of the agent bearer token: what ``agent_token_hash`` in the core secret holds."""
    return hashlib.sha256(token.encode()).hexdigest()


# ---------------------------------------------------------------- signed session values


@dataclass(frozen=True)
class SessionData:
    """What a valid session cookie gives a route. ``csrf_token`` is tied to this session."""

    csrf_token: str


@dataclass(frozen=True)
class _Auth:
    password_hash: str | None
    session_key: bytes | None


_auth = _Auth(None, None)


def configure_auth(config: Config) -> None:
    """Remember the password hash and session key for ``check_login`` (called by ``startup``)."""
    global _auth
    key = config.core.session_key
    _auth = _Auth(config.core.password_hash, key.encode() if key else None)


def _sign(key: bytes, payload: str) -> str:
    return _enc(hmac.new(key, payload.encode(), hashlib.sha256).digest())


def _csrf_for(key: bytes, sid: str) -> str:
    return _enc(hmac.new(key, b"csrf:" + sid.encode(), hashlib.sha256).digest())


def _make_cookie_value(key: bytes, now: datetime) -> str:
    payload = _enc(json.dumps({"sid": _enc(os.urandom(18)), "exp": int((now + COOKIE_MAX_AGE).timestamp())}).encode())
    return f"{payload}.{_sign(key, payload)}"


def _read_cookie_value(key: bytes, value: str, now: datetime) -> SessionData | None:
    try:
        payload, signature = value.split(".")
        if not hmac.compare_digest(signature, _sign(key, payload)):
            return None
        data: dict[str, Any] = json.loads(_dec(payload))
        if int(data["exp"]) <= now.timestamp():
            return None
        return SessionData(csrf_token=_csrf_for(key, str(data["sid"])))
    except (ValueError, KeyError, TypeError):
        return None


# ---------------------------------------------------------------- cookie helpers


def session_cookie_name(config: Config) -> str:
    """``__Host-winnowbox_session`` over https, ``winnowbox_session`` on plain-http localhost."""
    return "__Host-winnowbox_session" if config.secure_cookies else "winnowbox_session"


def make_session_cookie(response: Response, value: str, config: Config) -> None:
    """Set the session cookie (value from ``check_login``) on ``response``."""
    response.set_cookie(
        session_cookie_name(config),
        value,
        max_age=int(COOKIE_MAX_AGE.total_seconds()),
        path="/",
        secure=config.secure_cookies,
        httponly=True,
        samesite="strict",
    )


def clear_session_cookie(response: Response, config: Config) -> None:
    """Delete the session cookie (same attributes, so the browser matches it)."""
    response.delete_cookie(
        session_cookie_name(config), path="/", secure=config.secure_cookies, httponly=True, samesite="strict"
    )


# ---------------------------------------------------------------- request helpers


def client_address(request: Request) -> str:
    """The caller's address for throttling: the LAST entry of ``X-Forwarded-For`` (guide 11.1).

    Cloud Run appends the real client address, so earlier entries are whatever the caller sent
    and are ignored. Without the header (or with garbage in the last entry) the socket peer is used.
    """
    values = request.headers.getlist("x-forwarded-for")
    entries = [e.strip() for v in values for e in v.split(",") if e.strip()]
    if entries:
        try:
            return str(ipaddress.ip_address(entries[-1]))
        except ValueError:
            pass
    return request.client.host if request.client else "unknown"


async def require_session(request: Request) -> SessionData:
    """Dependency: the signed-in session, or ``401 unauthorized``."""
    config: Config = request.app.state.config
    key = config.core.session_key
    value = request.cookies.get(session_cookie_name(config))
    session = _read_cookie_value(key.encode(), value, clock.now()) if key and value else None
    if session is None:
        raise ApiError(401, "unauthorized", "Sign in required")
    return session


async def require_agent(request: Request) -> None:
    """Dependency for the agent API: ``Authorization: Bearer <token>`` against the stored hash."""
    config: Config = request.app.state.config
    header = request.headers.get("authorization", "")
    stored = config.core.agent_token_hash
    token = (
        header[len(AGENT_TOKEN_PREFIX) :]
        if header[: len(AGENT_TOKEN_PREFIX)].lower() == AGENT_TOKEN_PREFIX.lower()
        else ""
    )
    ok = stored is not None and bool(token) and hmac.compare_digest(hash_agent_token(token), stored.lower())
    if not ok:
        raise ApiError(401, "unauthorized", "Invalid agent token", headers={"WWW-Authenticate": "Bearer"})


# ---------------------------------------------------------------- login


def _addr_hash(address: str) -> str:
    return hashlib.sha256(b"winnowbox-login:" + address.encode()).hexdigest()[:32]


async def check_login(
    conn: AsyncConnection[Any], *, address: str, password: str, now: datetime, config: Config | None = None
) -> str:
    """Check the password and return a signed session cookie value.

    ``address`` is the client address (``client_address(request)``). Raises ``invalid_credentials``
    (401) or ``rate_limited`` (429 with ``Retry-After``). **Commits**: the failed-try row is
    committed before the error is raised, so a rolled-back request cannot undo it. ``config`` is
    for tests; the app uses what ``configure_auth`` stored.
    """
    if config is not None:
        configure_auth(config)
    password_hash, key = _auth.password_hash, _auth.session_key
    addr = _addr_hash(address)
    since = now - LOGIN_WINDOW

    await conn.rollback()  # leave nothing pending; the lock below starts a fresh transaction
    await conn.execute("select pg_advisory_xact_lock(%s)", (LOGIN_LOCK_KEY,))
    await conn.execute("delete from login_failures where failed_at <= %s", (since,))
    cur = await conn.execute(
        "select count(*) filter (where addr_hash = %s) as mine, count(*) as total, "
        "min(failed_at) filter (where addr_hash = %s) as oldest_mine, min(failed_at) as oldest "
        "from login_failures where failed_at > %s",
        (addr, addr, since),
    )
    row = await cur.fetchone()
    assert row is not None
    if row["mine"] >= LOGIN_PER_ADDRESS_LIMIT or row["total"] >= LOGIN_OVERALL_LIMIT:
        oldest = row["oldest_mine"] if row["mine"] >= LOGIN_PER_ADDRESS_LIMIT else row["oldest"]
        retry = max(1, int((oldest + LOGIN_WINDOW - now).total_seconds()) + 1)
        await conn.commit()
        raise ApiError(
            429, "rate_limited", "Too many sign-in attempts. Try again later.", headers={"Retry-After": str(retry)}
        )

    if password_hash and key and verify_password(password, password_hash):
        await conn.execute("delete from login_failures where addr_hash = %s", (addr,))
        await conn.commit()
        return _make_cookie_value(key, now)

    await conn.execute("insert into login_failures (addr_hash, failed_at) values (%s, %s)", (addr, now))
    await conn.commit()
    raise ApiError(401, "invalid_credentials", "Wrong password")
