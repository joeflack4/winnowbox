"""Inbox sync and the thread-header cache (guide sections 5.5 and 12).

Real mode keeps thread headers and labels in a store (``app.gmail.headerstore``: this process's memory, or the
database if the person chose that); the inbox is read from it with no Gmail call. Demo mode reads the in-memory
fake each time and never touches either.

How a sync works (no background work: each call does at most ``budget_seconds`` of work):

1. A call claims the *lease* in the store, in one step. If another call holds
   it, this one changes nothing and returns the progress it can see. Two syncs at once are safe.
2. A **full** sync first reads the mailbox history ID (``target_history_id``), *then* lists the
   inbox, and saves the list as ``pending_thread_ids``. Chunks fetch headers for the pending
   threads and commit after every batch. ``complete`` stays false until the end, so a partly
   finished sync is never shown as complete.
3. When the list is empty the sync switches to **incremental** from ``target_history_id``: changes
   made in Gmail during the long sync are caught up. Incremental sync reads ``history.list``, fetches
   the threads it names (also in chunks) and only then marks ``complete``.
4. ``HistoryExpired`` starts a full sync. A thread that is gone when fetched is skipped.

No transaction is open while a Gmail call is in flight: every database step commits first.
"""

from __future__ import annotations

import asyncio
import hashlib
import time
import weakref
from collections.abc import Callable, Sequence
from dataclasses import replace
from datetime import datetime, timedelta
from typing import Any, Literal

from psycopg import AsyncConnection

from app.domain.models import InboxSnapshot, SyncOutcome, ThreadHeader, header_from_thread
from app.gmail.base import INBOX, GmailClient, GmailNotFound, GmailThread, HistoryExpired
from app.gmail.headerstore import IDLE, HeaderStore, store_for

Conn = AsyncConnection[Any]
Mode = Literal["demo", "real"]

DEFAULT_LIMIT = 300
BATCH_SIZE = 5
"""Threads fetched at once. The adapter's token bucket paces the quota."""
LEASE_EXTRA_SECONDS = 60.0
"""Added to the budget when claiming the lease, to cover the last in-flight batch."""

ORGANIZED_PREFIX = "Organized hierarchy:"
"""The first line of the organize reply (``app.domain.organize.ORGANIZE_MARKER``)."""

_address_cache: weakref.WeakKeyDictionary[Any, str] = weakref.WeakKeyDictionary()


async def mailbox_address(gmail: GmailClient) -> str:
    """The mailbox address from ``profile()``, cached in memory per client (never stored)."""
    cached = _address_cache.get(gmail)
    if cached is None:
        cached = (await gmail.profile()).address
        _address_cache[gmail] = cached
    return cached


def organized_marker(thread: GmailThread) -> str | None:
    """``"organized"`` when the LAST message carries ``SENT`` and its snippet starts with the organize marker.

    Only a hint for which threads to read in full: the snippet is Gmail's short preview, and the
    exact check is ``app.domain.organize.organize_info`` on the full message. The snippet itself is
    never stored. With no snippet (``""``) nothing is known; callers keep the old marker only while
    the newest message is unchanged.
    """
    last = thread.last_message
    if last.sent_by_owner and last.snippet.startswith(ORGANIZED_PREFIX):
        return "organized"
    return None


def make_gmail_client(config: Any, secrets: Any | None) -> GmailClient | None:
    """Demo: ``FakeGmail``. Real with a complete secret: ``RealGmail``. Real without: ``None`` (not connected).

    ``config`` is an ``app.core.config.Config`` and ``secrets`` a ``GmailSecrets`` (typed loosely so
    this module imports without the core package).
    """
    if config.gmail_mode == "demo":
        from app.core import clock
        from app.gmail.fake import FakeGmail

        return FakeGmail(clock=clock.now)
    fields = ("client_id", "client_secret", "refresh_token", "address")
    if secrets is None or not all(getattr(secrets, f, "") for f in fields):
        return None
    from app.gmail.real import RealGmail

    return RealGmail(
        client_id=secrets.client_id,
        client_secret=secrets.client_secret,
        refresh_token=secrets.refresh_token,
        address=secrets.address,
    )


# ---------------------------------------------------------------- cache access


async def read_snapshot(conn: Conn, gmail: GmailClient | None, *, mode: Mode, now: datetime) -> InboxSnapshot:
    """The inbox as the app shows it. Real: from the cache, no Gmail call. Demo: from the fake, in memory."""
    if mode == "demo":
        if gmail is None:
            raise ValueError("demo mode needs the fake mailbox")
        labels = await gmail.list_labels()
        owner = await mailbox_address(gmail)
        headers = [await _read_header(gmail, tid, owner) for tid in await gmail.list_inbox_thread_ids(DEFAULT_LIMIT)]
        return InboxSnapshot(
            labels=tuple(labels),
            headers=tuple(h for h in headers if h is not None),
            synced_at=now,
            complete=True,
        )
    store = await store_for(conn)
    labels = await store.labels()
    kept = await store.headers()
    state = await store.state()
    await conn.commit()
    return InboxSnapshot(
        labels=tuple(labels), headers=tuple(kept), synced_at=state["synced_at"], complete=bool(state["complete"])
    )


async def _read_header(gmail: GmailClient, thread_id: str, owner: str | None = None) -> ThreadHeader | None:
    try:
        thread = await gmail.get_thread(thread_id, full=False)
        return header_from_thread(thread, marker=organized_marker(thread), owner_address=owner)
    except GmailNotFound:
        return None


async def _cache_thread(store: HeaderStore, thread: GmailThread, owner: str | None = None) -> ThreadHeader:
    """Store the thread's header if it is in the inbox, else drop it from the cache. Does not commit."""
    header = header_from_thread(thread, marker=organized_marker(thread), owner_address=owner)
    if INBOX not in header.label_ids:
        await store.drop([header.id])
        return header
    marker = await store.upsert(header, known=bool(thread.last_message.snippet))
    return header if marker == header.marker else replace(header, marker=marker)  # no snippet: the old one counts


async def write_through(
    conn: Conn, thread: GmailThread, *, mode: Mode, now: datetime, owner_address: str | None = None
) -> ThreadHeader:
    """Cache the thread Gmail returned from a write. Commits. Never calls Gmail.

    ``owner_address`` is the mailbox address (optional: the ``From`` of the thread's ``SENT`` messages is used too).
    """
    if mode == "demo":
        return header_from_thread(thread, marker=organized_marker(thread), owner_address=owner_address)
    header = await _cache_thread(await store_for(conn), thread, owner_address)
    await conn.commit()
    return header


async def refresh_threads(
    conn: Conn, gmail: GmailClient, thread_ids: Sequence[str], *, mode: Mode, now: datetime
) -> list[ThreadHeader]:
    """Re-read headers after a write and update the cache. Returns headers of threads still in the inbox.

    A thread Gmail no longer has is dropped from the cache. Other Gmail errors propagate.
    """
    sem = asyncio.Semaphore(BATCH_SIZE)
    owner = await mailbox_address(gmail)

    async def read(thread_id: str) -> GmailThread | None:
        async with sem:
            try:
                return await gmail.get_thread(thread_id, full=False)
            except GmailNotFound:
                return None

    threads = await asyncio.gather(*(read(t) for t in thread_ids))
    store = None if mode == "demo" else await store_for(conn)
    result: list[ThreadHeader] = []
    for thread_id, thread in zip(thread_ids, threads, strict=True):
        if thread is None:
            if store is not None:
                await store.drop([thread_id])
            continue
        header = (
            header_from_thread(thread, marker=organized_marker(thread), owner_address=owner)
            if store is None
            else await _cache_thread(store, thread, owner)
        )
        if INBOX in header.label_ids:
            result.append(header)
    if store is not None:
        await conn.commit()
    return result


# ---------------------------------------------------------------- sync


def _outcome(state: dict[str, Any], cached: int | None = None) -> SyncOutcome:
    if state["complete"] and state["phase"] == "idle" and cached is not None:
        return SyncOutcome(True, cached, cached)
    return SyncOutcome(bool(state["complete"]) and state["phase"] == "idle", state["done"], state["total"])


async def sync_inbox(
    conn: Conn,
    gmail: GmailClient,
    *,
    full: bool,
    mode: Mode,
    now: datetime,
    budget_seconds: float = 20.0,
    limit: int = DEFAULT_LIMIT,
    monotonic: Callable[[], float] = time.monotonic,
) -> SyncOutcome:
    """Do one bounded chunk of sync. The client calls again while ``complete`` is false.

    ``full`` only matters when no sync is running: a running full or catch-up sync is continued,
    never restarted. Commits its progress after every batch. Gmail errors propagate after the
    progress made so far is saved (``GmailAuthError`` means disconnected).
    """
    if mode == "demo":
        n = len(await gmail.list_inbox_thread_ids(limit))
        return SyncOutcome(True, n, n)
    deadline = monotonic() + budget_seconds
    store = await store_for(conn)
    if not await store.claim(now, now + timedelta(seconds=budget_seconds + LEASE_EXTRA_SECONDS)):
        state = await store.state()  # someone else is syncing: report what they have done so far
        await conn.commit()
        return _outcome(state)
    await conn.commit()
    try:
        return await _run(conn, store, gmail, full=full, now=now, limit=limit, monotonic=monotonic, deadline=deadline)
    finally:
        await _release(conn, store)


async def _release(conn: Conn, store: HeaderStore) -> None:
    try:
        await conn.rollback()  # anything half-done from a failed step
        await store.release()
        await conn.commit()
    except Exception:
        return


async def _saved(conn: Conn, store: HeaderStore, **values: Any) -> dict[str, Any]:
    """Save these and answer the state after it. Commits."""
    if values:
        await store.update(**values)
    state = await store.state()
    await conn.commit()
    return state


async def _done(conn: Conn, store: HeaderStore, state: dict[str, Any]) -> SyncOutcome:
    count = len(await store.headers())
    await conn.commit()
    return _outcome(state, count)


async def _run(
    conn: Conn,
    store: HeaderStore,
    gmail: GmailClient,
    *,
    full: bool,
    now: datetime,
    limit: int,
    monotonic: Callable[[], float],
    deadline: float,
) -> SyncOutcome:
    address = await mailbox_address(gmail)
    mailbox_hash = hashlib.sha256(address.lower().encode()).hexdigest()
    state = await _saved(conn, store)
    if state["mailbox_hash"] != mailbox_hash:
        if state["mailbox_hash"] is not None:  # another mailbox: nothing cached applies
            await store.keep_only([])
            await store.replace_labels([])
            await store.update(**IDLE)
        state = await _saved(conn, store, mailbox_hash=mailbox_hash)

    while True:
        phase = state["phase"]
        if phase == "idle":
            if full or state["history_id"] is None:
                state = await _begin_full(conn, store, gmail, now=now, limit=limit)
            else:
                state = await _begin_incremental(conn, store, gmail, state, now=now, limit=limit)
                if state["phase"] == "idle":
                    return await _done(conn, store, state)
            continue
        if state["pending_thread_ids"]:
            state = await _process(conn, store, gmail, state, monotonic=monotonic, deadline=deadline)
            if state["pending_thread_ids"]:
                return _outcome(state)  # out of time: the client calls again
        finished: dict[str, Any] = {
            "phase": "idle",
            "history_id": state["target_history_id"],
            "target_history_id": None,
            "pending_thread_ids": [],
        }
        if phase == "full":
            # Listing done. Catch up from the history ID recorded *before* listing began.
            state = await _saved(conn, store, **finished, complete=False, full_synced_at=now)
            full = False
            continue
        # incremental finished: the cache is up to date as of target_history_id
        state = await _saved(conn, store, **finished, complete=True, synced_at=now, total=0, done=0)
        return await _done(conn, store, state)


async def _begin_full(
    conn: Conn, store: HeaderStore, gmail: GmailClient, *, now: datetime, limit: int
) -> dict[str, Any]:
    """Record the starting history ID, then list the inbox. Stale cache rows not in the list are removed."""
    target = (await gmail.profile()).history_id  # before listing, so later changes are caught up
    await _replace_labels(conn, store, gmail)
    ids = await gmail.list_inbox_thread_ids(limit)
    await store.keep_only(ids)
    return await _saved(
        conn, store, phase="full", complete=False, total=len(ids), done=0, pending_thread_ids=list(ids),
        target_history_id=target, started_at=now, full_synced_at=None,
    )  # fmt: skip


async def _begin_incremental(
    conn: Conn, store: HeaderStore, gmail: GmailClient, state: dict[str, Any], *, now: datetime, limit: int
) -> dict[str, Any]:
    """Read history since the stored ID. Expired history means a full sync."""
    try:
        delta = await gmail.history_since(state["history_id"])
    except HistoryExpired:
        return await _begin_full(conn, store, gmail, now=now, limit=limit)
    await _replace_labels(conn, store, gmail)
    await store.drop(delta.deleted_thread_ids)
    changed = list(delta.changed_thread_ids)
    if not changed:  # nothing changed: finish straight away
        return await _saved(
            conn, store, phase="idle", history_id=delta.history_id, target_history_id=None, pending_thread_ids=[],
            started_at=now, complete=True, synced_at=now, total=0, done=0,
        )  # fmt: skip
    return await _saved(
        conn, store, phase="incremental", total=len(changed), done=0, pending_thread_ids=changed,
        target_history_id=delta.history_id, started_at=now,
    )  # fmt: skip


async def _replace_labels(conn: Conn, store: HeaderStore, gmail: GmailClient) -> None:
    await store.replace_labels(await gmail.list_labels())
    await conn.commit()


async def _process(
    conn: Conn,
    store: HeaderStore,
    gmail: GmailClient,
    state: dict[str, Any],
    *,
    monotonic: Callable[[], float],
    deadline: float,
) -> dict[str, Any]:
    """Fetch pending threads in batches until the budget is used. Commits after each batch."""
    pending: list[str] = list(state["pending_thread_ids"])
    owner = await mailbox_address(gmail)
    done = int(state["done"])
    failure: BaseException | None = None
    while pending and monotonic() < deadline and failure is None:
        batch, pending = pending[:BATCH_SIZE], pending[BATCH_SIZE:]
        results = await asyncio.gather(*(gmail.get_thread(t, full=False) for t in batch), return_exceptions=True)
        retry: list[str] = []
        for thread_id, result in zip(batch, results, strict=True):
            if isinstance(result, GmailNotFound):  # vanished meanwhile: skip it
                await store.drop([thread_id])
                done += 1
            elif isinstance(result, BaseException):
                retry.append(thread_id)
                failure = failure or result
            else:
                await _cache_thread(store, result, owner)
                done += 1
        pending = [*retry, *pending]
        state = await _saved(conn, store, pending_thread_ids=list(pending), done=done)
    if failure is not None:
        raise failure
    return state
