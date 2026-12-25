"""Building the inbox and the ``inbox_patch`` that write routes answer with.

Real mode reads the cache (``read_snapshot``); demo mode reads the fake mailbox. When Gmail is not
connected or was refused, there is no snapshot at all and the inbox is empty: never fake data.
"""

from __future__ import annotations

import asyncio
import logging
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime
from typing import Any

from fastapi import Request
from psycopg import AsyncConnection

from app.api import schemas as s
from app.api.common import gmail_of, gmail_state, mail_not_loaded, mark_connected, mark_disconnected
from app.api.views import ORGANIZED, labels_view, run_summary, section_view, summary
from app.core import clock
from app.core.config import Config
from app.core.stores import get_grouping_settings, list_actions
from app.domain.grouping import build_sections
from app.domain.models import ActionDef, GmailLabel, GroupingSettings, Section, ThreadHeader
from app.domain.organize import organize_info
from app.gmail.base import INBOX, GmailAuthError, GmailClient, GmailError
from app.gmail.headerstore import MemoryStore, store_for
from app.gmail.sync import read_snapshot
from app.runner.service import list_runs

logger = logging.getLogger("winnowbox.inbox")

#: Copy-stage threads read in full when the inbox is built. More than this show their stage without
#: the text (the thread view has it), so a mailbox full of organized threads cannot make the page slow.
MAX_ORGANIZE_READS = 10
READ_CONCURRENCY = 5


@dataclass(frozen=True)
class InboxView:
    """What the inbox is made from, read once."""

    headers: tuple[ThreadHeader, ...]
    labels: tuple[GmailLabel, ...]
    settings: GroupingSettings
    actions: list[ActionDef]
    sections: list[Section]
    synced_at: datetime | None
    complete: bool


async def load_view(request: Request, conn: AsyncConnection[Any], config: Config) -> InboxView | None:
    """The inbox data, or ``None`` when Gmail is not connected or disconnected."""
    gmail = gmail_of(request)
    if gmail is None or gmail_state(request, config) == "disconnected":
        return None
    now = clock.now()
    try:
        snapshot = await read_snapshot(conn, gmail, mode=config.gmail_mode, now=now)
    except GmailAuthError:
        mark_disconnected(request)
        return None
    mark_connected(request)
    settings = await get_grouping_settings(conn)
    actions = await list_actions(conn)
    await conn.commit()
    sections = build_sections(snapshot.headers, snapshot.labels, settings, actions)
    return InboxView(
        headers=snapshot.headers,
        labels=snapshot.labels,
        settings=settings,
        actions=actions,
        sections=sections,
        synced_at=snapshot.synced_at,
        complete=snapshot.complete,
    )


def empty_inbox() -> s.Inbox:
    return s.Inbox(synced_at=None, complete=False, labels=[], sections=[], threads={}, active_runs=[])


async def organize_details(
    request: Request, gmail: GmailClient, headers: Sequence[ThreadHeader]
) -> dict[str, str | None]:
    """``thread_id -> text`` for threads whose cache marker says they may be in the copy stage.

    The marker is only a hint; ``organize_info`` on the full thread decides. A thread that is no longer
    in the copy stage is absent from the result. At most ``MAX_ORGANIZE_READS`` are read; the rest are
    copy stage with no text. Nothing here is stored or logged.
    """
    marked = [h for h in headers if h.marker == ORGANIZED]
    result: dict[str, str | None] = {h.id: None for h in marked[MAX_ORGANIZE_READS:]}
    sem = asyncio.Semaphore(READ_CONCURRENCY)

    async def read(header: ThreadHeader) -> tuple[str, bool, str | None]:
        async with sem:
            try:
                info = organize_info(await gmail.get_thread(header.id, full=True))
            except GmailAuthError:
                mark_disconnected(request)
                return header.id, True, None
            except GmailError as exc:
                logger.warning("organize text not read: %s", type(exc).__name__)
                return header.id, True, None
        return header.id, info.stage == "copy", info.text

    for thread_id, copy, text in await asyncio.gather(*(read(h) for h in marked[:MAX_ORGANIZE_READS])):
        if copy:
            result[thread_id] = text
    return result


def _summaries(
    headers: Sequence[ThreadHeader],
    view: InboxView,
    organize: dict[str, str | None],
    *,
    use_marker: bool,
) -> dict[str, s.ThreadSummary]:
    out: dict[str, s.ThreadSummary] = {}
    for h in headers:
        if use_marker:
            stage: s.OrganizeStage = "copy" if h.id in organize else "run"
            out[h.id] = summary(h, view.labels, view.settings, stage=stage, organize_text=organize.get(h.id))
        else:
            out[h.id] = summary(h, view.labels, view.settings)
    return out


async def build_inbox(request: Request, conn: AsyncConnection[Any], config: Config) -> s.Inbox:
    """``GET /api/inbox``. Empty (but 200) when Gmail is not connected."""
    gmail = gmail_of(request)
    if gmail is None or gmail_state(request, config) == "disconnected":
        return empty_inbox()
    if config.gmail_mode == "real":
        store = await store_for(conn)
        await conn.commit()
        if isinstance(store, MemoryStore) and store.empty:
            raise mail_not_loaded()
    now = clock.now()
    # Runs first: a demo run finishes when it is read, and its Gmail change must be in the snapshot.
    runs = await list_runs(conn, active_only=True, config=config, now=now, gmail=gmail)
    await conn.commit()
    view = await load_view(request, conn, config)
    if view is None:
        return empty_inbox()
    organize = await organize_details(request, gmail, view.headers)
    return s.Inbox(
        synced_at=view.synced_at,
        complete=view.complete,
        labels=labels_view(view.labels, view.settings),
        sections=[section_view(sec) for sec in view.sections],
        threads=_summaries(view.headers, view, organize, use_marker=True),
        active_runs=[run_summary(r) for r in runs],
    )


async def build_patch(
    request: Request,
    conn: AsyncConnection[Any],
    config: Config,
    *,
    changed: Sequence[ThreadHeader] = (),
    removed: Sequence[str] = (),
) -> s.InboxPatch:
    """Labels and sections replace the client's lists; ``changed`` threads are upserts; ``removed`` are dropped.

    A changed thread that is no longer in the inbox moves to ``removed_thread_ids``. Summaries in a patch
    carry no ``organize_text`` (it is never stored or sent in write answers).
    """
    view = await load_view(request, conn, config)
    gone = list(dict.fromkeys(removed))
    still = [h for h in changed if INBOX in h.label_ids]
    gone += [h.id for h in changed if INBOX not in h.label_ids and h.id not in gone]
    if view is None:
        return s.InboxPatch(labels=[], sections=[], threads={}, removed_thread_ids=gone)
    return s.InboxPatch(
        labels=labels_view(view.labels, view.settings),
        sections=[section_view(sec) for sec in view.sections],
        threads=_summaries(still, view, {}, use_marker=False),
        removed_thread_ids=gone,
    )
