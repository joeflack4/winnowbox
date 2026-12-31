"""Routes: open a thread, change labels, move, confirm, archive, trash, reply, forward. Owner: WP5.

Every change is made in Gmail first and reported only as Gmail confirms it. Per-thread results make
partial failure visible. Gmail calls never run inside an open database transaction.
"""

from __future__ import annotations

import asyncio
import logging
from typing import Any

from fastapi import Request, Response

from app.api import schemas as s
from app.api.common import (
    Cfg,
    Conn,
    Gm,
    IdemKey,
    LoadedGm,
    answer,
    gmail_guard,
    idempotent,
    release,
    session_router,
    stored,
)
from app.api.gmailops import NOT_DONE, Changes, Outcome, failure_text, run_budgeted, safe_modify
from app.api.images import allowed_senders, read_message
from app.api.inboxdata import build_patch
from app.api.labelcache import refresh_label_cache
from app.api.send import send_message
from app.api.views import posting_view, summary
from app.core.errors import ApiError
from app.core.idempotency import StoredResponse
from app.core.stores import get_grouping_settings
from app.domain.confirm import plan_confirm
from app.domain.grouping import move_labels, to_label_view
from app.domain.jobs import newest_known_postings
from app.domain.mime import default_reply_recipients, reply_subject
from app.domain.models import GmailLabel, GroupingSettings, header_from_thread
from app.domain.organize import organize_info
from app.gmail.base import INBOX, GmailClient, GmailError, GmailNotFound, LabelExists
from app.gmail.headerstore import store_for
from app.gmail.sync import mailbox_address

logger = logging.getLogger("winnowbox.threads")

router = session_router()


def _unique(ids: list[str]) -> list[str]:
    return list(dict.fromkeys(ids))


# ---------------------------------------------------------------- open a thread


@router.get("/threads/{id}", operation_id="getThread", tags=["threads"], response_model=s.ThreadDetail)
async def get_thread(id: str, request: Request, conn: Conn, gmail: Gm) -> Response:
    """Open a thread. Message text is read from Gmail now and never stored."""
    settings = await get_grouping_settings(conn)
    senders = await allowed_senders(conn)
    await release(conn)
    thread = await gmail.get_thread(id, full=True)
    labels = await gmail.list_labels()
    owner = await mailbox_address(gmail)
    info = organize_info(thread)
    base = summary(
        header_from_thread(thread, owner_address=owner), labels, settings, stage=info.stage, organize_text=info.text
    )
    to, cc = default_reply_recipients(thread, owner)
    messages = []
    for m in thread.messages:
        body, formatted, skipped = await read_message(request, m, senders)
        messages.append(
            s.ThreadMessage(
                id=m.id,
                from_=m.from_,
                to=list(m.to),
                cc=list(m.cc),
                date=m.date,
                from_owner=m.sent_by_owner,
                text=body.text,
                quoted_text=body.quoted_text,
                attachments=[s.Attachment(name=a.name, mime_type=a.mime_type, size=a.size) for a in m.attachments],
                formatted=formatted,
                formatted_skipped=skipped,
            )
        )
    postings = newest_known_postings(thread)
    detail = s.ThreadDetail(
        **base.model_dump(),
        messages=messages,
        reply_defaults=s.ReplyDefaults(to=to, cc=cc, subject=reply_subject(thread.subject)),
        known_postings=None if postings is None else [posting_view(p) for p in postings],
    )
    return answer(detail)


# ---------------------------------------------------------------- shared steps


async def _context(conn: Any, gmail: GmailClient, request: Request) -> tuple[list[GmailLabel], GroupingSettings]:
    """Settings from the database, then Gmail's current labels. No transaction stays open."""
    settings = await get_grouping_settings(conn)
    await release(conn)
    with gmail_guard(request):
        labels = await gmail.list_labels()
    return labels, settings


async def _finish(request: Request, conn: Any, config: Any, changes: Changes, *, order: list[str]) -> StoredResponse:
    """Results in request order, plus the patch."""
    by_id = {r.thread_id: r for r in changes.results}
    results = [by_id[t] for t in order if t in by_id]
    patch = await build_patch(request, conn, config, changed=changes.changed, removed=changes.removed)
    return stored(s.ThreadChanges(results=results, inbox_patch=patch))


def _label_error(by_id: dict[str, GmailLabel], ids: list[str], settings: GroupingSettings) -> None:
    for label_id in ids:
        label = by_id.get(label_id)
        if label is None or label.type != "user":
            raise ApiError(422, "validation_error", "Choose labels that exist; system labels cannot be changed here")


# ---------------------------------------------------------------- labels and move


@router.post("/threads/labels", operation_id="changeThreadLabels", tags=["threads"], response_model=s.ThreadChanges)
async def change_labels(
    request: Request, body: s.ChangeLabelsRequest, conn: Conn, config: Cfg, gmail: LoadedGm, key: IdemKey = None
) -> Response:
    """Add and remove labels on threads. AI labels cannot be added by hand; removing one is allowed."""

    async def handler() -> StoredResponse:
        labels, settings = await _context(conn, gmail, request)
        by_id = {lb.id: lb for lb in labels}
        add, remove = _unique(body.add), _unique(body.remove)
        if not add and not remove:
            raise ApiError(422, "validation_error", "Choose a label to add or remove")
        if set(add) & set(remove):
            raise ApiError(422, "validation_error", "A label cannot be added and removed at once")
        _label_error(by_id, add + remove, settings)
        if any(by_id[a].name.startswith(settings.ai_prefix) for a in add):
            raise ApiError(422, "label_reserved", "AI labels are added only by the classifier")
        order = _unique(body.thread_ids)
        outcomes = await run_budgeted(order, lambda t: safe_modify(request, gmail, t, add, remove))
        changes = Changes(request, conn, config, gmail, labels, settings)
        await changes.settle_all(order, outcomes)
        return await _finish(request, conn, config, changes, order=order)

    return await idempotent(request, conn, key, handler)


@router.post("/threads/move", operation_id="moveThreads", tags=["threads"], response_model=s.ThreadChanges)
async def move_threads(
    request: Request, body: s.MoveRequest, conn: Conn, config: Cfg, gmail: LoadedGm, key: IdemKey = None
) -> Response:
    """Replace each thread's groupable labels with one label (or with none: ``label_id`` null is Uncategorized)."""

    async def handler() -> StoredResponse:
        labels, settings = await _context(conn, gmail, request)
        target = None if body.label_id is None else next((lb for lb in labels if lb.id == body.label_id), None)
        if body.label_id is not None:
            if target is None or target.type != "user":
                raise ApiError(422, "validation_error", "Choose a label that exists")
            is_ai, _, groupable = to_label_view(target, settings)
            if is_ai or target.name.startswith(settings.ai_prefix):
                raise ApiError(422, "label_reserved", "AI labels are added only by the classifier")
            if not groupable:
                raise ApiError(422, "validation_error", "That label is not a group")
        order = _unique(body.thread_ids)

        async def one(thread_id: str) -> Outcome:
            try:
                header = header_from_thread(await gmail.get_thread(thread_id, full=False))
            except GmailError as exc:
                return Outcome(thread_id, error=failure_text(request, exc))
            add, remove = move_labels(header, None if target is None else target.id, labels, settings)
            return await safe_modify(request, gmail, thread_id, add, remove)

        outcomes = await run_budgeted(order, one)
        changes = Changes(request, conn, config, gmail, labels, settings)
        await changes.settle_all(order, outcomes)
        return await _finish(request, conn, config, changes, order=order)

    return await idempotent(request, conn, key, handler)


# ---------------------------------------------------------------- confirm


@router.post("/threads/confirm", operation_id="confirmClassification", tags=["threads"], response_model=s.ThreadChanges)
async def confirm(
    request: Request, body: s.ConfirmRequest, conn: Conn, config: Cfg, gmail: LoadedGm, key: IdemKey = None
) -> Response:
    """Confirm AI labels: add the base label and remove only that AI label, in one Gmail call per thread."""

    async def handler() -> StoredResponse:
        labels, settings = await _context(conn, gmail, request)
        state: list[GmailLabel] = list(labels)  # grows when the base label is created
        lock = asyncio.Lock()
        created = False

        async def ensure_base(name: str) -> GmailLabel:
            nonlocal created, state
            async with lock:
                folded = name.casefold()
                found = next((lb for lb in state if lb.type == "user" and lb.name.casefold() == folded), None)
                if found is not None:
                    return found
                try:
                    found = await gmail.create_label(name)
                except LabelExists:  # made by someone else a moment ago: read again
                    state = list(await gmail.list_labels())
                    found = next((lb for lb in state if lb.type == "user" and lb.name.casefold() == folded), None)
                    if found is None:
                        raise
                else:
                    state.append(found)
                    created = True
                return found

        pairs = list(dict.fromkeys((i.thread_id, i.ai_label_id) for i in body.items))

        async def one(pair: tuple[str, str]) -> Outcome:
            thread_id, ai_id = pair
            ai = next((lb for lb in state if lb.id == ai_id), None)
            if ai is None or ai.type != "user":  # the AI label was deleted meanwhile
                return Outcome(thread_id, status="not_applicable", changed_unread=True)
            if not ai.name.startswith(settings.ai_prefix):
                return Outcome(thread_id, error="That is not an AI label")
            try:
                thread = await gmail.get_thread(thread_id, full=False)
                header = header_from_thread(thread)
                if INBOX not in header.label_ids:
                    return Outcome(thread_id, thread=thread, status="not_applicable")
                plan = plan_confirm(header, ai, state, settings)
                if plan.outcome != "modify":
                    return Outcome(thread_id, thread=thread, status=plan.outcome)
                add = [x for x in plan.add if x is not None]
                if plan.create_base:
                    add = [(await ensure_base(plan.base_name)).id]
            except GmailNotFound:
                return Outcome(thread_id, error="Gmail no longer has that thread")
            except GmailError as exc:
                return Outcome(thread_id, error=failure_text(request, exc))
            return await safe_modify(request, gmail, thread_id, add, list(plan.remove))

        outcomes = await run_budgeted(pairs, one)
        if created:
            await refresh_label_cache(conn, gmail, config)
        changes = Changes(request, conn, config, gmail, state, settings)
        await changes.settle_all([p[0] for p in pairs], outcomes)
        # settle() adds exactly one result per outcome, so results are one per pair in request order.
        patch = await build_patch(request, conn, config, changed=changes.changed, removed=changes.removed)
        return stored(s.ThreadChanges(results=changes.results, inbox_patch=patch))

    return await idempotent(request, conn, key, handler)


# ---------------------------------------------------------------- archive and trash


@router.post("/threads/archive", operation_id="archiveThreads", tags=["threads"], response_model=s.ThreadChanges)
async def archive(
    request: Request, body: s.ThreadIdsRequest, conn: Conn, config: Cfg, gmail: LoadedGm, key: IdemKey = None
) -> Response:
    """Take threads out of the inbox (Gmail's archive)."""

    async def handler() -> StoredResponse:
        labels, settings = await _context(conn, gmail, request)
        order = _unique(body.thread_ids)
        outcomes = await run_budgeted(order, lambda t: safe_modify(request, gmail, t, [], [INBOX]))
        changes = Changes(request, conn, config, gmail, labels, settings)
        await changes.settle_all(order, outcomes)
        return await _finish(request, conn, config, changes, order=order)

    return await idempotent(request, conn, key, handler)


@router.post("/threads/trash", operation_id="trashThreads", tags=["threads"], response_model=s.ThreadChanges)
async def trash(
    request: Request, body: s.ThreadIdsRequest, conn: Conn, config: Cfg, gmail: LoadedGm, key: IdemKey = None
) -> Response:
    """Move threads to Gmail's Trash. Never deletes permanently."""

    async def handler() -> StoredResponse:
        labels, settings = await _context(conn, gmail, request)
        order = _unique(body.thread_ids)

        async def one(thread_id: str) -> Outcome:
            try:
                await gmail.trash_thread(thread_id)
            except GmailError as exc:
                return Outcome(thread_id, error=failure_text(request, exc))
            return Outcome(thread_id)

        outcomes = await run_budgeted(order, one)
        changes = Changes(request, conn, config, gmail, labels, settings)
        trashed: list[str] = []
        for thread_id, outcome in zip(order, outcomes, strict=True):
            if outcome is None:
                changes.fail(thread_id, NOT_DONE)
            elif outcome.error is not None:
                changes.fail(outcome.thread_id, outcome.error)
            else:  # Gmail answered the trash call: that is the confirmation (no costly re-read per thread)
                trashed.append(thread_id)
                changes.removed.append(thread_id)
                changes.skip(thread_id, "ok")
        if trashed and config.gmail_mode == "real":
            await (await store_for(conn)).drop(trashed)
            await conn.commit()
        return await _finish(request, conn, config, changes, order=order)

    return await idempotent(request, conn, key, handler)


# ---------------------------------------------------------------- reply and forward


@router.post("/threads/{id}/reply", operation_id="replyToThread", tags=["threads"], response_model=s.SendResult)
async def reply(
    id: str,
    request: Request,
    body: s.ReplyRequest,
    conn: Conn,
    config: Cfg,
    gmail: Gm,
    key: IdemKey = None,
) -> Response:
    """Reply in the thread, as plain text, with threading headers set from the replied-to message."""

    async def handler() -> StoredResponse:
        return await send_message(
            request, conn, config, gmail, kind="reply", thread_id=id, message_id=body.in_reply_to_message_id,
            to=list(body.to), cc=list(body.cc), text=body.text,
        )  # fmt: skip

    return await idempotent(request, conn, key, handler)


@router.post("/threads/{id}/forward", operation_id="forwardThread", tags=["threads"], response_model=s.SendResult)
async def forward(
    id: str,
    request: Request,
    body: s.ForwardRequest,
    conn: Conn,
    config: Cfg,
    gmail: Gm,
    key: IdemKey = None,
) -> Response:
    """Forward one message of the thread as new plain text. Attachments are not carried over."""

    async def handler() -> StoredResponse:
        return await send_message(
            request, conn, config, gmail, kind="forward", thread_id=id, message_id=body.message_id,
            to=list(body.to), cc=list(body.cc), text=body.text,
        )  # fmt: skip

    return await idempotent(request, conn, key, handler)
