"""The bot check on sign-up: Cloudflare Turnstile. Off unless the ``winnowbox-turnstile`` secret exists.

The sign-up page shows Cloudflare's widget, which gives it a one-time token. The server asks Cloudflare whether the
token is good before it makes the account:
https://developers.cloudflare.com/turnstile/get-started/server-side-validation/

It fails closed: no token, a bad or used one, one made for something else than signing up, or no answer from
Cloudflare all mean no account.
"""

from __future__ import annotations

import logging

import httpx

from app.core.alerts import owner_alert
from app.core.config import TurnstileSecrets

__all__ = ["ACTION", "MAX_TOKEN_CHARS", "VERIFY_URL", "passed"]

logger = logging.getLogger("winnowbox.turnstile")

VERIFY_URL = "https://challenges.cloudflare.com/turnstile/v0/siteverify"
MAX_TOKEN_CHARS = 2048
HTTP_TIMEOUT_SECONDS = 5.0
#: What the widget on the sign-up page is named (web/src/features/account/Turnstile.tsx).
ACTION = "signup"


async def passed(secrets: TurnstileSecrets, token: str | None) -> bool:
    """True only when Cloudflare says the token is good and was made for signing up. Nothing from the request or the answer is logged."""
    if not token or len(token) > MAX_TOKEN_CHARS:
        return False
    try:
        async with httpx.AsyncClient(timeout=HTTP_TIMEOUT_SECONDS, follow_redirects=False) as client:
            response = await client.post(VERIFY_URL, data={"secret": secrets.secret_key, "response": token})
        data = response.json()  # whatever the status: a refused secret key comes with 400 and says so
    except (httpx.HTTPError, ValueError):
        data = None
    if not isinstance(data, dict):
        logger.warning("bot check not answered")
        return False
    if response.status_code == 200 and data.get("success") is True:
        return data.get("action") == ACTION
    codes = data.get("error-codes")
    if isinstance(codes, list) and "invalid-input-secret" in codes:
        owner_alert(
            "the bot check refused our secret key: nobody can sign up until it is fixed.",
            path="app/core/turnstile.py",
            function="passed",
        )
    return False
