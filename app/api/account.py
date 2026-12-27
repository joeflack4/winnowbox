"""Routes: sign-up, the public settings, and one's own account (changing, exporting and deleting it)."""

from __future__ import annotations

import logging
from contextlib import nullcontext

from fastapi import Depends, Request, Response
from fastapi.responses import JSONResponse

from app.api import schemas as s
from app.api.common import Cfg, Conn, IdemKey, answer, idempotent, session_router, stored
from app.billing.service import Billing
from app.core import clock
from app.core.account_data import delete_account, export_account
from app.core.auth import (
    SessionData,
    change_password,
    clear_session_cookie,
    client_address,
    confirm_identity,
    device_cookie_name,
    make_session_cookie,
    make_sign_in_cookies,
    require_session,
    set_features,
    sign_up,
)
from app.core.config import Config
from app.core.csrf import require_origin
from app.core.errors import ApiError
from app.core.idempotency import StoredResponse
from app.gmail.connections import GmailConnections

logger = logging.getLogger("winnowbox.account")
router = session_router()


@router.get("/public-config", operation_id="getPublicConfig", tags=["session"], response_model=s.PublicConfig,
            dependencies=[Depends(require_origin)])  # fmt: skip
async def get_public_config(request: Request) -> Response:
    """What the sign-in page needs to know. No session."""
    config: Config = request.app.state.config
    bot_check = config.turnstile_secrets
    return answer(
        s.PublicConfig(
            signups_open=config.signups_open,
            google_sign_in=config.google_sign_in,
            turnstile_site_key=bot_check.site_key if bot_check else None,
        )
    )


@router.post("/signup", operation_id="signup", tags=["session"], status_code=204, response_class=Response,
             dependencies=[Depends(require_origin)])  # fmt: skip
async def signup(request: Request, body: s.SignupRequest) -> Response:
    """Make an account and sign in. Origin check only; tries are counted in the database."""
    config: Config = request.app.state.config
    value = await sign_up(
        request.app.state.pool,
        config,
        address=client_address(request),
        email=body.email,
        password=body.password,
        features=body.features,
        now=clock.now(),
        bot_token=body.turnstile_token,
    )
    response = Response(status_code=204)
    make_sign_in_cookies(response, value, config)
    return response


@router.post("/account/password", operation_id="changePassword", tags=["session"], status_code=204,
             response_class=Response)  # fmt: skip
async def post_password(
    request: Request,
    body: s.PasswordChange,
    session: SessionData = Depends(require_session),  # noqa: B008
) -> Response:
    """Change the password, sign out everywhere else, and give this browser a new session. No idempotency key: a
    repeat fails because the current password has changed."""
    config: Config = request.app.state.config
    value = await change_password(
        request.app.state.pool,
        config,
        session.user,
        address=client_address(request),
        current=body.current_password,
        new=body.new_password,
        now=clock.now(),
    )
    response = Response(status_code=204)
    make_session_cookie(response, value, config)
    return response


@router.patch("/account", operation_id="updateAccount", tags=["session"], response_model=s.AccountUser)
async def patch_account(
    request: Request,
    body: s.AccountPatch,
    conn: Conn,
    config: Cfg,
    session: SessionData = Depends(require_session),  # noqa: B008
    key: IdemKey = None,
) -> Response:
    """Choose which parts of the app to use."""
    from app.api.session import account_view

    async def handler() -> StoredResponse:
        user = await set_features(request.app.state.pool, session.user, body.features)
        return stored(account_view(request, config, user))

    return await idempotent(request, conn, key, handler)


@router.get("/account/export", operation_id="exportAccount", tags=["session"], response_model=s.AccountExport)
async def get_export(request: Request, session: SessionData = Depends(require_session)) -> Response:  # noqa: B008
    """A copy of everything stored for this account, as a file. No secrets, and nothing read from Gmail."""
    tables = await export_account(request.app.state.pool, session.user.id)
    body = s.AccountExport(exported_at=clock.now(), has_password=session.user.has_password, tables=tables)
    headers = {"Content-Disposition": 'attachment; filename="winnowbox-data.json"', "Cache-Control": "no-store"}
    return JSONResponse(body.model_dump(mode="json"), headers=headers)


@router.post("/account/delete", operation_id="deleteAccount", tags=["session"], status_code=204,
             response_class=Response)  # fmt: skip
async def post_delete(
    request: Request,
    body: s.AccountDelete,
    session: SessionData = Depends(require_session),  # noqa: B008
) -> Response:
    """Delete this account and everything of it, for good, after asking again who this is. Never the owner's. No
    idempotency key: after it there is no session to repeat it with."""
    config: Config = request.app.state.config
    db = request.app.state.pool
    user = session.user
    if user.is_owner:
        raise ApiError(403, "account_protected", "The owner's account can't be deleted")
    checked = await confirm_identity(
        db,
        config,
        user,
        address=client_address(request),
        password=body.password,
        email=body.confirm_email,
        now=clock.now(),
    )
    connections: GmailConnections | None = request.app.state.gmail_connections
    billing: Billing = request.app.state.billing
    # The lock: a mailbox that is just being connected is either connected before this, and ended here, or not at all.
    async with connections.lock(user.id) if connections is not None else nullcontext():
        gmail = await connections.key_of(user.id) if connections is not None else None
        async with billing.closing(user):
            await delete_account(db, config, user.id, checked_hash=checked, now=clock.now())
        request.app.state.samples.drop(user.id)
        if connections is not None:
            connections.drop(user.id)
            if gmail is not None and not await connections.revoke(gmail[1]):  # the row is gone with the account
                logger.warning("the gmail permission of a deleted account was not revoked at google")
    logger.info("an account was deleted")  # never whose
    response = Response(status_code=204)
    clear_session_cookie(response, config)
    response.delete_cookie(
        device_cookie_name(config), path="/", secure=config.secure_cookies, httponly=True, samesite="strict"
    )
    return response
