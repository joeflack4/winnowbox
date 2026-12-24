"""Inbox sync and the thread-header cache (guide sections 5.5 and 12).

Real mode keeps thread headers in ``threads_cache`` and labels in ``labels_cache``; the
inbox is read from them with no Gmail call. Demo mode reads the in-memory fake each time
and never touches the database.

How a sync works (no background work: each call does at most ``budget_seconds`` of work):

1. A call claims the *lease* in ``sync_state`` with one atomic UPDATE. If another call holds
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
from app.gmail.base import (
    INBOX,
    GmailClient,
    GmailLabel,
    GmailNotFound,
    GmailThread,
    HistoryExpired,
    LabelType,
)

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


def _row_to_header(row: dict[str, Any]) -> ThreadHeader:
    return ThreadHeader(
        id=row["id"],
        subject=row["subject"],
        sender=row["sender"],
        last_date=row["last_date"],
        label_ids=frozenset(row["label_ids"]),
        last_message_id=row["last_message_id"],
        last_from_owner=row["last_from_owner"],
        history_id=row["history_id"],
        marker=row["marker"],
        counterpart=row.get("counterpart"),
        sender_kind=row.get("sender_kind"),
    )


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
    cur = await conn.execute("select id, name, type from labels_cache order by name")
    labels_rows = await cur.fetchall()
    cur = await conn.execute("select * from threads_cache order by last_date desc, id")
    thread_rows = await cur.fetchall()
    cur = await conn.execute("select synced_at, complete from sync_state where id")
    state = await cur.fetchone()
    await conn.commit()
    label_type: Callable[[str], LabelType] = lambda t: "user" if t == "user" else "system"  # noqa: E731
    return InboxSnapshot(
        labels=tuple(GmailLabel(r["id"], r["name"], label_type(r["type"])) for r in labels_rows),
        headers=tuple(_row_to_header(r) for r in thread_rows),
        synced_at=state["synced_at"] if state else None,
        complete=bool(state and state["complete"]),
    )


async def _read_header(gmail: GmailClient, thread_id: str, owner: str | None = None) -> ThreadHeader | None:
    try:
        thread = await gmail.get_thread(thread_id, full=False)
        return header_from_thread(thread, marker=organized_marker(thread), owner_address=owner)
    except GmailNotFound:
        return None


_UPSERT = """
insert into threads_cache (id, subject, sender, last_date, last_message_id, last_from_owner, label_ids, history_id, marker,
                           counterpart, sender_kind)
values (%(id)s, %(subject)s, %(sender)s, %(last_date)s, %(last_message_id)s, %(last_from_owner)s,
        %(label_ids)s::text[], %(history_id)s, %(marker)s, %(counterpart)s, %(sender_kind)s)
on conflict (user_id, id) do update set
  subject = excluded.subject, sender = excluded.sender, last_date = excluded.last_date,
  last_from_owner = excluded.last_from_owner, label_ids = excluded.label_ids,
  history_id = excluded.history_id, counterpart = excluded.counterpart, sender_kind = excluded.sender_kind,
  marker = case
    when %(known)s then excluded.marker
    when threads_cache.last_message_id = excluded.last_message_id then threads_cache.marker end,
  last_message_id = excluded.last_message_id
where case
    when excluded.history_id ~ '^[0-9]+$' and threads_cache.history_id ~ '^[0-9]+$'
    then excluded.history_id::numeric >= threads_cache.history_id::numeric
    else true end
returning marker
"""
"""Upsert that never lets an older read (a slow write-through) overwrite a newer one. Keeps the organize marker
while the newest message is unchanged."""


async def _cache_thread(conn: Conn, thread: GmailThread, owner: str | None = None) -> ThreadHeader:
    """Store the thread's header if it is in the inbox, else drop it from the cache. Does not commit."""
    known = bool(thread.last_message.snippet)
    header = header_from_thread(thread, marker=organized_marker(thread), owner_address=owner)
    if INBOX in header.label_ids:
        cur = await conn.execute(
            _UPSERT,
            {
                "id": header.id,
                "subject": header.subject,
                "sender": header.sender,
                "last_date": header.last_date,
                "last_message_id": header.last_message_id,
                "last_from_owner": header.last_from_owner,
                "label_ids": sorted(header.label_ids),
                "history_id": header.history_id,
                "marker": header.marker,
                "counterpart": header.counterpart,
                "sender_kind": header.sender_kind,
                "known": known,
            },
        )
        row = await cur.fetchone()
        if row is not None and row["marker"] != header.marker:  # no snippet: the cache kept (or cleared) it
            header = replace(header, marker=row["marker"])
    else:
        await conn.execute("delete from threads_cache where id = %s", (header.id,))
    return header


async def _drop(conn: Conn, thread_ids: Sequence[str]) -> None:
    if thread_ids:
        await conn.execute("delete from threads_cache where id = any(%s::text[])", (list(thread_ids),))


async def write_through(
    conn: Conn, thread: GmailThread, *, mode: Mode, now: datetime, owner_address: str | None = None
) -> ThreadHeader:
    """Cache the thread Gmail returned from a write. Commits. Never calls Gmail.

    ``owner_address`` is the mailbox address (optional: the ``From`` of the thread's ``SENT`` messages is used too).
    """
    if mode == "demo":
        return header_from_thread(thread, marker=organized_marker(thread), owner_address=owner_address)
    header = await _cache_thread(conn, thread, owner_address)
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
    result: list[ThreadHeader] = []
    for thread_id, thread in zip(thread_ids, threads, strict=True):
        if thread is None:
            if mode == "real":
                await _drop(conn, [thread_id])
            continue
        header = (
            header_from_thread(thread, marker=organized_marker(thread), owner_address=owner)
            if mode == "demo"
            else await _cache_thread(conn, thread, owner)
        )
        if INBOX in header.label_ids:
            result.append(header)
    if mode == "real":
        await conn.commit()
    return result


# ---------------------------------------------------------------- sync


async def _state(conn: Conn) -> dict[str, Any]:
    cur = await conn.execute("select * from sync_state where id")
    row = await cur.fetchone()
    if row is None:  # the migration inserts the row; recreate it if it was removed
        await conn.execute("insert into sync_state (id) values (true) on conflict do nothing")
        cur = await conn.execute("select * from sync_state where id")
        row = await cur.fetchone()
    assert row is not None
    return dict(row)


def _outcome(state: dict[str, Any], cached: int | None = None) -> SyncOutcome:
    if state["complete"] and state["phase"] == "idle" and cached is not None:
        return SyncOutcome(True, cached, cached)
    return SyncOutcome(bool(state["complete"]) and state["phase"] == "idle", state["done"], state["total"])


async def _cached_count(conn: Conn) -> int:
    cur = await conn.execute("select count(*) as n from threads_cache")
    row = await cur.fetchone()
    assert row is not None
    return int(row["n"])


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
    cur = await conn.execute(
        "update sync_state set lease_until = %s where id and (lease_until is null or lease_until <= %s) returning id",
        (now + timedelta(seconds=budget_seconds + LEASE_EXTRA_SECONDS), now),
    )
    claimed = await cur.fetchone()
    if claimed is None:  # someone else is syncing: report what they have done so far
        state = await _state(conn)
        await conn.commit()
        return _outcome(state)
    await conn.commit()
    try:
        return await _run(conn, gmail, full=full, now=now, limit=limit, monotonic=monotonic, deadline=deadline)
    finally:
        await _release(conn)


async def _release(conn: Conn) -> None:
    try:
        await conn.rollback()  # anything half-done from a failed step
        await conn.execute("update sync_state set lease_until = null where id")
        await conn.commit()
    except Exception:
        return


async def _run(
    conn: Conn,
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
    state = await _state(conn)
    if state["mailbox_hash"] != mailbox_hash:
        if state["mailbox_hash"] is not None:  # another mailbox: nothing cached applies
            await conn.execute("delete from threads_cache")
            await conn.execute("delete from labels_cache")
            await conn.execute(
                "update sync_state set history_id = null, full_synced_at = null, synced_at = null, complete = false,"
                " phase = 'idle', total = 0, done = 0, pending_thread_ids = '{}', target_history_id = null,"
                " started_at = null where id"
            )
        await conn.execute("update sync_state set mailbox_hash = %s where id", (mailbox_hash,))
        state = await _state(conn)
    await conn.commit()

    while True:
        phase = state["phase"]
        if phase == "idle":
            if full or state["history_id"] is None:
                state = await _begin_full(conn, gmail, now=now, limit=limit)
            else:
                state = await _begin_incremental(conn, gmail, state, now=now, limit=limit)
                if state["phase"] == "idle":
                    return _outcome(state, await _cached_count(conn))
            continue
        if state["pending_thread_ids"]:
            state = await _process(conn, gmail, state, monotonic=monotonic, deadline=deadline)
            if state["pending_thread_ids"]:
                return _outcome(state)  # out of time: the client calls again
        if phase == "full":
            # Listing done. Catch up from the history ID recorded *before* listing began.
            await conn.execute(
                "update sync_state set phase = 'idle', history_id = target_history_id, target_history_id = null,"
                " pending_thread_ids = '{}', complete = false, full_synced_at = %s where id",
                (now,),
            )
            await conn.commit()
            state = await _state(conn)
            await conn.commit()
            full = False
            continue
        # incremental finished: the cache is up to date as of target_history_id
        await conn.execute(
            "update sync_state set phase = 'idle', history_id = target_history_id, target_history_id = null,"
            " pending_thread_ids = '{}', complete = true, synced_at = %s, total = 0, done = 0 where id",
            (now,),
        )
        await conn.commit()
        state = await _state(conn)
        await conn.commit()
        return _outcome(state, await _cached_count(conn))


async def _begin_full(conn: Conn, gmail: GmailClient, *, now: datetime, limit: int) -> dict[str, Any]:
    """Record the starting history ID, then list the inbox. Stale cache rows not in the list are removed."""
    target = (await gmail.profile()).history_id  # before listing, so later changes are caught up
    await _replace_labels(conn, gmail)
    ids = await gmail.list_inbox_thread_ids(limit)
    await conn.execute("delete from threads_cache where not (id = any(%s::text[]))", (ids,))
    await conn.execute(
        "update sync_state set phase = 'full', complete = false, total = %s, done = 0,"
        " pending_thread_ids = %s::text[], target_history_id = %s, started_at = %s, full_synced_at = null where id",
        (len(ids), ids, target, now),
    )
    state = await _state(conn)
    await conn.commit()
    return state


async def _begin_incremental(
    conn: Conn, gmail: GmailClient, state: dict[str, Any], *, now: datetime, limit: int
) -> dict[str, Any]:
    """Read history since the stored ID. Expired history means a full sync."""
    try:
        delta = await gmail.history_since(state["history_id"])
    except HistoryExpired:
        return await _begin_full(conn, gmail, now=now, limit=limit)
    await _replace_labels(conn, gmail)
    await _drop(conn, delta.deleted_thread_ids)
    await conn.execute(
        "update sync_state set phase = 'incremental', total = %s, done = 0, pending_thread_ids = %s::text[],"
        " target_history_id = %s, started_at = %s where id",
        (len(delta.changed_thread_ids), list(delta.changed_thread_ids), delta.history_id, now),
    )
    state = await _state(conn)
    await conn.commit()
    if not state["pending_thread_ids"]:  # nothing changed: finish straight away
        await conn.execute(
            "update sync_state set phase = 'idle', history_id = target_history_id, target_history_id = null,"
            " complete = true, synced_at = %s, total = 0, done = 0 where id",
            (now,),
        )
        state = await _state(conn)
        await conn.commit()
    return state


async def _replace_labels(conn: Conn, gmail: GmailClient) -> None:
    labels = await gmail.list_labels()
    await conn.execute("delete from labels_cache")
    for label in labels:
        await conn.execute(
            "insert into labels_cache (id, name, type) values (%s, %s, %s)", (label.id, label.name, label.type)
        )
    await conn.commit()


async def _process(
    conn: Conn, gmail: GmailClient, state: dict[str, Any], *, monotonic: Callable[[], float], deadline: float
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
                await _drop(conn, [thread_id])
                done += 1
            elif isinstance(result, BaseException):
                retry.append(thread_id)
                failure = failure or result
            else:
                await _cache_thread(conn, result, owner)
                done += 1
        pending = [*retry, *pending]
        await conn.execute("update sync_state set pending_thread_ids = %s::text[], done = %s where id", (pending, done))
        await conn.commit()
    if failure is not None:
        raise failure
    state = await _state(conn)
    await conn.commit()
    return state
