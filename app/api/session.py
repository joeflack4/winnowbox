"""Routes: sign-in, sign-out, session and status. Owner: WP5. ``GET /api/health`` lives in ``app/main.py``."""

from __future__ import annotations

from fastapi import Depends, Request, Response

from app import __version__
from app.api import schemas as s
from app.api.classify_ai import classify_status
from app.api.common import Cfg, Conn, answer, gmail_state, mailbox_of, runner_of, session_router
from app.core import clock
from app.core.auth import (
    SessionData,
    User,
    clear_session_cookie,
    client_address,
    device_cookie_name,
    end_session,
    make_sign_in_cookies,
    require_session,
    session_cookie_name,
    sign_in,
)
from app.core.config import Config
from app.core.csrf import require_origin
from app.gmail.headerstore import store_for

router = session_router()


def account_view(request: Request, config: Config, user: User) -> s.AccountUser:
    """What the app shows a person about their own account. ``config`` is theirs (``get_config``)."""
    state = gmail_state(request, config)
    mailbox: s.Mailbox = "sample" if state == "demo" else "gmail" if state == "connected" else "not_connected"
    return s.AccountUser(
        email=user.email,
        is_owner=user.is_owner,
        features=[f for f in s.FEATURES if f in user.features],
        must_change_password=user.must_change_password,
        mailbox=mailbox,
        has_password=user.has_password,
    )


def _mailbox_id(request: Request, user: User) -> str | None:
    """Changes when the person's mailbox does, so that a browser drops what it saved of the one before."""
    if user.is_owner:
        owner = getattr(request.app.state, "owner_mailbox", None)
        if owner is not None and owner.different:  # hidden until the owner answers, saved copies too
            return f"owner-{owner.changes}-asked"
        return f"owner-{owner.changes}" if owner is not None and owner.changes else None
    mailbox = mailbox_of(request)
    return None if mailbox is None else str(mailbox.id)


@router.post("/login", operation_id="login", tags=["session"], status_code=204, response_class=Response,
             dependencies=[Depends(require_origin)])  # fmt: skip
async def login(request: Request, body: s.LoginRequest) -> Response:
    """Sign in with email and password. Origin check only; failed tries are counted in the database."""
    config: Config = request.app.state.config
    value = await sign_in(
        request.app.state.pool,
        config,
        address=client_address(request),
        email=body.email,
        password=body.password,
        now=clock.now(),
        device=request.cookies.get(device_cookie_name(config)),
    )
    response = Response(status_code=204)
    make_sign_in_cookies(response, value, config)
    return response


@router.post("/logout", operation_id="logout", tags=["session"], status_code=204, response_class=Response)
async def logout(request: Request, config: Cfg, session: SessionData = Depends(require_session)) -> Response:  # noqa: B008
    """End the session and clear the cookie. CSRF token and Origin, no idempotency key."""
    await end_session(request.app.state.pool, request.cookies.get(session_cookie_name(config)), session.user.id)
    response = Response(status_code=204)
    clear_session_cookie(response, config)
    return response


@router.get("/session", operation_id="getSession", tags=["session"], response_model=s.SessionInfo)
async def get_session(request: Request, config: Cfg, session: SessionData = Depends(require_session)) -> Response:  # noqa: B008
    info = s.SessionInfo(
        csrf_token=session.csrf_token,
        mode=s.SessionMode(gmail=config.gmail_mode, runner=config.runner_mode),
        app_version=__version__,
        mailbox_id=_mailbox_id(request, session.user),
        user=account_view(request, config, session.user),
    )
    return answer(info)


@router.get("/status", operation_id="getStatus", tags=["session"], response_model=s.Status)
async def get_status(request: Request, conn: Conn, config: Cfg) -> Response:
    """Connection status for Gmail, the runner and sync."""
    state = gmail_state(request, config)
    runner = await runner_of(request).status()
    synced_at = None
    complete = False
    if state == "demo":
        synced_at, complete = clock.now(), True
    elif state in ("connected", "disconnected"):
        saved = await (await store_for(conn)).state()
        synced_at, complete = saved["synced_at"], bool(saved["complete"])
    status = s.Status(
        classify=await classify_status(request, conn),
        gmail=s.GmailStatus(state=state),
        runner=s.RunnerStatusBody(state=runner.state, delivery=runner.delivery),
        sync=s.SyncStatus(synced_at=synced_at, complete=complete),
    )
    return answer(status)
