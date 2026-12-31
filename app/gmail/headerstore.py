"""Where the server keeps the inbox's headers (subjects, senders, dates, labels) between two requests.

By default nowhere lasting: ``MemoryStore`` holds them in this process only. They are gone when it stops, and the
browser gives them back with a *checkpoint* (below), so that the next sync only asks Gmail what changed. A person
can choose in Settings to keep them in the database instead (``DbStore``: ``threads_cache``, ``labels_cache`` and
``sync_state``). ``store_for`` gives the right one for a connection.

A checkpoint is the store as text, signed with the app's key for one person. The browser keeps it, never reads it,
and gets a new one with every finished sync. An old one is fine: Gmail says what changed since its history ID.

The app runs as ONE process (``--max-instances 1`` in ``scripts/deploy.sh``). With more, each would have its own
memory, and a request could meet an older picture than the one before it.
"""

from __future__ import annotations

import base64
import binascii
import hashlib
import hmac
import json
import zlib
from collections.abc import Sequence
from dataclasses import asdict, replace
from datetime import datetime, timedelta
from typing import Any, Protocol
from uuid import UUID

from psycopg import AsyncConnection

from app.core.db import OWNER_ID
from app.domain.models import ThreadHeader
from app.fresh_start.detect import forget_checked
from app.gmail.base import GmailLabel

__all__ = [
    "DbStore",
    "HeaderStore",
    "MemoryStore",
    "StoreBusy",
    "choose_store",
    "clear_database",
    "forget_memory",
    "store_for",
]

Conn = AsyncConnection[Any]

SETTING = "keep_mail_on_server"
MAX_CHECKPOINT_BYTES = 20_000_000

IDLE: dict[str, Any] = {
    "history_id": None,
    "full_synced_at": None,
    "synced_at": None,
    "complete": False,
    "phase": "idle",
    "total": 0,
    "done": 0,
    "pending_thread_ids": [],
    "target_history_id": None,
    "started_at": None,
    "mailbox_hash": None,
}


class StoreBusy(Exception):
    """A sync is running, so the headers can't be moved to the other store now."""


class HeaderStore(Protocol):
    """What a sync needs. Nothing here commits: ``app.gmail.sync`` does, on its connection."""

    lasting: bool

    async def state(self) -> dict[str, Any]: ...
    async def update(self, **values: Any) -> None: ...
    async def claim(self, now: datetime, until: datetime) -> bool:
        """Take the lease, unless another sync holds it."""
        ...

    async def release(self) -> None: ...
    async def labels(self) -> list[GmailLabel]: ...
    async def replace_labels(self, labels: Sequence[GmailLabel]) -> None: ...
    async def headers(self) -> list[ThreadHeader]: ...
    async def upsert(self, header: ThreadHeader, *, known: bool) -> str | None:
        """Store a header unless a newer one is there. ``known``: its marker is certain. Answers the marker kept."""
        ...

    async def drop(self, ids: Sequence[str]) -> None: ...
    async def keep_only(self, ids: Sequence[str]) -> None: ...


# ---------------------------------------------------------------- memory


def _older(new: str, old: str) -> bool:
    return new.isdecimal() and old.isdecimal() and int(new) < int(old)


class MemoryStore:
    lasting = False

    def __init__(self) -> None:
        self._state: dict[str, Any] = {**IDLE, "lease_until": None}
        self._labels: list[GmailLabel] = []
        self._headers: dict[str, ThreadHeader] = {}

    def __repr__(self) -> str:
        return "MemoryStore(<mail hidden>)"

    @property
    def empty(self) -> bool:
        """Nothing was loaded and nothing is being loaded: a sync should start from the browser's checkpoint."""
        return self._state["history_id"] is None and self._state["phase"] == "idle"

    @property
    def ready(self) -> bool:
        """The whole inbox was loaded at least once."""
        return self._state["synced_at"] is not None

    async def state(self) -> dict[str, Any]:
        return dict(self._state)

    async def update(self, **values: Any) -> None:
        self._state.update(values)

    async def claim(self, now: datetime, until: datetime) -> bool:
        held = self._state["lease_until"]
        if held is not None and held > now:
            return False
        self._state["lease_until"] = until
        return True

    async def release(self) -> None:
        self._state["lease_until"] = None

    async def labels(self) -> list[GmailLabel]:
        return sorted(self._labels, key=lambda label: label.name)

    async def replace_labels(self, labels: Sequence[GmailLabel]) -> None:
        self._labels = list(labels)

    async def headers(self) -> list[ThreadHeader]:
        by_id = sorted(self._headers.values(), key=lambda h: h.id)
        return sorted(by_id, key=lambda h: h.last_date, reverse=True)

    async def upsert(self, header: ThreadHeader, *, known: bool) -> str | None:
        old = self._headers.get(header.id)
        if old is not None:
            if _older(header.history_id, old.history_id):
                return header.marker
            if not known:
                same = old.last_message_id == header.last_message_id
                header = replace(header, marker=old.marker if same else None)
        self._headers[header.id] = header
        return header.marker

    async def drop(self, ids: Sequence[str]) -> None:
        for thread_id in ids:
            self._headers.pop(thread_id, None)

    async def keep_only(self, ids: Sequence[str]) -> None:
        wanted = set(ids)
        self._headers = {k: v for k, v in self._headers.items() if k in wanted}

    # ---- checkpoints

    def checkpoint(self, key: str, user_id: UUID | None) -> str | None:
        """The store as signed text, once a sync has finished."""
        state = self._state
        if not state["complete"] or state["phase"] != "idle" or state["history_id"] is None:
            return None
        data = {
            "history_id": state["history_id"],
            "mailbox_hash": state["mailbox_hash"],
            "synced_at": state["synced_at"],
            "labels": [asdict(label) for label in self._labels],
            "headers": [{**asdict(h), "label_ids": sorted(h.label_ids)} for h in self._headers.values()],
        }
        packed = zlib.compress(json.dumps(data, default=datetime.isoformat).encode())
        return f"{_signature(packed, key, user_id)}.{base64.b64encode(packed).decode()}"

    def restore(self, text: str, key: str, user_id: UUID | None) -> bool:
        """Load a checkpoint this app made for this person. ``False`` (and nothing changes) for anything else."""
        signature, _, body = text.partition(".")
        try:
            packed = base64.b64decode(body, validate=True)
        except (binascii.Error, ValueError):
            return False
        if not hmac.compare_digest(signature.encode(), _signature(packed, key, user_id).encode()):
            return False
        try:
            data = json.loads(zlib.decompressobj().decompress(packed, MAX_CHECKPOINT_BYTES))
            labels = [GmailLabel(**label) for label in data["labels"]]
            headers = [
                ThreadHeader(
                    **{
                        **h,
                        "label_ids": frozenset(h["label_ids"]),
                        "last_date": datetime.fromisoformat(h["last_date"]),
                    }
                )
                for h in data["headers"]
            ]
            synced_at = datetime.fromisoformat(data["synced_at"])
        except (zlib.error, ValueError, KeyError, TypeError):  # made by another version of the app
            return False
        self._labels = labels
        self._headers = {h.id: h for h in headers}
        self._state.update(
            {**IDLE, "history_id": data["history_id"], "mailbox_hash": data["mailbox_hash"], "synced_at": synced_at}
        )
        return True


def _signature(packed: bytes, key: str, user_id: UUID | None) -> str:
    return hmac.new(key.encode(), f"inbox checkpoint:{user_id}:".encode() + packed, hashlib.sha256).hexdigest()


# ---------------------------------------------------------------- database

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


class DbStore:
    lasting = True

    def __init__(self, conn: Conn) -> None:
        self._conn = conn

    async def state(self) -> dict[str, Any]:
        cur = await self._conn.execute("select * from sync_state where id")
        row = await cur.fetchone()
        if row is None:  # the migration inserts the row; recreate it if it was removed
            await self._conn.execute("insert into sync_state (id) values (true) on conflict do nothing")
            cur = await self._conn.execute("select * from sync_state where id")
            row = await cur.fetchone()
        assert row is not None
        return dict(row)

    async def update(self, **values: Any) -> None:
        assert values.keys() <= IDLE.keys()  # the names go into the statement
        sets = ", ".join(f"{name} = %({name})s" for name in values)
        await self._conn.execute(f"update sync_state set {sets} where id", values)  # noqa: S608

    async def claim(self, now: datetime, until: datetime) -> bool:
        cur = await self._conn.execute(
            "update sync_state set lease_until = %s where id and (lease_until is null or lease_until <= %s) returning id",
            (until, now),
        )
        return await cur.fetchone() is not None

    async def release(self) -> None:
        await self._conn.execute("update sync_state set lease_until = null where id")

    async def labels(self) -> list[GmailLabel]:
        cur = await self._conn.execute("select id, name, type from labels_cache order by name")
        return [
            GmailLabel(r["id"], r["name"], "user" if r["type"] == "user" else "system") for r in await cur.fetchall()
        ]

    async def replace_labels(self, labels: Sequence[GmailLabel]) -> None:
        await self._conn.execute("delete from labels_cache")
        for label in labels:
            await self._conn.execute(
                "insert into labels_cache (id, name, type) values (%s, %s, %s)", (label.id, label.name, label.type)
            )

    async def headers(self) -> list[ThreadHeader]:
        cur = await self._conn.execute("select * from threads_cache order by last_date desc, id")
        return [
            ThreadHeader(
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
            for row in await cur.fetchall()
        ]

    async def upsert(self, header: ThreadHeader, *, known: bool) -> str | None:
        values = {**asdict(header), "label_ids": sorted(header.label_ids), "known": known}
        cur = await self._conn.execute(_UPSERT, values)
        row = await cur.fetchone()
        return header.marker if row is None else row["marker"]

    async def drop(self, ids: Sequence[str]) -> None:
        if ids:
            await self._conn.execute("delete from threads_cache where id = any(%s::text[])", (list(ids),))

    async def keep_only(self, ids: Sequence[str]) -> None:
        await self._conn.execute("delete from threads_cache where not (id = any(%s::text[]))", (list(ids),))


# ---------------------------------------------------------------- which one

_memory: dict[tuple[Any, ...], MemoryStore] = {}


def _place(conn: Conn) -> tuple[Any, ...]:
    """One person in one database."""
    info = conn.info
    return (info.host, info.port, info.dbname, getattr(conn, "user_id", None))


def _memory_of(conn: Conn) -> MemoryStore:
    return _memory.setdefault(_place(conn), MemoryStore())


def forget_memory(user_id: UUID | None = None) -> None:
    """Drop one person's headers (their account is gone), or everybody's, as a restart does."""
    for place in [p for p in _memory if user_id is None or p[-1] == user_id]:
        del _memory[place]
    forget_checked()  # what was worked out from their rows goes too (everybody's: it is cheap to redo)


async def keeps_on_server(conn: Conn) -> bool:
    """The setting. A yes is locked until this transaction ends, so nothing is written to the database's copy after
    somebody turned it off. Only the owner has the choice: for a mailbox somebody connected, disconnecting must leave
    nothing behind, also when a sync is just writing."""
    if getattr(conn, "user_id", OWNER_ID) != OWNER_ID:
        return False
    cur = await conn.execute("select value from settings where key = %s for share", (SETTING,))
    row = await cur.fetchone()
    return row is not None and row["value"] is True


async def store_for(conn: Conn) -> HeaderStore:
    """This person's store, by their setting. Opens a transaction and doesn't commit."""
    return DbStore(conn) if await keeps_on_server(conn) else _memory_of(conn)


async def clear_database(conn: Conn) -> None:
    """Remove a copy that should not be there: written by an older release during a deploy, or by a sync that hung
    while the setting was turned off. Every sync into memory calls this. Doesn't commit."""
    await conn.execute("delete from threads_cache")
    await conn.execute("delete from labels_cache")


async def choose_store(conn: Conn, *, on_server: bool, now: datetime) -> None:
    """Save the choice and move what is loaded to the other store. Going to memory leaves nothing in the database.
    Raises ``StoreBusy`` during a sync. Doesn't commit."""
    await conn.execute(
        "insert into settings (key, value) values (%s, 'false') on conflict (user_id, key) do nothing", (SETTING,)
    )
    cur = await conn.execute("select value from settings where key = %s for update", (SETTING,))
    row = await cur.fetchone()
    if row is not None and row["value"] is on_server:
        if not on_server:
            await clear_database(conn)
        return
    memory, database = _memory_of(conn), DbStore(conn)
    source: HeaderStore = memory if on_server else database
    target: HeaderStore = database if on_server else memory
    if not await source.claim(now, now + timedelta(seconds=30)):
        raise StoreBusy
    state = await source.state()
    await target.keep_only([])
    await target.replace_labels(await source.labels())
    for header in await source.headers():
        await target.upsert(header, known=True)
    await target.update(**{name: state[name] for name in IDLE})
    await source.keep_only([])
    await source.replace_labels([])
    await source.update(**IDLE)
    await source.release()
    await conn.execute(
        "update settings set value = to_jsonb(%s::boolean), updated_at = now() where key = %s", (on_server, SETTING)
    )
