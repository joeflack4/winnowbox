"""Routes: "Sign in with Google". Both answer 404 unless the ``winnowbox-google`` secret exists.

``start`` sends the browser to Google, and ``callback`` is where Google sends it back. Neither has a session, and
both are plain page loads, so there is no Origin header or CSRF token to check: the state, kept on the server and
tied to a cookie of this browser, does that job. The cookie is ``SameSite=Lax`` because the session cookie's
``Strict`` would not come back on Google's redirect. Any failure goes to ``/login?error=google``, with the reason
only in the log (a fixed word, never a value).
"""

from __future__ import annotations

import hmac
import logging

from fastapi import Depends, Request, Response
from fastapi.responses import HTMLResponse, RedirectResponse

from app.api.common import session_router
from app.core import clock
from app.core.auth import (
    SignedIn,
    address_key,
    client_address,
    count_address_try,
    device_cookie_name,
    forget_try,
    make_sign_in_cookies,
    sign_in_with_google,
)
from app.core.config import Config
from app.core.csrf import require_origin
from app.core.errors import ApiError
from app.core.google_signin import (
    STATE_FOR,
    GoogleKeys,
    GoogleSignInError,
    begin,
    exchange_code,
    take_state,
    verify_id_token,
)

logger = logging.getLogger("winnowbox.google")
router = session_router()

FAILED = "/login?error=google"
#: Google said who this is, and that account is switched off: the sign-in page says so.
SWITCHED_OFF = "/login?error=switched_off"
NO_STORE = {"Cache-Control": "no-store"}
ACCOUNT_EXISTS_PAGE = """<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<meta name="robots" content="noindex">
<title>Sign in with your password</title>
</head>
<body style="font-family: system-ui, sans-serif; max-width: 32rem; margin: 15vh auto; padding: 0 1rem; line-height: 1.5">
<h1 style="font-size: 1.4rem">Sign in with your password</h1>
<p>There is already a Winnowbox account for this email address, and it isn't linked to Google.
Sign in with your email and password instead.</p>
<p><a href="/login">Back to sign in</a></p>
</body>
</html>
"""


def state_cookie_name(config: Config) -> str:
    """``__Host-winnowbox_google`` over https, ``winnowbox_google`` on plain-http localhost."""
    return "__Host-winnowbox_google" if config.secure_cookies else "winnowbox_google"


def _config(request: Request) -> Config:
    config: Config = request.app.state.config
    if not config.google_sign_in:
        raise ApiError(404, "not_found", "No such route")
    return config


def _keys(request: Request) -> GoogleKeys:
    keys: GoogleKeys | None = getattr(request.app.state, "google_keys", None)
    if keys is None:
        keys = request.app.state.google_keys = GoogleKeys()
    return keys


def _failed(config: Config, reason: str, to: str = FAILED) -> Response:
    logger.warning("google sign-in failed: %s", reason)
    response = RedirectResponse(to, status_code=303, headers=NO_STORE)
    _forget_state_cookie(response, config)
    return response


def _forget_state_cookie(response: Response, config: Config) -> None:
    response.delete_cookie(
        state_cookie_name(config), path="/", secure=config.secure_cookies, httponly=True, samesite="lax"
    )


@router.get("/auth/google/start", operation_id="startGoogleSignIn", tags=["session"], status_code=303,
            response_class=Response, dependencies=[Depends(require_origin)])  # fmt: skip
async def start_google_sign_in(request: Request) -> Response:
    """Send the browser to Google. Sets the short-lived cookie that the callback needs."""
    config = _config(request)
    try:
        url, cookie = await begin(
            request.app.state.pool,
            config,
            addr_hash=address_key(config, client_address(request)),
            now=clock.now(),
        )
    except GoogleSignInError as exc:
        return _failed(config, exc.reason)
    response = RedirectResponse(url, status_code=303, headers=NO_STORE)
    response.set_cookie(
        state_cookie_name(config),
        cookie,
        max_age=int(STATE_FOR.total_seconds()),
        path="/",
        secure=config.secure_cookies,
        httponly=True,
        samesite="lax",
    )
    return response


@router.get("/auth/google/callback", operation_id="finishGoogleSignIn", tags=["session"],
            response_class=HTMLResponse, dependencies=[Depends(require_origin)])  # fmt: skip
async def finish_google_sign_in(request: Request) -> Response:
    """Where Google sends the browser back. Signs in, or makes an account while sign-ups are open."""
    config = _config(request)
    try:
        outcome = await _finish(request, config)
    except GoogleSignInError as exc:
        return _failed(config, exc.reason)
    except ApiError as exc:
        return _failed(config, exc.code, SWITCHED_OFF if exc.code == "account_disabled" else FAILED)
    except Exception as exc:
        return _failed(config, type(exc).__name__)
    if isinstance(outcome, SignedIn):
        response: Response = RedirectResponse("/", status_code=303, headers=NO_STORE)
        make_sign_in_cookies(response, outcome, config)
    else:
        response = HTMLResponse(ACCOUNT_EXISTS_PAGE, headers=NO_STORE)
    _forget_state_cookie(response, config)
    return response


async def _finish(request: Request, config: Config) -> SignedIn | str:
    db = request.app.state.pool
    now = clock.now()
    address = client_address(request)
    assert config.google_secrets is not None
    # Counted before anything is checked, and taken back when the sign-in was good, as a wrong password is.
    try_id = await count_address_try(db, config, address=address, now=now)
    pending = await take_state(db, request.cookies.get(state_cookie_name(config)), now=now)  # used up, whatever follows
    if pending is None:
        raise GoogleSignInError("no_state")
    state = request.query_params.get("state", "")
    if not hmac.compare_digest(state.encode(), pending.state.encode()):
        raise GoogleSignInError("wrong_state")
    code = request.query_params.get("code", "")
    if "error" in request.query_params or not code or len(code) > 2048:
        raise GoogleSignInError("refused_at_google")
    token = await exchange_code(config, code=code, verifier=pending.verifier)
    who = await verify_id_token(
        token, _keys(request), client_id=config.google_secrets.client_id, nonce=pending.nonce, now=now
    )
    outcome = await sign_in_with_google(
        db,
        config,
        address=address,
        sub=who.sub,
        email=who.email,
        now=now,
        device=request.cookies.get(device_cookie_name(config)),
    )
    await forget_try(db, try_id)
    return outcome
