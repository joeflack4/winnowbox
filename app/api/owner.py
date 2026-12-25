"""Routes for the owner alone: the accounts, and switching one off or on.

Everyone else, signed in or not, gets 404, as for a route that doesn't exist.
"""

from __future__ import annotations

from uuid import UUID

from fastapi import Depends, Request, Response

from app.api import schemas as s
from app.api.common import OWN_AUTH, Conn, IdemKey, answer, idempotent, session_router, stored
from app.core import clock, owner
from app.core.auth import SessionData, require_session
from app.core.config import Config
from app.core.csrf import require_csrf
from app.core.errors import ApiError
from app.core.idempotency import StoredResponse


async def require_owner(request: Request) -> SessionData:
    """The owner's session, or 404. A change also needs the CSRF token and Origin, as everywhere."""
    try:
        session = await require_session(request)
    except ApiError:
        raise ApiError(404, "not_found", "No such route") from None
    if not session.user.is_owner:
        raise ApiError(404, "not_found", "No such route")
    await require_csrf(request, session)
    return session


OWN_AUTH.add(require_owner)
router = session_router()


def _view(row: dict[str, object], limit: int) -> s.OwnerAccount:
    return s.OwnerAccount.model_validate(row | {"fresh_start_limit": limit})


@router.get("/owner/accounts", operation_id="listAccounts", tags=["owner"], response_model=s.OwnerAccounts,
            dependencies=[Depends(require_owner)])  # fmt: skip
async def get_accounts(request: Request) -> Response:
    config: Config = request.app.state.config
    rows, total = await owner.list_accounts(request.app.state.pool)
    return answer(
        s.OwnerAccounts(items=[_view(r, config.fresh_start_demo_limit) for r in rows], total=total),
        headers={"Cache-Control": "no-store"},
    )


@router.patch("/owner/accounts/{id}", operation_id="switchAccount", tags=["owner"], response_model=s.OwnerAccountState,
              dependencies=[Depends(require_owner)])  # fmt: skip
async def patch_account_switch(
    id: UUID,
    request: Request,
    body: s.OwnerAccountPatch,
    conn: Conn,
    session: SessionData = Depends(require_owner),  # noqa: B008
    key: IdemKey = None,
) -> Response:
    """Switch an account off or on. The answer has no address: it is kept with the idempotency key."""

    async def handler() -> StoredResponse:
        await owner.set_enabled(
            request.app.state.pool, account_id=id, enabled=body.enabled, by=session.user.id, now=clock.now()
        )
        return stored(s.OwnerAccountState(id=id, enabled=body.enabled))

    return await idempotent(request, conn, key, handler)
