"""Routes: inbox and sync (``GET /inbox``, ``POST /sync``). Owner: WP5. ``GET /threads/{id}`` is in threads.py."""

from __future__ import annotations

from typing import Any

from fastapi import Request, Response
from fastapi.responses import JSONResponse

from app.api import schemas as s
from app.api.common import (
    Cfg,
    Conn,
    Gm,
    IdemKey,
    answer,
    gmail_guard,
    idempotent_stored,
    mail_not_loaded,
    mark_connected,
    session_router,
    stored,
)
from app.api.inboxdata import build_inbox
from app.core import clock
from app.core.idempotency import KEY_RETENTION, StoredResponse
from app.gmail.base import GmailClient
from app.gmail.headerstore import MemoryStore, clear_database, store_for
from app.gmail.sync import sync_inbox

router = session_router()


@router.get("/inbox", operation_id="getInbox", tags=["inbox"], response_model=s.Inbox)
async def get_inbox(request: Request, conn: Conn, config: Cfg) -> Response:
    """The inbox. Empty, with status 200, when Gmail is not connected: never fake data."""
    return answer(await build_inbox(request, conn, config))


SYNCED = {"synced": True}
KEY_PURGE_BATCH = 200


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
    """One bounded chunk of sync. 200 with the inbox when complete, 202 with progress when more is needed.

    Sync is naturally repeatable, so the stored answer is only a small marker (or the progress numbers):
    a repeat with the same key rebuilds the inbox from the cache and never syncs again.
    """

    async def handler() -> StoredResponse:
        return await _sync(request, conn, config, gmail, body or s.SyncRequest())

    result = await idempotent_stored(request, conn, key, handler)
    if result.status_code == 200 and result.body == SYNCED:
        inbox = await build_inbox(request, conn, config)
        return answer(inbox.model_copy(update={"checkpoint": await _checkpoint(conn, config)}))
    return JSONResponse(result.body, status_code=result.status_code)


async def _purge_old_keys(conn: Any) -> None:
    """A bounded delete of idempotency keys older than 48 hours, cheap enough for every sync."""
    await conn.execute(
        "delete from idempotency_keys where key in (select key from idempotency_keys where created_at < %s limit %s)",
        (clock.now() - KEY_RETENTION, KEY_PURGE_BATCH),
    )
    await conn.commit()


def _signing(conn: Any, config: Any) -> tuple[str, Any]:
    return config.core.session_key or "", getattr(conn, "user_id", None)


async def _checkpoint(conn: Any, config: Any) -> str | None:
    """For the browser to keep, when the server's own copy is only in memory."""
    if config.gmail_mode == "demo":
        return None
    store = await store_for(conn)
    await conn.commit()
    return store.checkpoint(*_signing(conn, config)) if isinstance(store, MemoryStore) else None


async def _sync(request: Request, conn: Any, config: Any, gmail: GmailClient, body: s.SyncRequest) -> StoredResponse:
    await _purge_old_keys(conn)
    if config.gmail_mode == "real":
        store = await store_for(conn)
        await conn.commit()
        if isinstance(store, MemoryStore):
            await clear_database(conn)
            await conn.commit()
        if isinstance(store, MemoryStore) and store.empty:
            if body.checkpoint is not None:
                store.restore(body.checkpoint, *_signing(conn, config))  # unusable: the sync reads everything
            elif not body.full:
                raise mail_not_loaded()
    with gmail_guard(request):
        outcome = await sync_inbox(
            conn, gmail, full=body.full, mode=config.gmail_mode, now=clock.now(), limit=config.inbox_max_threads
        )
    mark_connected(request)
    if not outcome.complete:
        return stored(s.SyncProgress(progress=s.Progress(done=outcome.done, total=outcome.total)), 202)
    return StoredResponse(200, dict(SYNCED))
