"""Routes: sign-up, the public settings, and one's own account."""

from __future__ import annotations

from fastapi import Depends, Request, Response

from app.api import schemas as s
from app.api.common import Cfg, Conn, IdemKey, answer, idempotent, session_router, stored
from app.core import clock
from app.core.auth import (
    SessionData,
    change_password,
    client_address,
    make_session_cookie,
    make_sign_in_cookies,
    require_session,
    set_features,
    sign_up,
)
from app.core.config import Config
from app.core.csrf import require_origin
from app.core.idempotency import StoredResponse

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
