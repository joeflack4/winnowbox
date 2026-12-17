"""The Gmail write loop (at most 5 threads at once) and turning its outcomes into truthful results.

A change is ``ok`` only when Gmail confirmed it: the thread Gmail returned must show the change.
``ChangedButUnread`` means the change DID happen: it is reported ``ok`` and the thread is refreshed
if possible. Gmail calls run concurrently; the database is written afterwards, one thread at a time,
because one connection serves the whole request.
"""

from __future__ import annotations

import asyncio
import contextlib
import logging
import time
from collections.abc import Awaitable, Callable, Sequence
from dataclasses import dataclass, field
from typing import Any

from fastapi import Request
from psycopg import AsyncConnection

from app.api import schemas as s
from app.api.common import gmail_api_error
from app.api.views import summary
from app.core import clock
from app.core.config import Config
from app.domain.models import GmailLabel, GroupingSettings, ThreadHeader
from app.gmail.base import (
    INBOX,
    GmailAuthError,
    GmailClient,
    GmailError,
    GmailNotFound,
    GmailRateLimited,
    GmailThread,
)
from app.gmail.errors import ChangedButUnread
from app.gmail.sync import mailbox_address, refresh_threads, write_through

logger = logging.getLogger("winnowbox.gmailops")

WRITE_CONCURRENCY = 5
#: A write route stops starting new Gmail calls after this many seconds (Cloud Run allows 60 a request).
#: Threads it did not reach are reported ``failed`` ("not done") so the owner can try them again.
WRITE_BUDGET_SECONDS = 35.0
NOT_DONE = "Not done: the request ran out of time. Try these again."
monotonic = time.monotonic  # a module attribute so tests can move time


async def run_limited[T, R](
    items: Sequence[T], fn: Callable[[T], Awaitable[R]], limit: int = WRITE_CONCURRENCY
) -> list[R]:
    """Call ``fn`` for each item, at most ``limit`` at once, results in order."""
    sem = asyncio.Semaphore(limit)

    async def one(item: T) -> R:
        async with sem:
            return await fn(item)

    return list(await asyncio.gather(*(one(i) for i in items)))


async def run_budgeted[T, R](
    items: Sequence[T],
    fn: Callable[[T], Awaitable[R]],
    *,
    budget: float = WRITE_BUDGET_SECONDS,
    limit: int = WRITE_CONCURRENCY,
) -> list[R | None]:
    """Like ``run_limited``, but an item that has not started when the budget is used up gives ``None``."""
    deadline = monotonic() + budget
    sem = asyncio.Semaphore(limit)

    async def one(item: T) -> R | None:
        async with sem:
            if monotonic() >= deadline:
                return None
            return await fn(item)

    return list(await asyncio.gather(*(one(i) for i in items)))


def failure_text(request: Request, exc: GmailError) -> str:
    """A short message for a per-thread failure. Never contains mail content."""
    if isinstance(exc, GmailAuthError):
        return gmail_api_error(request, exc).message
    if isinstance(exc, GmailNotFound):
        return "Gmail no longer has that thread or label"
    if isinstance(exc, GmailRateLimited):
        return "Gmail is busy. Try again shortly."
    return "Gmail did not accept the change"


@dataclass
class Outcome:
    """What happened to one thread. ``thread`` is what Gmail returned after the write."""

    thread_id: str
    thread: GmailThread | None = None
    error: str | None = None
    changed_unread: bool = False
    status: s.ThreadResultStatus = "ok"


async def safe_modify(
    request: Request, gmail: GmailClient, thread_id: str, add: list[str], remove: list[str]
) -> Outcome:
    """One ``modify_thread``, checked against Gmail's answer. Never raises a Gmail error."""
    try:
        thread = await gmail.modify_thread(thread_id, add, remove)
    except ChangedButUnread:
        return Outcome(thread_id, changed_unread=True)
    except GmailError as exc:
        logger.warning("modify failed: %s", type(exc).__name__)
        return Outcome(thread_id, error=failure_text(request, exc))
    ids = thread.label_ids
    if any(a not in ids for a in add) or any(r in ids for r in remove):
        return Outcome(thread_id, error="Gmail did not apply the change")
    return Outcome(thread_id, thread=thread)


@dataclass
class Changes:
    """Collects per-thread results, the headers to upsert and the thread IDs to drop."""

    request: Request
    conn: AsyncConnection[Any]
    config: Config
    gmail: GmailClient
    labels: Sequence[GmailLabel]
    settings: GroupingSettings
    results: list[s.ThreadResult] = field(default_factory=list)
    changed: list[ThreadHeader] = field(default_factory=list)
    removed: list[str] = field(default_factory=list)

    def fail(self, thread_id: str, error: str) -> None:
        self.results.append(s.ThreadResult(thread_id=thread_id, status="failed", error=error))

    def skip(self, thread_id: str, status: s.ThreadResultStatus) -> None:
        self.results.append(s.ThreadResult(thread_id=thread_id, status=status))

    async def settle(self, outcome: Outcome) -> None:
        """Record one outcome. The cache is written through; a thread that left the inbox is dropped."""
        if outcome.error is not None:
            self.fail(outcome.thread_id, outcome.error)
            return
        header: ThreadHeader | None = None
        known = False  # true when we know whether the thread is still in the inbox
        if outcome.thread is not None:
            try:
                header = await write_through(
                    self.conn,
                    outcome.thread,
                    mode=self.config.gmail_mode,
                    now=clock.now(),
                    owner_address=await mailbox_address(self.gmail),
                )
                known = True
            except Exception as exc:  # the change happened; a cache problem must not look like a failure
                logger.error("cache write failed after a change: %s", type(exc).__name__)
                await self._rollback()
        else:
            known, header = await self._refresh(outcome.thread_id)
        if header is not None and INBOX in header.label_ids:
            self.changed.append(header)
            thread = summary(header, self.labels, self.settings)
            self.results.append(s.ThreadResult(thread_id=outcome.thread_id, status=outcome.status, thread=thread))
            return
        if known:
            self.removed.append(outcome.thread_id)
        self.results.append(s.ThreadResult(thread_id=outcome.thread_id, status=outcome.status))

    async def settle_all(self, thread_ids: Sequence[str], outcomes: Sequence[Outcome | None]) -> None:
        """Settle outcomes in request order; an item the time budget never reached is a failure."""
        for thread_id, outcome in zip(thread_ids, outcomes, strict=True):
            if outcome is None:
                self.fail(thread_id, NOT_DONE)
            else:
                await self.settle(outcome)

    async def refresh_ok(self, thread_id: str, status: s.ThreadResultStatus = "ok") -> None:
        """A thread whose state we want shown after Gmail answered without returning it (trash, no-ops)."""
        await self.settle(Outcome(thread_id, status=status, changed_unread=True))

    async def _refresh(self, thread_id: str) -> tuple[bool, ThreadHeader | None]:
        try:
            found = await refresh_threads(
                self.conn, self.gmail, [thread_id], mode=self.config.gmail_mode, now=clock.now()
            )
        except Exception as exc:  # shown as done without a row; the next sync repairs the cache
            logger.warning("refresh after change failed: %s", type(exc).__name__)
            await self._rollback()
            return False, None
        return True, (found[0] if found else None)

    async def _rollback(self) -> None:
        with contextlib.suppress(Exception):
            await self.conn.rollback()


__all__ = ["Changes", "Outcome", "failure_text", "run_limited", "safe_modify"]
