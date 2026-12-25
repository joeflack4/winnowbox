"""The sample mailbox: made-up emails for people who have not connected Gmail.

Everybody gets the same emails (``sample_mail.py``). What a person changes (labels, archiving, trash, replies) is
kept as a small JSON object of differences, so it survives a restart and stays theirs. ``SampleGmail`` is a
``FakeGmail`` that reads those differences before it answers and saves them after a change, in one transaction,
so that two requests, or two copies of the app during a deploy, never lose each other's changes.

The text of a reply written in the sample mailbox is not saved: Winnowbox never stores the text of messages.
"""

from __future__ import annotations

import asyncio
import hashlib
import json
from collections.abc import AsyncIterator, Callable
from contextlib import AbstractAsyncContextManager, asynccontextmanager
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from functools import cache
from typing import Any, Protocol

from app.gmail.base import (
    INBOX,
    GmailError,
    GmailLabel,
    GmailMessage,
    GmailThread,
    GmailUnavailable,
    HistoryDelta,
    MailScope,
    Profile,
)
from app.gmail.fake import FakeGmail
from app.gmail.fixtures import fixture_labels
from app.gmail.sample_mail import MAILING_LISTS, ONE_OFF, OWN_LABELS, REPEATS

__all__ = ["SAMPLE_ADDRESS", "SampleGmail", "SampleStore", "SampleTransaction", "sample_emails", "sample_kinds"]

SAMPLE_ADDRESS = "you@sample.example.com"
#: The newest sample email is a little older than this.
SAMPLE_NOW = datetime(2026, 12, 21, 18, 0, tzinfo=UTC)
UNSAVED_TEXT = "(Winnowbox does not save the text of replies written in the sample mailbox.)"
#: The most one person's changes may take in the database everyone shares (``FakeGmail`` limits labels and replies).
MAX_STATE_CHARS = 500_000

State = dict[str, Any]


class SampleTransaction(Protocol):
    state: State
    """What was saved. Assign a new value to save it when the block ends well."""


class SampleStore(Protocol):
    """Where one person's changes are kept."""

    async def load(self) -> State: ...

    def transaction(self) -> AbstractAsyncContextManager[SampleTransaction]:
        """Lock the saved changes, and save ``state`` at the end."""
        ...


@cache
def _rows() -> tuple[tuple[str, ...], ...]:
    """``(kind, how, sender, address, subject, text)`` of every email, in a fixed, well mixed order."""
    rows = [tuple(line.split("|")) for line in ONE_OFF.strip().splitlines()]
    for line in REPEATS.strip().splitlines():
        kind, how, sender, address, subject, text, values = line.split("|")
        rows += [(kind, how, sender, address, subject.format(v), text) for v in values.split(";")]
    return tuple(sorted(rows, key=lambda r: hashlib.sha256("|".join(r).encode()).digest()))


def sample_kinds() -> dict[str, tuple[str, str]]:
    """``{thread id: (right preset key or "-", how)}``, to measure a model (never shown to it)."""
    return {f"s{n:03d}": (row[0], row[1]) for n, row in enumerate(_rows(), start=1)}


@cache
def _base() -> tuple[tuple[GmailLabel, ...], dict[str, tuple[GmailMessage, ...]]]:
    """The mailbox everybody starts with. Shared by all users in memory, so it must never be changed."""
    system = [x for x in fixture_labels() if x.type == "system"]
    own = [GmailLabel(f"Label_{n}", name, "user") for n, name in enumerate(OWN_LABELS, start=1)]
    label_of = {subject: label.id for label in own for subject in OWN_LABELS[label.name]}
    threads: dict[str, tuple[GmailMessage, ...]] = {}
    for n, (_, _, sender, address, subject, text) in enumerate(_rows(), start=1):
        tid = f"s{n:03d}"
        threads[tid] = (
            GmailMessage(
                id=f"m_{tid}",
                thread_id=tid,
                label_ids=(INBOX, *([label_of[subject]] if subject in label_of else [])),
                from_=f"{sender} <{address}>",
                to=(f"You <{SAMPLE_ADDRESS}>",),
                cc=(),
                reply_to=None,
                subject=subject,
                date=SAMPLE_NOW - timedelta(minutes=n * 311 + n * n % 97),
                rfc_message_id=f"<{tid}@mail.example.com>",
                references="",
                plain=text,
                unsubscribe=address in MAILING_LISTS,
            ),
        )
    return (*system, *own), threads


def sample_emails() -> list[GmailMessage]:
    """Every made-up email, newest first."""
    return [messages[0] for messages in _base()[1].values()]


class SampleGmail(FakeGmail):
    """One person's sample mailbox. Make one per request, or keep it: a change always starts from what is saved."""

    def __init__(self, store: SampleStore, *, clock: Callable[[], datetime]) -> None:
        self._store = store
        self._lock = asyncio.Lock()
        self._loaded = False
        super().__init__(owner_address=SAMPLE_ADDRESS, clock=clock, bounded=True)

    # ------------------------------------------------------------ differences

    def _load(self) -> None:
        self._apply({})

    def _apply(self, state: State) -> None:
        """The base mailbox with ``state`` on top."""
        labels, threads = _base()
        self._labels = [
            *(x for x in labels if x.type == "system"),
            *(
                (GmailLabel(i, n, "user") for i, n in state["labels"])
                if "labels" in state
                else (x for x in labels if x.type == "user")
            ),
        ]
        self._threads = {tid: list(messages) for tid, messages in threads.items()}
        for saved in state.get("messages", []):
            self._threads.setdefault(saved["thread_id"], []).append(_message_from(saved))
        for tid, per_message in state.get("thread_labels", {}).items():
            messages = self._threads.get(tid, [])
            for i, ids in enumerate(per_message[: len(messages)]):
                messages[i] = replace(messages[i], label_ids=tuple(ids))
        self._counter = self._floor = int(state.get("counter", 1000))
        self._serial = int(state.get("serial", 0))
        self._log = []
        self._added_messages, self._added_chars = len(state.get("messages", [])), 0
        self._thread_history = {tid: str(self._counter) for tid in self._threads}

    def _differences(self) -> State:
        """What differs from the base mailbox. Headers and labels only, never the text of a message."""
        _, threads = _base()
        added = [m for tid, ms in self._threads.items() for m in ms[len(threads.get(tid, ())) :]]
        added.sort(key=lambda m: m.date)
        changed = {
            tid: [list(m.label_ids) for m in messages]
            for tid, messages in self._threads.items()
            if [m.label_ids for m in messages] != [m.label_ids for m in threads.get(tid, ())]
        }
        return {
            "labels": [[x.id, x.name] for x in self._labels if x.type == "user"],
            "thread_labels": changed,
            "messages": [_message_to(m) for m in added],
            "counter": self._counter,
            "serial": self._serial,
        }

    async def _fresh(self) -> None:
        """Load the saved changes once, before the first answer."""
        async with self._lock:
            if not self._loaded:
                self._apply(await self._store.load())
                self._loaded = True

    @asynccontextmanager
    async def _change(self) -> AsyncIterator[None]:
        """Make one change on top of what is saved now, and save it. A change that cannot be saved is undone."""
        async with self._lock:
            try:
                async with self._store.transaction() as tx:
                    self._apply(tx.state)
                    self._loaded = True
                    yield
                    state = self._differences()
                    if len(json.dumps(state)) > MAX_STATE_CHARS:
                        raise GmailUnavailable("the sample mailbox is full")
                    tx.state = state
            except GmailError:
                self._loaded = False  # read again what is saved before the next answer
                raise
            except Exception:
                self._loaded = False
                raise GmailUnavailable("the sample mailbox could not be saved") from None

    # ------------------------------------------------------------ GmailClient

    async def profile(self) -> Profile:
        await self._fresh()
        return await super().profile()

    async def list_labels(self) -> list[GmailLabel]:
        await self._fresh()
        return await super().list_labels()

    async def list_inbox_thread_ids(self, limit: int) -> list[str]:
        await self._fresh()
        return await super().list_inbox_thread_ids(limit)

    async def list_unlabelled_thread_ids(self, scope: MailScope, limit: int) -> list[str]:
        await self._fresh()
        return await super().list_unlabelled_thread_ids(scope, limit)

    async def get_thread(self, thread_id: str, *, full: bool) -> GmailThread:
        await self._fresh()
        return await super().get_thread(thread_id, full=full)

    async def get_message(self, message_id: str) -> GmailMessage:
        await self._fresh()
        return await super().get_message(message_id)

    async def history_since(self, history_id: str) -> HistoryDelta:
        await self._fresh()
        return await super().history_since(history_id)

    async def create_label(self, name: str) -> GmailLabel:
        async with self._change():
            return await super().create_label(name)

    async def rename_label(self, label_id: str, name: str) -> GmailLabel:
        async with self._change():
            return await super().rename_label(label_id, name)

    async def delete_label(self, label_id: str) -> None:
        async with self._change():
            await super().delete_label(label_id)

    async def modify_thread(self, thread_id: str, add: list[str], remove: list[str]) -> GmailThread:
        async with self._change():
            return await super().modify_thread(thread_id, add, remove)

    async def trash_thread(self, thread_id: str) -> None:
        async with self._change():
            await super().trash_thread(thread_id)

    async def send(self, raw_message: bytes, thread_id: str | None) -> GmailMessage:
        async with self._change():
            return await super().send(raw_message, thread_id)


def _message_to(m: GmailMessage) -> State:
    return {
        "id": m.id,
        "thread_id": m.thread_id,
        "label_ids": list(m.label_ids),
        "from": m.from_,
        "to": list(m.to),
        "cc": list(m.cc),
        "subject": m.subject,
        "date": m.date.isoformat(),
        "rfc_message_id": m.rfc_message_id,
        "references": m.references,
    }


def _message_from(d: State) -> GmailMessage:
    return GmailMessage(
        id=d["id"],
        thread_id=d["thread_id"],
        label_ids=tuple(d["label_ids"]),
        from_=d["from"],
        to=tuple(d["to"]),
        cc=tuple(d["cc"]),
        reply_to=None,
        subject=d["subject"],
        date=datetime.fromisoformat(d["date"]),
        rfc_message_id=d["rfc_message_id"],
        references=d["references"],
        plain=UNSAVED_TEXT,
    )
