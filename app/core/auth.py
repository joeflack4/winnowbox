"""Accounts, sign-in, sessions and the agent token (guide 11.1, docs/plans/accounts-and-fresh-start.md).

- Password: scrypt hash, compared in constant time. Hashing takes 32 MB and 50 ms or more, so it runs in a thread,
  at most two at a time, and never while a database connection is held.
- Session: a random value in a cookie, and its sha256 in the ``sessions`` table for 14 days. Sign-out and a password
  change end sessions at once. The cookie is ``HttpOnly``, ``SameSite=Strict``, path ``/``. On an https
  ``PUBLIC_BASE_URL`` it is named ``__Host-winnowbox_session`` and ``Secure``. For local use and tests on plain
  ``http://localhost`` (the only http origin ``Config`` accepts) it is named ``winnowbox_session`` without
  ``Secure``, because browsers and cookie jars refuse ``Secure`` cookies on http. The choice comes from
  configuration, never from the request, so production cannot be downgraded by a header.
- Tries are counted in the database before the password is checked, and taken back when it was right: per address,
  and per email. The email limit doesn't stop a browser that signed in to that account in the last 90 days (it
  has a cookie of its own for that), so a stranger can't lock people out of the browsers they use.
- An unknown email and a wrong password get the same answer after the same work.
- The agent API uses a bearer token compared by sha256 hash. It acts for the owner.
- Google sign-in (``sign_in_with_google``; the protocol is in ``app/core/google_signin.py``): an account is found
  by Google's own id for the person, never by the address. A new Google person gets a new account only while
  sign-ups are open. An address that already has an account is never given the Google id here: only
  ``scripts/owner_account.py link-google`` opens a short window for the owner's own account.
- The owner can switch an account off (``app/core/owner.py``). Its sessions are removed, a session is never read
  for it, and a right password or Google sign-in is answered with ``account_disabled``. A wrong password gets the
  usual answer, so only the person can learn that the account is off.
- With the Turnstile secret, a password sign-up needs a passed bot check (``app/core/turnstile.py``). A Google
  sign-up doesn't: Google has its own.
- An account made with Google has no password. It can't set one with the password change route, which needs the
  current password, and it can't sign in with a password. Adding a password to it is a later feature.

These functions take the ``Database`` and open their own short system connections.
"""

from __future__ import annotations

import asyncio
import base64
import hashlib
import hmac
import ipaddress
import os
import re
import time
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Any, TypeGuard
from uuid import UUID

from fastapi import Request, Response
from psycopg import AsyncConnection

from app.core import alerts, clock, turnstile
from app.core.alerts import DELETED_SIGNUP
from app.core.config import Config
from app.core.db import OWNER_ID, Database
from app.core.errors import ApiError
from app.core.seed import seed

__all__ = [
    "AGENT_TOKEN_PREFIX",
    "CONFIRM_PER_ACCOUNT_LIMIT",
    "COOKIE_MAX_AGE",
    "DELETED_SIGNUP",
    "FEATURES",
    "LOGIN_PER_ADDRESS_LIMIT",
    "LOGIN_PER_EMAIL_LIMIT",
    "LOGIN_WINDOW",
    "USE_PASSWORD",
    "SessionData",
    "SignedIn",
    "User",
    "address_key",
    "change_password",
    "clear_session_cookie",
    "client_address",
    "confirm_identity",
    "confirm_key",
    "count_address_try",
    "device_cookie_name",
    "email_key",
    "end_session",
    "forget_try",
    "hash_agent_token",
    "hash_password",
    "make_session_cookie",
    "make_sign_in_cookies",
    "normalize_email",
    "prepare_owner",
    "require_agent",
    "require_session",
    "session_cookie_name",
    "set_features",
    "sign_in",
    "sign_in_with_google",
    "sign_up",
    "signed_message",
    "verify_password",
]

SCRYPT_N = 2**15
SCRYPT_R = 8
SCRYPT_P = 1
SCRYPT_MAXMEM = 128 * 1024 * 1024
SALT_BYTES = 16
#: Hashes at the same time (32 MB each, and the container has 512 MB), and how many may wait.
HASHES_AT_ONCE = 2
HASHES_WAITING = 20

COOKIE_MAX_AGE = timedelta(days=14)
LOGIN_WINDOW = timedelta(minutes=15)
LOGIN_PER_ADDRESS_LIMIT = 5
LOGIN_PER_EMAIL_LIMIT = 30
SESSIONS_PER_HOUR = 20
SESSIONS_KEPT = 20
SESSION_WINDOW = timedelta(hours=1)
KNOWN_DEVICE_FOR = timedelta(days=90)
SIGNUP_PER_ADDRESS_LIMIT = 5
SIGNUP_ADDRESS_WINDOW = timedelta(hours=1)
SIGNUP_OVERALL_LIMIT = 200
SIGNUP_OVERALL_WINDOW = timedelta(days=1)
#: Tries at one's own password (changing it, deleting the account) in ``LOGIN_WINDOW``, from any address.
CONFIRM_PER_ACCOUNT_LIMIT = 10
SWITCHED_OFF = "This account is switched off."
AGENT_TOKEN_PREFIX = "Bearer "  # noqa: S105 (an HTTP scheme, not a secret)
PLACEHOLDER_OWNER_EMAIL = "owner@localhost"
FEATURES = ("inbox", "fresh_start")

#: What a person with a temporary password may still do.
_OPEN_BEFORE_PASSWORD_CHANGE = frozenset(
    {("GET", "/api/session"), ("POST", "/api/logout"), ("POST", "/api/account/password")}
)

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


#: Checked when an email has no account, so that it takes as long as a wrong password. No password matches it.
_NO_ACCOUNT_HASH = f"scrypt${SCRYPT_N}${SCRYPT_R}${SCRYPT_P}${_enc(bytes(SALT_BYTES))}${_enc(bytes(32))}"


class _HashGate:
    """At most ``HASHES_AT_ONCE`` hashes run and ``HASHES_WAITING`` wait. More get "busy, try again"."""

    def __init__(self) -> None:
        self._loop: asyncio.AbstractEventLoop | None = None
        self._running = asyncio.Semaphore(HASHES_AT_ONCE)
        self._waiting = 0

    async def run[T](self, func: Any, *args: Any) -> T:
        loop = asyncio.get_running_loop()
        if self._loop is not loop:  # tests use a new loop each
            self._loop, self._running, self._waiting = loop, asyncio.Semaphore(HASHES_AT_ONCE), 0
        if self._waiting >= HASHES_WAITING:
            raise ApiError(429, "rate_limited", "Busy. Try again in a moment.", headers={"Retry-After": "5"})
        self._waiting += 1
        try:
            async with self._running:
                result: T = await asyncio.to_thread(func, *args)
                return result
        finally:
            self._waiting -= 1


_gate = _HashGate()


def hash_agent_token(token: str) -> str:
    """Hex sha256 of the agent bearer token: what ``agent_token_hash`` in the core secret holds."""
    return hashlib.sha256(token.encode()).hexdigest()


# ---------------------------------------------------------------- people and sessions


@dataclass(frozen=True)
class User:
    """The signed-in person. ``require_session`` puts it on ``request.state.user``."""

    id: UUID
    email: str
    is_owner: bool
    must_change_password: bool
    features: tuple[str, ...]
    has_password: bool = True


@dataclass(frozen=True)
class SessionData:
    """What a valid session cookie gives a route. ``csrf_token`` is tied to this session."""

    csrf_token: str
    user: User


_USER_COLUMNS = "id, email, is_owner, must_change_password, features, password_hash is not null as has_password"
_EMAIL = re.compile(r"[^\s@<>\"(),:;\\\x00-\x1f\x7f]{1,64}@[a-z0-9](?:[a-z0-9.-]*[a-z0-9])?")


def _user(row: dict[str, Any]) -> User:
    return User(
        row["id"],
        row["email"],
        row["is_owner"],
        row["must_change_password"],
        tuple(row["features"]),
        row["has_password"],
    )


def normalize_email(email: str) -> str | None:
    """The address as it is stored (trimmed, lower case), or ``None`` when it can't be one."""
    value = email.strip().lower()
    return value if 3 <= len(value) <= 254 and value.isascii() and _EMAIL.fullmatch(value) else None


def _token_hash(token: str) -> str:
    return hashlib.sha256(b"winnowbox-session:" + token.encode()).hexdigest()


def _is_token(value: str | None) -> TypeGuard[str]:
    return value is not None and re.fullmatch(r"[A-Za-z0-9_-]{20,100}", value) is not None


def _csrf_for(token: str) -> str:
    return _enc(hmac.new(token.encode(), b"winnowbox-csrf", hashlib.sha256).digest())


class _SessionCache:
    """Sessions read in the last seconds, so a request needs one database connection and not two.

    Ending a session or changing a person removes the entry here at once. A second instance (only while a new
    version replaces an old one) notices within ``SECONDS``.
    """

    SECONDS = 20.0
    MAX = 500

    def __init__(self) -> None:
        self._items: dict[str, tuple[float, datetime, User]] = {}
        #: Goes up whenever entries are removed: a session read before that is not put back.
        self.generation = 0

    def get(self, token_hash: str, now: datetime) -> User | None:
        item = self._items.get(token_hash)
        if item is None:
            return None
        read_at, expires, user = item
        if time.monotonic() - read_at > self.SECONDS or expires <= now:
            self._items.pop(token_hash, None)
            return None
        return user

    def put(self, token_hash: str, expires: datetime, user: User, generation: int | None = None) -> None:
        if generation is not None and generation != self.generation:
            return
        if len(self._items) >= self.MAX:
            self._items.clear()
        self._items[token_hash] = (time.monotonic(), expires, user)

    def clear(self) -> None:
        self.generation += 1
        self._items.clear()

    def drop_user(self, user_id: UUID) -> None:
        self.generation += 1
        self._items = {k: v for k, v in self._items.items() if v[2].id != user_id}


def session_cache(db: Database) -> _SessionCache:
    """The cache that belongs to ``db`` (so two apps in one process share nothing)."""
    cache: _SessionCache | None = getattr(db, "_winnowbox_sessions", None)
    if cache is None:
        cache = _SessionCache()
        db._winnowbox_sessions = cache  # type: ignore[attr-defined]
    return cache


@dataclass(frozen=True)
class SignedIn:
    """What a sign-in gives the browser: the session cookie's value, and the value that marks a known browser."""

    token: str
    device: str


async def _remember_device(conn: AsyncConnection[Any], user_id: UUID, device: str | None, now: datetime) -> str:
    """Keep the browser's value if it has one that looks right, and note that it signed in to this account."""
    value = device if _is_token(device) else _enc(os.urandom(32))
    await conn.execute(
        "insert into known_devices (user_id, device_hash, seen_at) values (%s, %s, %s) "
        "on conflict (user_id, device_hash) do update set seen_at = excluded.seen_at",
        (user_id, _token_hash(value), now),
    )
    await conn.execute(
        "delete from known_devices where user_id = %s and device_hash not in "
        "(select device_hash from known_devices where user_id = %s order by seen_at desc limit %s)",
        (user_id, user_id, SESSIONS_KEPT),
    )
    return value


async def _new_session(conn: AsyncConnection[Any], user_id: UUID, now: datetime) -> str:
    token = _enc(os.urandom(32))
    await conn.execute(  # the oldest go when there are too many
        "delete from sessions where user_id = %s and (expires_at <= %s or token_hash not in "
        "(select token_hash from sessions where user_id = %s order by created_at desc limit %s))",
        (user_id, now, user_id, SESSIONS_KEPT - 1),
    )
    await conn.execute(
        "insert into sessions (token_hash, user_id, created_at, expires_at) values (%s, %s, %s, %s)",
        (_token_hash(token), user_id, now, now + COOKIE_MAX_AGE),
    )
    return token


async def _read_session(db: Database, token: str, now: datetime) -> SessionData | None:
    if not _is_token(token):
        return None
    hashed = _token_hash(token)
    cache = session_cache(db)
    user = cache.get(hashed, now)
    if user is None:
        generation = cache.generation
        async with db.system() as conn:
            cur = await conn.execute(
                f"select {', '.join('u.' + c for c in _USER_COLUMNS.split(', '))}, s.expires_at "  # noqa: S608
                "from sessions s join users u on u.id = s.user_id where s.token_hash = %s and s.expires_at > %s "
                "and u.disabled_at is null",
                (hashed, now),
            )
            row = await cur.fetchone()
        if row is None:
            return None
        user = _user(row)
        cache.put(hashed, row["expires_at"], user, generation)
    return SessionData(csrf_token=_csrf_for(token), user=user)


async def end_session(db: Database, token: str | None, user_id: UUID) -> None:
    """Sign out: the session can't be used again, even by someone who copied the cookie."""
    if token:
        async with db.system() as conn:
            await conn.execute(
                "delete from sessions where token_hash = %s and user_id = %s", (_token_hash(token), user_id)
            )
    session_cache(db).drop_user(user_id)


# ---------------------------------------------------------------- cookie helpers


def session_cookie_name(config: Config) -> str:
    """``__Host-winnowbox_session`` over https, ``winnowbox_session`` on plain-http localhost."""
    return "__Host-winnowbox_session" if config.secure_cookies else "winnowbox_session"


def device_cookie_name(config: Config) -> str:
    return "__Host-winnowbox_device" if config.secure_cookies else "winnowbox_device"


def make_sign_in_cookies(response: Response, signed_in: SignedIn, config: Config) -> None:
    """Set the session cookie and the known browser's cookie, which only the sign-in limits use."""
    make_session_cookie(response, signed_in.token, config)
    response.set_cookie(
        device_cookie_name(config),
        signed_in.device,
        max_age=int(KNOWN_DEVICE_FOR.total_seconds()),
        path="/",
        secure=config.secure_cookies,
        httponly=True,
        samesite="strict",
    )


def make_session_cookie(response: Response, value: str, config: Config) -> None:
    """Set the session cookie (value from ``sign_in``) on ``response``."""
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
    An IPv6 network of 64 bits counts as one address, because one home has all of it.
    """
    values = request.headers.getlist("x-forwarded-for")
    entries = [e.strip() for v in values for e in v.split(",") if e.strip()]
    if entries:
        try:
            address = ipaddress.ip_address(entries[-1])
        except ValueError:
            pass
        else:
            if isinstance(address, ipaddress.IPv6Address):
                if address.ipv4_mapped:
                    return str(address.ipv4_mapped)
                return str(ipaddress.ip_network((address, 64), strict=False))
            return str(address)
    return request.client.host if request.client else "unknown"


async def require_session(request: Request) -> SessionData:
    """Dependency: the signed-in session, or ``401 unauthorized``. Sets ``request.state.user``, which decides whose
    data, mailbox and settings the rest of the request can reach. Called more than once, it answers the same."""
    known: SessionData | None = getattr(request.state, "session", None)
    if known is not None:
        return known
    config: Config = request.app.state.config
    value = request.cookies.get(session_cookie_name(config))
    session = await _read_session(request.app.state.pool, value, clock.now()) if value else None
    if session is None:
        raise ApiError(401, "unauthorized", "Sign in required")
    if (
        session.user.must_change_password
        and (request.method, request.scope.get("path", "")) not in _OPEN_BEFORE_PASSWORD_CHANGE
    ):
        raise ApiError(403, "password_change_required", "Choose a new password first")
    request.state.session = session
    request.state.user = session.user
    return session


async def require_agent(request: Request) -> None:
    """Dependency for the agent API: ``Authorization: Bearer <token>`` against the stored hash. Acts for the owner."""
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
    act_as_owner(request)


async def signed_message(request: Request) -> None:
    """Marks a route that has no session because another service signs what it sends. The route checks the signature
    itself, and gets nobody's connection, mailbox or runner."""


def act_as_owner(request: Request) -> None:
    """The rest of this request works on the owner's data: the agent API and the test hooks."""
    request.state.user = User(OWNER_ID, PLACEHOLDER_OWNER_EMAIL, True, False, FEATURES)


# ---------------------------------------------------------------- limits


def _keyed(config: Config, kind: str, value: str) -> str:
    """A hash that can't be turned back into the address or email without the app's key."""
    key = (config.core.session_key or "").encode()
    return hmac.new(key, f"{kind}:{value}".encode(), hashlib.sha256).hexdigest()[:32]


async def _lock(conn: AsyncConnection[Any], names: Sequence[str]) -> None:
    for name in sorted(names):  # always the same order, so two requests can't wait for each other
        await conn.execute("select pg_advisory_xact_lock(hashtextextended(%s, 0))", (name,))


def _too_many(oldest: datetime | None, window: timedelta, now: datetime, what: str) -> ApiError:
    retry = max(1, int(((oldest or now) + window - now).total_seconds()) + 1)
    return ApiError(
        429, "rate_limited", f"Too many {what} attempts. Try again later.", headers={"Retry-After": str(retry)}
    )


async def _count_login_try(
    db: Database,
    *,
    addr: str,
    email_hash: str,
    email: str | None,
    device: str | None,
    now: datetime,
    own: bool = False,
) -> tuple[int, dict[str, Any] | None]:
    """Record a try before the password is checked, so tries at the same moment can't pass the limit together.

    ``own``: a signed-in person typing their password again. ``email_hash`` is then ``confirm_key``, and the limit
    for the account holds from every address and browser, so a stolen session can't be used to guess.

    Returns the try's id (deleted again when the password was right) and the account's row."""
    since = now - LOGIN_WINDOW
    refused: ApiError | None = None
    async with db.system() as conn:
        await _lock(conn, [f"login-addr:{addr}", f"login-email:{email_hash}"])
        await conn.execute("delete from login_failures where failed_at <= %s", (since,))
        cur = await conn.execute(
            "select count(*) filter (where addr_hash = %(a)s) as by_addr, "
            "min(failed_at) filter (where addr_hash = %(a)s) as oldest_addr, "
            "count(*) filter (where email_hash = %(e)s) as by_email, "
            "min(failed_at) filter (where email_hash = %(e)s) as oldest_email "
            "from login_failures where addr_hash = %(a)s or email_hash = %(e)s",
            {"a": addr, "e": email_hash},
        )
        counts = await cur.fetchone()
        assert counts is not None
        cur = await conn.execute(
            "select u.id, u.is_owner, u.password_hash, exists (select 1 from known_devices k where k.user_id = u.id "
            "and k.device_hash = %s and k.seen_at > %s) as known, "
            "(select count(*) from sessions s where s.user_id = u.id and s.created_at > %s) as new_sessions, "
            "(select min(created_at) from sessions s where s.user_id = u.id and s.created_at > %s) as oldest_session "
            "from users u where u.email = %s",
            (_token_hash(device or ""), now - KNOWN_DEVICE_FOR, now - SESSION_WINDOW, now - SESSION_WINDOW, email),
        )
        account = await cur.fetchone()
        try_id = 0
        if counts["by_addr"] >= LOGIN_PER_ADDRESS_LIMIT:
            refused = _too_many(counts["oldest_addr"], LOGIN_WINDOW, now, "sign-in")
        elif own and counts["by_email"] >= CONFIRM_PER_ACCOUNT_LIMIT:
            refused = _too_many(counts["oldest_email"], LOGIN_WINDOW, now, "password")
        elif counts["by_email"] >= LOGIN_PER_EMAIL_LIMIT and not (own or (account and account["known"])):
            refused = _too_many(counts["oldest_email"], LOGIN_WINDOW, now, "sign-in")
        elif account and account["new_sessions"] >= SESSIONS_PER_HOUR:  # right passwords cost work too
            refused = _too_many(account["oldest_session"], SESSION_WINDOW, now, "sign-in")
        else:
            cur = await conn.execute(
                "insert into login_failures (addr_hash, email_hash, failed_at) values (%s, %s, %s) returning id",
                (addr, email_hash, now),
            )
            row = await cur.fetchone()
            assert row is not None
            try_id = row["id"]
    if refused:
        raise refused
    return try_id, account


async def _count_signup_try(db: Database, *, addr: str, now: datetime) -> None:
    """At most a few tries from one address in an hour, and a number of new accounts in a day for everyone."""
    refused: ApiError | None = None
    async with db.system() as conn:
        await _lock(conn, ["signup"])
        await conn.execute("delete from signup_attempts where attempted_at <= %s", (now - SIGNUP_OVERALL_WINDOW,))
        cur = await conn.execute(
            "select (select count(*) from users where created_at > %(d)s and not is_owner) "
            "+ (select count(*) from signup_attempts where addr_hash = %(x)s and attempted_at > %(d)s) as total, "
            "least((select min(created_at) from users where created_at > %(d)s and not is_owner), "
            "(select min(attempted_at) from signup_attempts where addr_hash = %(x)s and attempted_at > %(d)s)) "
            "as oldest, count(*) as mine, min(attempted_at) as oldest_mine "
            "from signup_attempts where addr_hash = %(a)s and attempted_at > %(s)s",
            {"a": addr, "s": now - SIGNUP_ADDRESS_WINDOW, "d": now - SIGNUP_OVERALL_WINDOW, "x": DELETED_SIGNUP},
        )
        row = await cur.fetchone()
        assert row is not None
        if row["mine"] >= SIGNUP_PER_ADDRESS_LIMIT:
            refused = _too_many(row["oldest_mine"], SIGNUP_ADDRESS_WINDOW, now, "sign-up")
        elif row["total"] >= SIGNUP_OVERALL_LIMIT:
            refused = _too_many(row["oldest"], SIGNUP_OVERALL_WINDOW, now, "sign-up")
        else:
            await conn.execute("insert into signup_attempts (addr_hash, attempted_at) values (%s, %s)", (addr, now))
    if refused:
        raise refused


# ---------------------------------------------------------------- sign in, sign up, change


async def sign_in(
    db: Database, config: Config, *, address: str, email: str, password: str, now: datetime, device: str | None = None
) -> SignedIn:
    """Check the password and return the new cookies' values. ``device`` is the browser's own cookie, if it has one.

    Raises ``invalid_credentials`` (401) or ``rate_limited`` (429 with ``Retry-After``)."""
    clean = normalize_email(email)
    addr = _keyed(config, "addr", address)
    email_hash = _keyed(config, "email", clean or email.strip().lower()[:300])
    try_id, account = await _count_login_try(db, addr=addr, email_hash=email_hash, email=clean, device=device, now=now)
    stored = account["password_hash"] if account else None
    try:
        right: bool = await _gate.run(verify_password, password, stored or _NO_ACCOUNT_HASH)
    except ApiError:  # busy: the password wasn't looked at, so it doesn't count
        async with db.system() as conn:
            await conn.execute("delete from login_failures where id = %s", (try_id,))
        raise
    if not (right and account and stored):
        raise ApiError(401, "invalid_credentials", "Wrong email or password")
    async with db.system() as conn:
        # The password may have changed, or the account been switched off, while it was being checked. The lock
        # keeps both from happening between here and the new session.
        cur = await conn.execute(
            "select disabled_at is not null as off from users where id = %s and password_hash = %s for no key update",
            (account["id"], stored),
        )
        current = await cur.fetchone()
        if current is None:
            raise ApiError(401, "invalid_credentials", "Wrong email or password")
        await conn.execute("delete from login_failures where addr_hash = %s and email_hash = %s", (addr, email_hash))
        if not current["off"]:
            known = await _remember_device(conn, account["id"], device, now)
            token = await _new_session(conn, account["id"], now)
            await conn.execute("update users set last_sign_in_at = %s where id = %s", (now, account["id"]))
    if current["off"]:  # after the block, so that the right password isn't counted as a wrong try
        raise ApiError(403, "account_disabled", SWITCHED_OFF)
    async with db.connection(account["id"]) as conn:  # what a newer version of the app adds
        await seed(conn, owner=account["is_owner"])
    return SignedIn(token, known)


async def sign_up(
    db: Database,
    config: Config,
    *,
    address: str,
    email: str,
    password: str,
    features: Sequence[str],
    now: datetime,
    bot_token: str | None = None,
) -> SignedIn:
    """Make an account and return its cookies' values.

    Raises ``signups_closed`` or ``bot_check_failed`` (403), ``validation_error`` (422), ``rate_limited`` (429) or
    ``email_taken`` (409)."""
    if not config.signups_open:
        raise ApiError(403, "signups_closed", "Sign-ups are closed at the moment")
    clean = normalize_email(email)
    if clean is None:
        raise ApiError(422, "validation_error", "That doesn't look like an email address")
    if password.strip().lower() == clean:
        raise ApiError(422, "validation_error", "Choose a password that isn't your email address")
    addr = _keyed(config, "addr", address)
    await _count_signup_try(db, addr=addr, now=now)
    # After the count, so that one address can't make the server ask Cloudflare without end.
    if config.turnstile_secrets is not None and not await turnstile.passed(config.turnstile_secrets, bot_token):
        raise ApiError(403, "bot_check_failed", "The bot check didn't pass. Try again.")
    hashed: str = await _gate.run(hash_password, password)
    async with db.system() as conn:
        cur = await conn.execute(
            "insert into users (email, password_hash, features, created_at, last_sign_in_at) "
            "values (%s, %s, %s, %s, %s) on conflict (email) do nothing returning id",
            (clean, hashed, _ordered(features), now, now),
        )
        row = await cur.fetchone()
        if row is None:
            raise ApiError(409, "email_taken", "There is already an account with that email")
        user_id: UUID = row["id"]
        device = await _remember_device(conn, user_id, None, now)
        token = await _new_session(conn, user_id, now)
    await alerts.signup_jump(db, threshold=config.signup_alert_per_hour, now=now)
    async with db.connection(user_id) as conn:  # if this fails, the next sign-in does it
        await seed(conn, owner=False)
    return SignedIn(token, device)


def email_key(config: Config, email: str) -> str:
    """An email address as the limits store it: a keyed hash."""
    return _keyed(config, "email", email)


def confirm_key(config: Config, email: str) -> str:
    """What tries at one's own password are counted under. Apart from sign-in tries, so that a stranger's wrong
    sign-ins can't stop a signed-in person changing the password or deleting the account."""
    return _keyed(config, "confirm", email)


def address_key(config: Config, address: str) -> str:
    """The caller's address as the limits store it: a keyed hash, never the address."""
    return _keyed(config, "addr", address)


async def count_address_try(db: Database, config: Config, *, address: str, now: datetime) -> int:
    """Count a sign-in try that has no email yet (Google's), against the same per-address limit as wrong passwords.

    Returns the try's id for ``forget_try`` when the sign-in was good. Raises ``rate_limited`` (429)."""
    addr = address_key(config, address)
    refused: ApiError | None = None
    try_id = 0
    async with db.system() as conn:
        await _lock(conn, [f"login-addr:{addr}"])
        await conn.execute("delete from login_failures where failed_at <= %s", (now - LOGIN_WINDOW,))
        cur = await conn.execute(
            "select count(*) as tries, min(failed_at) as oldest from login_failures where addr_hash = %s", (addr,)
        )
        counts = await cur.fetchone()
        assert counts is not None
        if counts["tries"] >= LOGIN_PER_ADDRESS_LIMIT:
            refused = _too_many(counts["oldest"], LOGIN_WINDOW, now, "sign-in")
        else:
            cur = await conn.execute(
                "insert into login_failures (addr_hash, failed_at) values (%s, %s) returning id", (addr, now)
            )
            row = await cur.fetchone()
            assert row is not None
            try_id = row["id"]
    if refused:
        raise refused
    return try_id


async def forget_try(db: Database, try_id: int) -> None:
    """Take back a try counted by ``count_address_try``: the sign-in was good."""
    async with db.system() as conn:
        await conn.execute("delete from login_failures where id = %s", (try_id,))


#: ``sign_in_with_google`` answers this when the address has an account that Google was never linked to.
USE_PASSWORD = "use_password"  # noqa: S105 (not a password)


async def sign_in_with_google(
    db: Database, config: Config, *, address: str, sub: str, email: str, now: datetime, device: str | None = None
) -> SignedIn | str:
    """Sign in the account that has this Google id, or make one. ``sub`` and ``email`` come from a checked ID token.

    - An account with this ``google_sub`` signs in, whatever its address is by now.
    - Otherwise, an account that ``scripts/owner_account.py link-google`` opened for this address in the last
      minutes gets the id and signs in.
    - Otherwise, an address that already has an account gets nothing: the answer is ``USE_PASSWORD``. The address
      alone never links an account, because whoever controls a Google account with that address would get in.
    - Otherwise a new account is made, with both features and no password, but only while sign-ups are open.

    Raises ``signups_closed`` or ``account_disabled`` (403), ``rate_limited`` (429) or ``email_taken`` (409)."""
    is_new = False
    async with db.system() as conn:
        cur = await conn.execute("select id, is_owner from users where google_sub = %s", (sub,))
        account = await cur.fetchone()
        if account is None:
            cur = await conn.execute(
                "update users set google_sub = %s, google_link_email = null, google_link_until = null "
                "where google_sub is null and google_link_email = %s and google_link_until > %s "
                "returning id, is_owner",
                (sub, email, now),
            )
            account = await cur.fetchone()
        if account is None:
            cur = await conn.execute("select 1 from users where email = %s", (email,))
            if await cur.fetchone() is not None:
                return USE_PASSWORD
    if account is None:
        if not config.signups_open:
            raise ApiError(403, "signups_closed", "Sign-ups are closed at the moment")
        await _count_signup_try(db, addr=address_key(config, address), now=now)
        is_new = True
    async with db.system() as conn:
        if account is None:
            cur = await conn.execute(
                "insert into users (email, google_sub, features, created_at) values (%s, %s, %s, %s) "
                "on conflict do nothing returning id, is_owner",
                (email, sub, list(FEATURES), now),
            )
            account = await cur.fetchone()
            if account is None:  # the address or the id got an account a moment ago
                raise ApiError(409, "email_taken", "There is already an account with that email")
        else:
            cur = await conn.execute(  # the lock: it can't be switched off between here and the new session
                "select disabled_at is not null as off from users where id = %s for no key update", (account["id"],)
            )
            current = await cur.fetchone()
            if current is None or current["off"]:
                raise ApiError(403, "account_disabled", SWITCHED_OFF)
            cur = await conn.execute(
                "select count(*) as n, min(created_at) as oldest from sessions where user_id = %s and created_at > %s",
                (account["id"], now - SESSION_WINDOW),
            )
            recent = await cur.fetchone()
            if recent is not None and recent["n"] >= SESSIONS_PER_HOUR:
                raise _too_many(recent["oldest"], SESSION_WINDOW, now, "sign-in")
        device = await _remember_device(conn, account["id"], None if is_new else device, now)
        token = await _new_session(conn, account["id"], now)
        await conn.execute("update users set last_sign_in_at = %s where id = %s", (now, account["id"]))
    if is_new:
        await alerts.signup_jump(db, threshold=config.signup_alert_per_hour, now=now)
    async with db.connection(account["id"]) as conn:  # if this fails, the next sign-in does it
        await seed(conn, owner=account["is_owner"])
    return SignedIn(token, device)


def _ordered(features: Sequence[str]) -> list[str]:
    chosen = [f for f in FEATURES if f in features]
    if not chosen or set(features) - set(FEATURES):
        raise ApiError(422, "validation_error", "Choose at least one feature")
    return chosen


async def change_password(
    db: Database, config: Config, user: User, *, address: str, current: str, new: str, now: datetime
) -> str:
    """Set a new password, end every session of this person, and return a new session cookie's value."""
    if current == new:
        raise ApiError(422, "validation_error", "Choose a password that you haven't used here")
    if new.strip().lower() == user.email:
        raise ApiError(422, "validation_error", "Choose a password that isn't your email address")
    addr = _keyed(config, "addr", address)
    try_id, account = await _count_login_try(
        db, addr=addr, email_hash=confirm_key(config, user.email), email=user.email, device=None, now=now, own=True
    )
    stored = account["password_hash"] if account else None
    try:
        right = stored is not None and await _gate.run(verify_password, current, stored)
        hashed: str = await _gate.run(hash_password, new) if right else ""
    except ApiError:  # busy: the password wasn't looked at, so it doesn't count
        async with db.system() as conn:
            await conn.execute("delete from login_failures where id = %s", (try_id,))
        raise
    if not right:
        raise ApiError(403, "invalid_credentials", "The current password isn't right")
    async with db.system() as conn:
        cur = await conn.execute(
            "update users set password_hash = %s, must_change_password = false "
            "where id = %s and password_hash = %s and disabled_at is null returning id",
            (hashed, user.id, stored),
        )
        if await cur.fetchone() is None:
            raise ApiError(403, "invalid_credentials", "The current password isn't right")
        await conn.execute("delete from login_failures where id = %s", (try_id,))
        await conn.execute("delete from sessions where user_id = %s", (user.id,))
        token = await _new_session(conn, user.id, now)
    session_cache(db).drop_user(user.id)
    return token


async def confirm_identity(
    db: Database, config: Config, user: User, *, address: str, password: str | None, email: str | None, now: datetime
) -> str | None:
    """Ask again who this is, before something that can't be undone. An account with a password needs it (tries are
    limited as at sign-in). One made with Google has none, so its email address is typed instead.

    Returns the password hash that was checked, or ``None``. Raises ``invalid_credentials`` (403),
    ``validation_error`` (422) or ``rate_limited`` (429)."""
    async with db.system() as conn:
        cur = await conn.execute("select password_hash from users where id = %s and disabled_at is null", (user.id,))
        row = await cur.fetchone()
    if row is None:
        raise ApiError(401, "unauthorized", "Sign in required")
    if row["password_hash"] is None:
        if normalize_email(email or "") != user.email:
            raise ApiError(422, "validation_error", "Type your email address exactly as it is shown")
        return None
    wrong = ApiError(403, "invalid_credentials", "The password isn't right")
    if not password:
        raise wrong
    try_id, account = await _count_login_try(
        db,
        addr=_keyed(config, "addr", address),
        email_hash=confirm_key(config, user.email),
        email=user.email,
        device=None,
        now=now,
        own=True,
    )
    stored: str | None = account["password_hash"] if account else None
    try:
        right = stored is not None and await _gate.run(verify_password, password, stored)
    except ApiError:  # busy: the password wasn't looked at, so it doesn't count
        await forget_try(db, try_id)
        raise
    if not right:
        raise wrong
    await forget_try(db, try_id)
    return stored


async def set_features(db: Database, user: User, features: Sequence[str]) -> User:
    """Choose which parts of the app this person uses."""
    async with db.system() as conn:
        cur = await conn.execute(
            f"update users set features = %s where id = %s returning {_USER_COLUMNS}",  # noqa: S608
            (_ordered(features), user.id),
        )
        row = await cur.fetchone()
    session_cache(db).drop_user(user.id)
    if row is None:
        raise ApiError(401, "unauthorized", "Sign in required")
    async with db.connection(user.id) as conn:  # a trace that something was changed: the account was used
        await conn.execute(
            "insert into settings (key, value) values ('features_changed', 'true') "
            "on conflict (user_id, key) do update set updated_at = now()"
        )
    return _user(row)


async def prepare_owner(db: Database, config: Config) -> None:
    """At start-up: give the owner's account the core secret's password and address where the database has none yet.

    Never replaces a password or an address that is there, so a change made in the app stays."""
    email = normalize_email(config.core.owner_email or "")
    async with db.system() as conn:
        await conn.execute(
            "update users set password_hash = coalesce(password_hash, %s) where id = %s",
            (config.core.password_hash, OWNER_ID),
        )
        if email:
            await conn.execute(
                "update users set email = %s where id = %s and email = %s "
                "and not exists (select 1 from users where email = %s)",
                (email, OWNER_ID, PLACEHOLDER_OWNER_EMAIL, email),
            )
