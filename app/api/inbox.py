"""Routes: inbox and sync (``GET /inbox``, ``POST /sync``). Owner: WP5. ``GET /threads/{id}`` is in threads.py."""

from __future__ import annotations

from typing import Any

from fastapi import Request, Response

from app.api import schemas as s
from app.api.common import (
    Cfg,
    Conn,
    Gm,
    IdemKey,
    answer,
    dump,
    gmail_guard,
    idempotent,
    release,
    session_router,
    stored,
)
from app.api.inboxdata import build_inbox
from app.core import clock
from app.core.errors import ApiError
from app.core.idempotency import StoredResponse
from app.gmail.base import GmailClient
from app.gmail.sync import sync_inbox

router = session_router()


@router.get("/inbox", operation_id="getInbox", tags=["inbox"], response_model=s.Inbox)
async def get_inbox(request: Request, conn: Conn, config: Cfg) -> Response:
    """The inbox. Empty, with status 200, when Gmail is not connected: never fake data."""
    return answer(await build_inbox(request, conn, config))


@router.post(
    "/sync",
    operation_id="syncInbox",
    tags=["inbox"],
    response_model=s.Inbox,
    responses={202: {"model": s.SyncProgress}},
)
async def sync(
    request: Request,
    conn: Conn,
    config: Cfg,
    gmail: Gm,
    key: IdemKey = None,
    body: s.SyncRequest | None = None,
) -> Response:
    """One bounded chunk of sync. 200 with the inbox when complete, 202 with progress when more is needed."""
    live: dict[str, Any] = {}

    async def handler() -> StoredResponse:
        return await _sync(request, conn, config, gmail, full=bool(body and body.full), live=live)

    return await idempotent(request, conn, key, handler, live=live)


async def _sync(
    request: Request, conn: Any, config: Any, gmail: GmailClient, *, full: bool, live: dict[str, Any]
) -> StoredResponse:
    await release(conn)
    with gmail_guard(request):
        outcome = await sync_inbox(
            conn, gmail, full=full, mode=config.gmail_mode, now=clock.now(), limit=config.inbox_max_threads
        )
    if not outcome.complete:
        return stored(s.SyncProgress(progress=s.Progress(done=outcome.done, total=outcome.total)), 202)
    inbox = await build_inbox(request, conn, config)
    if not inbox.sections and inbox.synced_at is None:  # Gmail was refused while reading the snapshot
        raise ApiError(502, "gmail_unavailable", "Gmail is disconnected")
    full_body = dump(inbox)
    live["body"] = full_body
    return StoredResponse(200, _without_text(full_body))


def _without_text(body: dict[str, Any]) -> dict[str, Any]:
    """A copy of the inbox body without ``organize_text``: the stored answer never holds message text."""
    copy = dict(body)
    copy["threads"] = {k: {kk: vv for kk, vv in v.items() if kk != "organize_text"} for k, v in body["threads"].items()}
    return copy
