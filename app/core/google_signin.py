"""Sign in with Google: the OpenID Connect part. Off unless the ``winnowbox-google`` secret exists.

What happens (authorisation code flow with PKCE):

1. ``begin`` makes a state, a nonce and a PKCE verifier, keeps them in ``google_sign_in_states`` for ten minutes,
   and gives the browser a random value for a cookie of its own. Google gets the state, the nonce and the
   verifier's S256 challenge, and is asked for ``openid email profile`` only.
2. ``take_state`` removes the row when the browser comes back, so a state works once. The caller compares the
   returned state with Google's in constant time.
3. ``exchange_code`` trades the code for an ID token at Google's token address: a fixed address, a short timeout,
   and no redirects followed.
4. ``verify_id_token`` checks the token: RS256 only, the signature against Google's published keys, then ``iss``,
   ``aud``, ``exp``, ``nonce`` and ``email_verified``.

The signature is checked with ``cryptography`` and not with ``google-auth``'s helper: that one fetches the keys
with a blocking ``requests`` call on every sign-in and reads the system clock. Here the keys come over the same
async ``httpx`` the rest of the app uses (so tests can stand in for Google), are cached for as long as Google's
``Cache-Control`` says, the app's own clock decides what has expired, and the algorithm is pinned.

Who the person is, and whether an account is made, is decided in ``app/core/auth.py`` (``sign_in_with_google``).
Nothing here logs or returns a token, a code or an address: errors carry a short reason for the log only.
"""

from __future__ import annotations

import base64
import hashlib
import hmac
import json
import os
import re
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Any
from urllib.parse import urlencode

import httpx
from cryptography.exceptions import InvalidSignature
from cryptography.hazmat.primitives import hashes
from cryptography.hazmat.primitives.asymmetric import padding, rsa

from app.core.auth import normalize_email
from app.core.config import Config, GoogleSecrets
from app.core.db import Database

__all__ = [
    "AUTH_URL",
    "KEYS_URL",
    "SCOPES",
    "STATE_FOR",
    "TOKEN_URL",
    "GoogleIdentity",
    "GoogleKeys",
    "GoogleSignInError",
    "PendingSignIn",
    "begin",
    "callback_url",
    "exchange_code",
    "take_state",
    "verify_id_token",
]

AUTH_URL = "https://accounts.google.com/o/oauth2/v2/auth"
TOKEN_URL = "https://oauth2.googleapis.com/token"  # noqa: S105 (an address, not a secret)
KEYS_URL = "https://www.googleapis.com/oauth2/v3/certs"
ISSUERS = frozenset({"https://accounts.google.com", "accounts.google.com"})
SCOPES = "openid email profile"
CALLBACK_PATH = "/api/auth/google/callback"

STATE_FOR = timedelta(minutes=10)
#: Sign-ins one address may have on their way to Google at the same time.
STATES_PER_ADDRESS = 10
HTTP_TIMEOUT_SECONDS = 5.0
MAX_TOKEN_CHARS = 8192
#: How far ahead of this server's clock Google's may be.
CLOCK_SKEW = timedelta(minutes=2)
KEYS_KEPT_MIN = timedelta(minutes=5)
KEYS_KEPT_MAX = timedelta(days=1)
KEYS_KEPT_DEFAULT = timedelta(hours=1)
#: An unknown key id makes the keys be read again, but not more often than this.
KEYS_REFETCH_AFTER = timedelta(minutes=1)


class GoogleSignInError(Exception):
    """The sign-in can't go on. ``reason`` is a fixed word for the log, never a value from the request."""

    def __init__(self, reason: str) -> None:
        super().__init__(reason)
        self.reason = reason


@dataclass(frozen=True, repr=False)
class PendingSignIn:
    """What was kept while the browser was at Google."""

    state: str
    nonce: str
    verifier: str

    def __repr__(self) -> str:
        return "PendingSignIn(<redacted>)"


@dataclass(frozen=True, repr=False)
class GoogleIdentity:
    """Who Google says this is. ``sub`` never changes; ``email`` is verified, trimmed and lower case."""

    sub: str
    email: str

    def __repr__(self) -> str:
        return "GoogleIdentity(<redacted>)"


def _enc(raw: bytes) -> str:
    return base64.urlsafe_b64encode(raw).decode().rstrip("=")


def _dec(text: str) -> bytes:
    if not re.fullmatch(r"[A-Za-z0-9_-]*", text):
        raise ValueError("not base64url")
    return base64.urlsafe_b64decode(text + "=" * (-len(text) % 4))


def _hash(value: str) -> str:
    return hashlib.sha256(b"winnowbox-google-state:" + value.encode()).hexdigest()


def callback_url(config: Config) -> str:
    """The redirect address registered with Google: fixed by configuration, never taken from the request."""
    return f"{config.public_base_url}{CALLBACK_PATH}"


# ---------------------------------------------------------------- going to Google and coming back


async def begin(db: Database, config: Config, *, addr_hash: str, now: datetime) -> tuple[str, str]:
    """Start a sign-in. Returns Google's address to send the browser to, and the value for its cookie.

    One address has at most ``STATES_PER_ADDRESS`` unfinished sign-ins: a further one replaces the oldest, so the
    table can't be filled and nobody is kept waiting. Raises ``GoogleSignInError`` when the feature is off."""
    secrets = _secrets(config)
    cookie, state, nonce, verifier = (_enc(os.urandom(32)) for _ in range(4))
    async with db.system() as conn:
        await conn.execute("select pg_advisory_xact_lock(hashtextextended(%s, 0))", (f"google-addr:{addr_hash}",))
        await conn.execute("delete from google_sign_in_states where expires_at <= %s", (now,))
        await conn.execute(
            "delete from google_sign_in_states where addr_hash = %s and id_hash not in (select id_hash "
            "from google_sign_in_states where addr_hash = %s order by expires_at desc, id_hash limit %s)",
            (addr_hash, addr_hash, STATES_PER_ADDRESS - 1),
        )
        await conn.execute(
            "insert into google_sign_in_states (id_hash, addr_hash, state, nonce, verifier, expires_at) "
            "values (%s, %s, %s, %s, %s, %s)",
            (_hash(cookie), addr_hash, state, nonce, verifier, now + STATE_FOR),
        )
    challenge = _enc(hashlib.sha256(verifier.encode()).digest())
    query = urlencode(
        {
            "response_type": "code",
            "client_id": secrets.client_id,
            "redirect_uri": callback_url(config),
            "scope": SCOPES,
            "state": state,
            "nonce": nonce,
            "code_challenge": challenge,
            "code_challenge_method": "S256",
            "prompt": "select_account",
        }
    )
    return f"{AUTH_URL}?{query}", cookie


async def take_state(db: Database, cookie: str | None, *, now: datetime) -> PendingSignIn | None:
    """What ``begin`` kept for this browser, removed so that it can't be used a second time. ``None`` if there is
    nothing, or it is older than ten minutes."""
    if cookie is None or not re.fullmatch(r"[A-Za-z0-9_-]{20,100}", cookie):
        return None
    async with db.system() as conn:
        cur = await conn.execute(
            "delete from google_sign_in_states where id_hash = %s returning state, nonce, verifier, expires_at",
            (_hash(cookie),),
        )
        row = await cur.fetchone()
    if row is None or row["expires_at"] <= now:
        return None
    return PendingSignIn(row["state"], row["nonce"], row["verifier"])


def _secrets(config: Config) -> GoogleSecrets:
    if config.google_secrets is None:
        raise GoogleSignInError("off")
    return config.google_secrets


async def exchange_code(config: Config, *, code: str, verifier: str) -> str:
    """Trade Google's one-time code for an ID token. Returns the token as Google sent it, not yet checked."""
    secrets = _secrets(config)
    form = {
        "grant_type": "authorization_code",
        "code": code,
        "client_id": secrets.client_id,
        "client_secret": secrets.client_secret,
        "redirect_uri": callback_url(config),
        "code_verifier": verifier,
    }
    try:
        async with httpx.AsyncClient(timeout=HTTP_TIMEOUT_SECONDS, follow_redirects=False) as client:
            response = await client.post(TOKEN_URL, data=form, headers={"Accept": "application/json"})
        data = response.json() if response.status_code == 200 else None
    except (httpx.HTTPError, ValueError):
        raise GoogleSignInError("exchange_failed") from None
    token = data.get("id_token") if isinstance(data, dict) else None
    if not isinstance(token, str) or not token:
        raise GoogleSignInError("exchange_refused")
    return token


# ---------------------------------------------------------------- Google's keys


class GoogleKeys:
    """Google's published signing keys, kept for as long as its ``Cache-Control`` allows. One per app."""

    def __init__(self) -> None:
        self._keys: dict[str, rsa.RSAPublicKey] = {}
        self._read_at: datetime | None = None
        self._good_until: datetime | None = None

    async def get(self, kid: str, now: datetime) -> rsa.RSAPublicKey | None:
        fresh = self._good_until is not None and now < self._good_until
        just_read = self._read_at is not None and timedelta(0) <= now - self._read_at < KEYS_REFETCH_AFTER
        if not fresh or (kid not in self._keys and not just_read):
            await self._read(now)
        return self._keys.get(kid)

    async def _read(self, now: datetime) -> None:
        try:
            async with httpx.AsyncClient(timeout=HTTP_TIMEOUT_SECONDS, follow_redirects=False) as client:
                response = await client.get(KEYS_URL, headers={"Accept": "application/json"})
            data = response.json() if response.status_code == 200 else None
        except (httpx.HTTPError, ValueError):
            raise GoogleSignInError("keys_unavailable") from None
        items = data.get("keys") if isinstance(data, dict) else None
        if not isinstance(items, list):
            raise GoogleSignInError("keys_unavailable")
        keys: dict[str, rsa.RSAPublicKey] = {}
        for item in items:
            try:
                if item["kty"] != "RSA" or item.get("alg", "RS256") != "RS256" or item.get("use", "sig") != "sig":
                    continue
                numbers = rsa.RSAPublicNumbers(
                    int.from_bytes(_dec(item["e"]), "big"), int.from_bytes(_dec(item["n"]), "big")
                )
                key = numbers.public_key()
                if key.key_size >= 2048 and isinstance(item["kid"], str):
                    keys[item["kid"]] = key
            except (KeyError, TypeError, ValueError):
                continue
        if not keys:
            raise GoogleSignInError("keys_unavailable")
        found = re.search(r"max-age=(\d{1,9})", response.headers.get("cache-control", ""))
        kept = timedelta(seconds=int(found.group(1))) if found else KEYS_KEPT_DEFAULT
        self._keys = keys
        self._read_at = now
        self._good_until = now + min(max(kept, KEYS_KEPT_MIN), KEYS_KEPT_MAX)


# ---------------------------------------------------------------- the ID token


def _json_part(text: str) -> dict[str, Any]:
    data = json.loads(_dec(text))
    if not isinstance(data, dict):
        raise ValueError("not an object")
    return data


def _number(value: Any) -> float:
    if isinstance(value, bool) or not isinstance(value, int | float):
        raise GoogleSignInError("token_claims")
    return float(value)


async def verify_id_token(token: str, keys: GoogleKeys, *, client_id: str, nonce: str, now: datetime) -> GoogleIdentity:
    """Check Google's ID token and return who it names. Raises ``GoogleSignInError`` for anything that is off."""
    parts = token.split(".")
    if len(token) > MAX_TOKEN_CHARS or len(parts) != 3:
        raise GoogleSignInError("token_shape")
    try:
        header = _json_part(parts[0])
        claims = _json_part(parts[1])
        signature = _dec(parts[2])
    except ValueError:
        raise GoogleSignInError("token_shape") from None
    kid = header.get("kid")
    if header.get("alg") != "RS256" or not isinstance(kid, str):  # never "none", never a shared-key algorithm
        raise GoogleSignInError("token_algorithm")
    key = await keys.get(kid, now)
    if key is None:
        raise GoogleSignInError("token_key")
    try:
        key.verify(signature, f"{parts[0]}.{parts[1]}".encode(), padding.PKCS1v15(), hashes.SHA256())
    except InvalidSignature:
        raise GoogleSignInError("token_signature") from None

    if claims.get("iss") not in ISSUERS:
        raise GoogleSignInError("token_issuer")
    if claims.get("aud") != client_id or claims.get("azp", client_id) != client_id:
        raise GoogleSignInError("token_audience")
    if _number(claims.get("exp")) <= now.timestamp():
        raise GoogleSignInError("token_expired")
    if "iat" in claims and _number(claims["iat"]) > (now + CLOCK_SKEW).timestamp():
        raise GoogleSignInError("token_from_the_future")
    got = claims.get("nonce")
    if not isinstance(got, str) or not hmac.compare_digest(got.encode(), nonce.encode()):
        raise GoogleSignInError("token_nonce")
    if claims.get("email_verified") is not True:
        raise GoogleSignInError("email_unverified")
    sub = claims.get("sub")
    email = normalize_email(claims["email"]) if isinstance(claims.get("email"), str) else None
    if not isinstance(sub, str) or not 1 <= len(sub) <= 255 or email is None:
        raise GoogleSignInError("token_claims")
    return GoogleIdentity(sub=sub, email=email)
