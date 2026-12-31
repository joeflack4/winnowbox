"""Routes: connecting one's own Gmail (``app/gmail/connections.py``), seeing the connection, and ending it.

All need a session, and the changing ones the CSRF token and Origin. Without the secret ``winnowbox-gmail-connect``
nothing can be connected. The owner's mailbox comes from the deployment: they can see it and disconnect it here
(``app/gmail/owner_mailbox.py``). With the secret but ``GMAIL_CONNECT`` off, no mailbox can be connected or used, but a
stored one can still be disconnected. Failures are logged as a fixed word, never with a value or whose it was.
"""

from __future__ import annotations

import logging

from fastapi import Request, Response

from app.api import schemas as s
from app.api.common import answer, session_router
from app.core import clock
from app.core.auth import User
from app.core.errors import ApiError
from app.core.gmail_oauth import GmailConnectError
from app.gmail import sync
from app.gmail.connections import ConnectedMailbox, GmailConnections
from app.gmail.owner_mailbox import OwnerMailbox

logger = logging.getLogger("winnowbox.gmail_connect")
router = session_router()

_ERRORS: dict[str, tuple[int, s.ErrorCode, str]] = {
    "refused": (400, "gmail_connect_refused", "Google wasn't given permission, so nothing was connected."),
    "expired": (400, "gmail_connect_expired", "That took too long or was used already. Start again."),
    "permission_missing": (400, "gmail_permission_missing", "The Gmail permission wasn't ticked at Google."),
    "in_use": (409, "gmail_in_use", "That Gmail is connected to another Winnowbox account."),
    "unavailable": (502, "gmail_unavailable", "Google could not be reached. Try again."),
}


def _error(exc: GmailConnectError) -> ApiError:
    logger.warning("connecting gmail failed: %s", exc.reason)
    status, code, message = _ERRORS[exc.reason]
    return ApiError(status, code, message)


def _connections(request: Request) -> GmailConnections | None:
    found: GmailConnections | None = getattr(request.app.state, "gmail_connections", None)
    return found


def _open_to(request: Request) -> bool:
    user: User = request.state.user
    return bool(request.app.state.config.gmail_connect) and not user.is_owner


def _required(request: Request) -> GmailConnections:
    connections = _connections(request)
    if connections is None or not _open_to(request):
        raise ApiError(404, "not_found", "No such route")
    return connections


def _owner(request: Request) -> OwnerMailbox | None:
    """The deployment's own mailbox, for its owner only, when there is a real one."""
    user: User = request.state.user
    found: OwnerMailbox | None = getattr(request.app.state, "owner_mailbox", None)
    return found if user.is_owner and found is not None and found.secrets is not None else None


def _owner_view(request: Request, owner: OwnerMailbox) -> s.GmailConnection:
    assert owner.secrets is not None
    refused = getattr(request.app.state, "gmail_disconnected", False)
    return s.GmailConnection(
        available=False,
        state="not_connected" if not owner.usable else "needs_reconnect" if refused else "connected",
        different_mailbox=owner.different,
        address=None if owner.disconnected else owner.secrets.address,  # also while asking: it is what they judge by
        connected_at=None,
        owner=True,
    )


def _view(request: Request, mailbox: ConnectedMailbox | None) -> s.GmailConnection:
    return s.GmailConnection(
        available=_open_to(request) and _connections(request) is not None,
        state="not_connected" if mailbox is None else "needs_reconnect" if mailbox.refused else "connected",
        address=mailbox.address if mailbox else None,
        connected_at=mailbox.connected_at if mailbox else None,
    )


@router.get("/gmail/connection", operation_id="getGmailConnection", tags=["session"],
            response_model=s.GmailConnection)  # fmt: skip
async def get_connection(request: Request) -> Response:
    user: User = request.state.user
    if (owner := _owner(request)) is not None:
        return answer(_owner_view(request, owner), headers={"Cache-Control": "no-store"})
    connections = _connections(request)
    mailbox = None if connections is None or user.is_owner else await connections.current(user.id)
    return answer(_view(request, mailbox), headers={"Cache-Control": "no-store"})


@router.post("/gmail/connection/start", operation_id="startGmailConnection", tags=["session"],
             response_model=s.GmailConnectionStart)  # fmt: skip
async def start_connection(request: Request) -> Response:
    """Where to send the browser. No idempotency key: every start is its own."""
    connections = _required(request)
    try:
        url = await connections.start(request.state.user.id, now=clock.now())
    except GmailConnectError as exc:
        raise _error(exc) from None
    return answer(s.GmailConnectionStart(url=url), headers={"Cache-Control": "no-store"})


@router.post("/gmail/connection/finish", operation_id="finishGmailConnection", tags=["session"],
             response_model=s.GmailConnection)  # fmt: skip
async def finish_connection(request: Request, body: s.GmailConnectionFinish) -> Response:
    """What Google sent the browser back with. The state works once, and only for the person who started. No
    idempotency key: a repeat fails because the state is used up."""
    connections = _required(request)
    try:
        mailbox = await connections.finish(
            request.state.user.id, state=body.state, code=body.code, error=body.error, now=clock.now()
        )
    except GmailConnectError as exc:
        raise _error(exc) from None
    logger.info("a gmail mailbox was connected")
    return answer(_view(request, mailbox), headers={"Cache-Control": "no-store"})


@router.post("/gmail/connection/different-mailbox", operation_id="answerDifferentGmailMailbox", tags=["session"],
             response_model=s.GmailConnection)  # fmt: skip
async def answer_different_mailbox(request: Request, body: s.GmailDifferentMailbox) -> Response:
    """The owner's answer when the deployment's key is for another address than before. No idempotency key: once
    answered, a repeat changes nothing and gets 409 ``already_answered``, so that nobody thinks their answer counted."""
    owner = _owner(request)
    if owner is None:
        raise ApiError(404, "not_found", "No such route")
    answered = await owner.answer(delete=body.delete_saved)
    if owner.usable and request.app.state.gmail is None:
        config = request.app.state.config
        request.app.state.gmail = sync.make_gmail_client(config, config.gmail_secrets)
        request.app.state.gmail_disconnected = False
    if not answered:
        raise ApiError(
            409, "already_answered", "This was already answered, perhaps in another tab. Nothing was changed."
        )
    return answer(_owner_view(request, owner), headers={"Cache-Control": "no-store"})


@router.delete("/gmail/connection", operation_id="deleteGmailConnection", tags=["session"],
               response_model=s.GmailDisconnected)  # fmt: skip
async def delete_connection(request: Request) -> Response:
    """Revoke at Google and delete here. Doing it twice is harmless, so there is no idempotency key."""
    if (owner := _owner(request)) is not None:
        revoked = await owner.disconnect()
        client, request.app.state.gmail = request.app.state.gmail, None
        if (aclose := getattr(client, "aclose", None)) is not None:
            await aclose()
        logger.info("the owner's gmail was disconnected (revoked at google: %s)", revoked)
        return answer(s.GmailDisconnected(revoked=revoked))
    connections = _connections(request)
    if connections is None or request.state.user.is_owner:
        raise ApiError(404, "not_found", "No such route")
    revoked = await connections.disconnect(request.state.user.id)
    logger.info("a gmail mailbox was disconnected (revoked at google: %s)", revoked)
    return answer(s.GmailDisconnected(revoked=revoked))
