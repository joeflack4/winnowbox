"""Google's side of connecting one's own Gmail: OAuth 2.0, authorization code flow with PKCE.

1. ``consent_url``: where the browser goes. It carries a random state, the S256 challenge of a random verifier, and
   asks for ONE permission, ``gmail.modify``: read, label, archive, trash and send, but never delete for good.
   ``access_type=offline`` asks for a refresh token, and ``prompt=consent`` makes Google give one every time.
2. ``exchange_code``: the server trades the one-time code, the verifier and the client's secret for tokens, and
   checks that the permission was really given (people can untick it).
3. ``read_address``: which mailbox it is, asked from Gmail itself, so no permission to see a profile is needed.
4. ``revoke``: ends the permission at Google.

This is another client than "Sign in with Google" (``app/core/google_signin.py``), which only learns who somebody is.
Fixed addresses, short timeouts, no redirects followed. Nothing here logs or puts a token, code or address in an
error: ``GmailConnectError`` carries a fixed word.
"""

from __future__ import annotations

import asyncio
import base64
import hashlib
import os
import time
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any
from urllib.parse import urlencode

import httpx

from app.core.auth import normalize_email
from app.core.config import Config, GmailConnectSecrets
from app.gmail.base import GmailAuthError, GmailUnavailable

__all__ = [
    "SCOPE",
    "GmailConnectError",
    "GoogleEndpoints",
    "NewTokens",
    "callback_url",
    "challenge_of",
    "consent_url",
    "endpoints",
    "exchange_code",
    "random_value",
    "read_address",
    "refresher",
    "revoke",
]

SCOPE = "https://www.googleapis.com/auth/gmail.modify"
#: A page of the web app, not an API route: the session cookie is SameSite=Strict and so doesn't come along on
#: Google's redirect. The page sends the code on with the session and the CSRF token.
CALLBACK_PATH = "/gmail/callback"
HTTP_TIMEOUT_SECONDS = 10.0
TRIES = 3
MAX_VALUE = 4096


class GmailConnectError(Exception):
    """``reason`` is a fixed word: ``refused``, ``expired``, ``permission_missing``, ``in_use`` or ``unavailable``."""

    def __init__(self, reason: str) -> None:
        super().__init__(reason)
        self.reason = reason


@dataclass(frozen=True)
class GoogleEndpoints:
    auth: str
    token: str
    revoke: str
    gmail: str


GOOGLE = GoogleEndpoints(
    auth="https://accounts.google.com/o/oauth2/v2/auth",
    token="https://oauth2.googleapis.com/token",  # noqa: S106 (an address, not a secret)
    revoke="https://oauth2.googleapis.com/revoke",
    gmail="https://gmail.googleapis.com/gmail/v1/users/me/",
)


def endpoints(config: Config) -> GoogleEndpoints:
    """Google's addresses, or those of the stand-in for local tests (never on Cloud Run: ``load_config``)."""
    base = config.google_standin_url
    if base is None:
        return GOOGLE
    return GoogleEndpoints(
        auth=f"{base}/o/oauth2/v2/auth",
        token=f"{base}/token",
        revoke=f"{base}/revoke",
        gmail=f"{base}/gmail/v1/users/me/",
    )


@dataclass(frozen=True, repr=False)
class NewTokens:
    access_token: str
    refresh_token: str

    def __repr__(self) -> str:
        return "NewTokens(<redacted>)"


def _enc(raw: bytes) -> str:
    return base64.urlsafe_b64encode(raw).decode().rstrip("=")


def random_value() -> str:
    """256 random bits, for a state or a verifier."""
    return _enc(os.urandom(32))


def challenge_of(verifier: str) -> str:
    return _enc(hashlib.sha256(verifier.encode()).digest())


def callback_url(config: Config) -> str:
    """The redirect address registered with Google: fixed by configuration, never taken from the request."""
    return f"{config.public_base_url}{CALLBACK_PATH}"


def _secrets(config: Config) -> GmailConnectSecrets:
    if config.gmail_connect_secrets is None:
        raise GmailConnectError("unavailable")
    return config.gmail_connect_secrets


def consent_url(config: Config, *, state: str, verifier: str) -> str:
    query = urlencode(
        {
            "response_type": "code",
            "client_id": _secrets(config).client_id,
            "redirect_uri": callback_url(config),
            "scope": SCOPE,
            "state": state,
            "code_challenge": challenge_of(verifier),
            "code_challenge_method": "S256",
            "access_type": "offline",
            "prompt": "consent select_account",
        }
    )
    return f"{endpoints(config).auth}?{query}"


def _client() -> httpx.AsyncClient:
    return httpx.AsyncClient(timeout=HTTP_TIMEOUT_SECONDS, follow_redirects=False)


def _token(data: dict[str, Any], name: str) -> str | None:
    value = data.get(name)
    return value if isinstance(value, str) and 0 < len(value) <= MAX_VALUE else None


async def exchange_code(config: Config, *, code: str, verifier: str) -> NewTokens:
    """Trade Google's one-time code for tokens. A code that Google refuses is ``expired``."""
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
        async with _client() as client:
            response = await client.post(endpoints(config).token, data=form, headers={"Accept": "application/json"})
        data = response.json()
    except (httpx.HTTPError, ValueError):
        raise GmailConnectError("unavailable") from None
    if response.status_code == 400 and isinstance(data, dict) and data.get("error") == "invalid_grant":
        raise GmailConnectError("expired")
    if response.status_code != 200 or not isinstance(data, dict):
        raise GmailConnectError("unavailable")
    if SCOPE not in str(data.get("scope", "")).split():
        raise GmailConnectError("permission_missing")
    access, refresh = _token(data, "access_token"), _token(data, "refresh_token")
    if access is None or refresh is None:
        raise GmailConnectError("unavailable")
    return NewTokens(access_token=access, refresh_token=refresh)


def refresher(config: Config, refresh_token: str) -> Callable[[], tuple[str, float]]:
    """A blocking call for ``RealGmail``, which runs it in a thread: a new access token and when it ends (epoch
    seconds). Only Google's ``invalid_grant`` (expired, or removed by the person) means that they must reconnect. A
    fault of ours, such as a wrong client secret, doesn't tell everybody to do that."""
    secrets, google = _secrets(config), endpoints(config)

    def refresh() -> tuple[str, float]:
        form = {
            "grant_type": "refresh_token",
            "refresh_token": refresh_token,
            "client_id": secrets.client_id,
            "client_secret": secrets.client_secret,
        }
        try:
            with httpx.Client(timeout=HTTP_TIMEOUT_SECONDS, follow_redirects=False) as client:
                response = client.post(google.token, data=form, headers={"Accept": "application/json"})
            data = response.json()
        except (httpx.HTTPError, ValueError):
            raise GmailUnavailable("token endpoint unreachable") from None
        if not isinstance(data, dict):
            raise GmailUnavailable("token refresh failed")
        if response.status_code == 400 and data.get("error") == "invalid_grant":
            raise GmailAuthError("Google refused the refresh token")
        token, seconds = _token(data, "access_token"), data.get("expires_in")
        if response.status_code != 200 or token is None:
            raise GmailUnavailable("token refresh failed")
        return token, time.time() + (seconds if isinstance(seconds, int) and 0 < seconds <= 86400 else 1800)

    return refresh


async def read_address(config: Config, access_token: str) -> str:
    """The mailbox's own address, from Gmail's profile."""
    data = None
    for attempt in range(TRIES):
        if attempt:
            await asyncio.sleep(0.5 * attempt)
        try:
            async with _client() as client:
                response = await client.get(
                    endpoints(config).gmail + "profile", headers={"Authorization": f"Bearer {access_token}"}
                )
            if response.status_code == 200:
                data = response.json()
                break
        except (httpx.HTTPError, ValueError):
            continue
    found = data.get("emailAddress") if isinstance(data, dict) else None
    address = normalize_email(found) if isinstance(found, str) else None
    if address is None:
        raise GmailConnectError("unavailable")
    return address


async def revoke(config: Config, refresh_token: str) -> bool:
    """End the permission at Google. It ends for every token of this mailbox and this client. ``True`` also when
    Google says that the token was dead already; ``False`` when Google couldn't be reached."""
    for attempt in range(TRIES):
        if attempt:
            await asyncio.sleep(0.5 * attempt)
        try:
            async with _client() as client:
                # In the body, so that it is in no address and no log of addresses.
                response = await client.post(endpoints(config).revoke, data={"token": refresh_token})
            if response.status_code == 200:
                return True
            if response.status_code == 400 and response.json().get("error") in ("invalid_token", "invalid_grant"):
                return True
        except (httpx.HTTPError, ValueError, AttributeError):
            continue
    return False
