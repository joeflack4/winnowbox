"""Routes: login, logout, session and status. Owner: WP5. ``GET /api/health`` lives in ``app/main.py``."""

from __future__ import annotations

from fastapi import Depends, Request, Response

from app import __version__
from app.api import schemas as s
from app.api.common import Cfg, Conn, answer, gmail_state, runner_of, session_router
from app.core import clock
from app.core.auth import (
    SessionData,
    check_login,
    clear_session_cookie,
    client_address,
    make_session_cookie,
    require_session,
)
from app.core.csrf import require_origin

router = session_router()


@router.post("/login", operation_id="login", tags=["session"], status_code=204, response_class=Response,
             dependencies=[Depends(require_origin)])  # fmt: skip
async def login(request: Request, body: s.LoginRequest, conn: Conn, config: Cfg) -> Response:
    """Sign in with the one password. Origin check only; failed tries are counted in the database."""
    value = await check_login(conn, address=client_address(request), password=body.password, now=clock.now())
    response = Response(status_code=204)
    make_session_cookie(response, value, config)
    return response


@router.post("/logout", operation_id="logout", tags=["session"], status_code=204, response_class=Response)
async def logout(config: Cfg) -> Response:
    """Sign out and clear the cookie. CSRF token and Origin, no idempotency key."""
    response = Response(status_code=204)
    clear_session_cookie(response, config)
    return response


@router.get("/session", operation_id="getSession", tags=["session"], response_model=s.SessionInfo)
async def get_session(config: Cfg, session: SessionData = Depends(require_session)) -> Response:  # noqa: B008
    info = s.SessionInfo(
        csrf_token=session.csrf_token,
        mode=s.SessionMode(gmail=config.gmail_mode, runner=config.runner_mode),
        app_version=__version__,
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
        cur = await conn.execute("select synced_at, complete from sync_state where id")
        row = await cur.fetchone()
        if row is not None:
            synced_at, complete = row["synced_at"], bool(row["complete"])
    status = s.Status(
        gmail=s.GmailStatus(state=state),
        runner=s.RunnerStatusBody(state=runner.state, delivery=runner.delivery),
        sync=s.SyncStatus(synced_at=synced_at, complete=complete),
    )
    return answer(status)
