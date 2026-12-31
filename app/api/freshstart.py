"""Routes: Fresh Start (suggesting labels for unlabelled email). Who reads the mail is ``app.ai.who``'s to say.

These routes do not use the shared request connection: a step or an approval waits for Gmail or the model for many
seconds, and no database connection may be open meanwhile. ``_db`` opens one for each short transaction instead.
"""

from __future__ import annotations

import asyncio
import logging
from collections.abc import AsyncIterator, Awaitable, Callable, Sequence
from contextlib import AbstractAsyncContextManager, asynccontextmanager, nullcontext
from typing import Annotated, Any, cast
from uuid import UUID, uuid4

from fastapi import Query, Request, Response
from psycopg import AsyncConnection

from app.ai.local import LocalProvider
from app.ai.who import Answerer, who_answers
from app.api import schemas as s
from app.api.common import (
    Cfg,
    Gm,
    IdemKey,
    ShortConnection,
    answer,
    gmail_guard,
    gmail_of,
    gmail_state,
    idempotent,
    session_router,
    stored,
)
from app.api.gmailops import failure_text
from app.api.labelcache import refresh_label_cache
from app.core import alerts, clock
from app.core.config import Config
from app.core.errors import ApiError
from app.core.idempotency import StoredResponse
from app.core.stores import get_classification_rules, get_grouping_settings
from app.domain.classify import classify_label_names
from app.fresh_start import store
from app.fresh_start.engine import MAX_PER_RUN, Worker, read_excerpt, step
from app.fresh_start.labels import PRESETS, match_presets, run_labels, unknown_presets
from app.fresh_start.review import Decisions, UnknownProposal, approve, reject, undo
from app.fresh_start.store import Conn, Db, Limits, RunActive
from app.gmail.base import GmailClient, GmailError, GmailLabel, GmailNotFound
from app.gmail.sync import mailbox_address, write_through

logger = logging.getLogger("winnowbox.fresh_start")
router = session_router()

COUNT_SECONDS = 6.0
CHANGED = "Who answers has changed since this page was loaded, so nothing was sent. Look again."

# ---------------------------------------------------------------- what the routes need


def _db(request: Request) -> Db:
    """Opens short connections of the signed-in person."""
    user_id: UUID = request.state.user.id
    pool = request.app.state.pool

    def connect() -> AbstractAsyncContextManager[Conn]:
        connection: AbstractAsyncContextManager[Conn] = pool.connection(user_id)
        return connection

    return connect


@asynccontextmanager
async def _short(request: Request) -> AsyncIterator[AsyncConnection[Any]]:
    short = ShortConnection(_db(request), request.state.user.id)
    try:
        yield cast(AsyncConnection[Any], short)
    finally:
        await short.rollback()


async def _once(request: Request, key: UUID | None, handler: Callable[[], Awaitable[StoredResponse]]) -> Response:
    async with _short(request) as conn:
        return await idempotent(request, conn, key, handler)


def _deployed(request: Request) -> Config:
    """The deployment's settings: the model and the limits are the same for everybody. A person's own config
    (``get_config``) has no secrets in it."""
    config: Config = request.app.state.config
    return config


def _limits(request: Request, who: Answerer) -> Limits:
    """These two limits are for the built-in sorter. On a person's own AI account nothing of Winnowbox's is counted,
    the hosted AI has its money limits instead (``app/ai/hosted.py``), and the owner has none."""
    config = _deployed(request)
    counted = not (who.own or who.hosted or request.state.user.is_owner)
    return Limits(config.fresh_start_demo_limit, config.fresh_start_daily_limit, counted=counted)


# ---------------------------------------------------------------- views


def _run_view(row: store.Row) -> s.FreshStartRun:
    phase, reason = row["phase"], row["pause_reason"]
    return s.FreshStartRun.model_validate(row | {"status": "paused" if reason else phase})


async def _run_or_404(db: Db, run_id: UUID) -> store.Row:
    row = await store.get_run(db, run_id)
    if row is None:
        raise ApiError(404, "not_found", "No such run. Fresh Start runs are deleted 30 days after they start.")
    return row


async def _label_names(gmail: GmailClient | None) -> set[str]:
    """The mailbox's label names, for "New label" or "Your label". Without an answer, every label looks new."""
    if gmail is None:
        return set()
    try:
        async with asyncio.timeout(COUNT_SECONDS):
            return {x.name.casefold() for x in await gmail.list_labels()}
    except (GmailError, TimeoutError) as exc:
        logger.warning("labels not read: %s", type(exc).__name__)
        return set()


async def _look(gmail: GmailClient | None) -> tuple[list[GmailLabel], int | None]:
    """The mailbox's labels, and how many inbox emails have none (``None`` when Gmail does not answer in time)."""
    if gmail is None:
        return [], None
    labels: list[GmailLabel] = []
    try:
        async with asyncio.timeout(COUNT_SECONDS):
            labels = await gmail.list_labels()
            return labels, len(await gmail.list_unlabelled_thread_ids("inbox", MAX_PER_RUN))
    except (GmailError, TimeoutError) as exc:
        logger.warning("mailbox not counted: %s", type(exc).__name__)
        return labels, None


# ---------------------------------------------------------------- routes


@router.get("/fresh-start", operation_id="getFreshStart", tags=["fresh start"], response_model=s.FreshStartOverview)
async def overview(request: Request, config: Cfg) -> Response:
    """What the page needs before a run."""
    db = _db(request)
    state = gmail_state(request, config)
    labels, count = await _look(gmail_of(request) if state in ("demo", "connected") else None)
    async with db() as conn:
        own = classify_label_names(labels, await get_grouping_settings(conn))
    matched = match_presets(own)
    who = await who_answers(request, "fresh_start")
    provider, limits, used = who.provider, _limits(request, who), await store.used_emails(db)
    latest = await store.latest_run(db)
    return answer(
        s.FreshStartOverview(
            mailbox="sample" if state == "demo" else "gmail" if state == "connected" else "not_connected",
            unlabelled_count=count,
            ai_available=provider.available,
            own_ai=who.own,
            local_ai=isinstance(provider, LocalProvider),
            hosted_ai=who.hosted,
            limited=limits.counted,
            provider=s.FreshStartProvider(
                id=who.label, name=provider.name, model=provider.model, passes_on=who.passes_on
            ),
            demo=s.FreshStartDemo(limit=limits.demo, used=used, remaining=max(0, limits.demo - used)),
            max_per_run=MAX_PER_RUN,
            presets=[
                s.PresetLabel(
                    key=p.key,
                    name=p.name,
                    description=p.description,
                    default_on=p.default_on,
                    existing_label=matched.get(p.key),
                )
                for p in PRESETS
            ],
            existing_labels=own,
            latest_run=_run_view(latest) if latest else None,
            expired_run=latest is None and await store.run_expired(db),
        )
    )


@router.post(
    "/fresh-start/runs",
    operation_id="startFreshStart",
    tags=["fresh start"],
    status_code=201,
    response_model=s.FreshStartRun,
)
async def start(request: Request, body: s.FreshStartRunRequest, gmail: Gm, key: IdemKey = None) -> Response:
    """Make a run. Its labels are fixed now: the person's own, then the presets switched on."""
    db = _db(request)

    async def handler() -> StoredResponse:
        who = await who_answers(request, "fresh_start")
        if body.ai is not None and body.ai != who.label:
            raise ApiError(422, "action_not_allowed_here", CHANGED)
        if unknown_presets(body.presets):
            raise ApiError(422, "validation_error", "Unknown preset label")
        with gmail_guard(request):
            labels = await gmail.list_labels()
        async with db() as conn:
            settings = await get_grouping_settings(conn)
            rules = await get_classification_rules(conn)
        said = {c.label: c.description for c in rules.categories}
        offered = run_labels(labels, settings, body.presets, said)
        if not offered:
            raise ApiError(422, "validation_error", "Switch on at least one label")
        header_label = None
        if body.newsletters_by_header:  # their own newsletter label, or the preset when it is switched on
            own = match_presets(classify_label_names(labels, settings)).get("newsletters")
            name = own or next(p.name for p in PRESETS if p.key == "newsletters")
            header_label = next((x.name for x in offered if x.name == name), None)
        try:
            run_id = await store.create_run(
                db,
                requested=body.limit,
                scope=body.scope,
                depth=body.depth,
                labels=offered,
                now=clock.now(),
                header_label=header_label,
                ai=who.label if who.provider.available else None,
            )
        except RunActive:
            raise ApiError(409, "run_active", "Finish or stop the run you have first") from None
        return stored(_run_view(await _run_or_404(db, run_id)), 201)

    return await _once(request, key, handler)


@router.get(
    "/fresh-start/runs/{id}", operation_id="getFreshStartRun", tags=["fresh start"], response_model=s.FreshStartRun
)
async def get_run(id: UUID, request: Request) -> Response:
    return answer(_run_view(await _run_or_404(_db(request), id)))


@router.post(
    "/fresh-start/runs/{id}/step",
    operation_id="stepFreshStart",
    tags=["fresh start"],
    response_model=s.FreshStartRun,
)
async def step_run(id: UUID, request: Request, gmail: Gm, key: IdemKey = None) -> Response:
    """Do the next part of the run, about 20 seconds at most."""
    db = _db(request)

    async def handler() -> StoredResponse:
        run = await _run_or_404(db, id)
        who = await who_answers(request, "fresh_start")

        async def check() -> str | None:
            async with db() as conn:
                now = await who_answers(request, "fresh_start", conn)
            if not now.provider.available:
                return "not_configured"
            # A run with nothing stored was never on anybody's own account.
            same = now.label == run["ai"] if run["ai"] is not None else not (now.own or now.hosted)
            return None if same and now.label == who.label else "ai_changed"

        if isinstance(who.provider, LocalProvider):  # the page reads this run itself (app/api/local_ai.py)
            raise ApiError(409, "ai_unavailable", "This run is read by your computer. Reload the page and continue.")
        worker = Worker(db, gmail, who.provider, _limits(request, who), clock.now(), check)
        places = request.app.state.ai.places
        with gmail_guard(request), places.one(request.state.user.id) if who.own else nullcontext():
            await step(worker, id)
        view = _run_view(await _run_or_404(db, id))
        if worker.limits.counted:
            await alerts.daily_limit(
                request.app.state.pool,
                cap=worker.limits.daily,
                now=worker.now,
                refused=view.pause_reason == "daily_limit",
            )
        return stored(view)

    return await _once(request, key, handler)


@router.post(
    "/fresh-start/runs/{id}/confirm-ai",
    operation_id="confirmFreshStartAi",
    tags=["fresh start"],
    response_model=s.FreshStartRun,
)
async def confirm_ai(id: UUID, request: Request, body: s.FreshStartAiConfirm, key: IdemKey = None) -> Response:
    """The person saw who answers now, by name, and lets the rest of this run go there."""
    db = _db(request)

    async def handler() -> StoredResponse:
        await _run_or_404(db, id)
        who = await who_answers(request, "fresh_start")
        if body.ai != who.label or not who.provider.available:
            raise ApiError(422, "action_not_allowed_here", CHANGED)
        await store.confirm_ai(db, id, who.label)
        return stored(_run_view(await _run_or_404(db, id)))

    return await _once(request, key, handler)


@router.post(
    "/fresh-start/runs/{id}/cancel",
    operation_id="cancelFreshStart",
    tags=["fresh start"],
    response_model=s.FreshStartRun,
)
async def cancel(id: UUID, request: Request, key: IdemKey = None) -> Response:
    db = _db(request)

    async def handler() -> StoredResponse:
        await _run_or_404(db, id)
        await store.cancel_run(db, id, now=clock.now())
        return stored(_run_view(await _run_or_404(db, id)))

    return await _once(request, key, handler)


@router.get(
    "/fresh-start/runs/{id}/proposals",
    operation_id="listFreshStartProposals",
    tags=["fresh start"],
    response_model=s.ProposalPage,
)
async def proposals(
    id: UUID,
    request: Request,
    status: s.ProposalStatus | None = None,
    label: Annotated[str | None, Query(max_length=225)] = None,
    cursor: Annotated[str | None, Query(max_length=200)] = None,
) -> Response:
    db = _db(request)
    await _run_or_404(db, id)
    try:
        rows, next_cursor = await store.list_proposals(db, id, status=status, label=label, cursor=cursor)
    except store.BadCursor:
        raise ApiError(422, "validation_error", "Unknown cursor") from None
    groups = await store.proposal_groups(db, id)
    bands = await store.proposal_bands(db, id)
    names = await _label_names(gmail_of(request))

    def is_new(name: str | None) -> bool:
        return name is not None and name.casefold() not in names

    return answer(
        s.ProposalPage(
            items=[
                s.Proposal(
                    id=r["id"],
                    thread_id=r["thread_id"],
                    sender=r["sender"],
                    subject=r["subject"],
                    date=r["sent_at"],
                    label=r["label"],
                    is_new_label=is_new(r["label"]),
                    confidence=r["confidence"],
                    read="bodies" if r["pass2_done"] else "headers",
                    status={"applying": "proposed", "undoing": "applied"}.get(r["status"], r["status"]),
                    suspicious=r["suspicious"],
                    sender_key=r["sender_key"],
                    by_header=r["by_header"],
                    learned=r["learned"],
                )
                for r in rows
            ],
            next_cursor=next_cursor,
            groups=[s.ProposalGroup.model_validate(g | {"is_new_label": is_new(g["label"])}) for g in groups],
            bands=s.ProposalBands.model_validate(bands),
        )
    )


@router.get(
    "/fresh-start/runs/{id}/proposals/{proposal_id}/text",
    operation_id="readFreshStartText",
    tags=["fresh start"],
    response_model=s.ProposalText,
)
async def proposal_text(id: UUID, proposal_id: UUID, request: Request, gmail: Gm) -> Response:
    """The excerpt pass 2 sent to the model, read from the mailbox again: the text of email is never stored."""
    db = _db(request)
    await _run_or_404(db, id)
    row = (await store.get_emails(db, id, [proposal_id])).get(proposal_id)
    if row is None or not row["pass2_done"]:
        raise ApiError(404, "not_found", "No text was read for this suggestion")
    with gmail_guard(request):
        try:
            text = await read_excerpt(gmail, row["message_id"])
        except GmailNotFound:
            raise ApiError(404, "not_found", "That email is no longer in the mailbox") from None
    return answer(s.ProposalText(text=text), headers={"Cache-Control": "no-store"})


async def _approve(
    request: Request,
    config: Config,
    gmail: GmailClient,
    run_id: UUID,
    items: Sequence[tuple[UUID, str | None]],
    *,
    checked: set[UUID],
    archive: bool,
    approval_id: UUID,
) -> Decisions:
    """Every approval goes through here: ``checked`` is the only way a flagged email gets in."""
    db = _db(request)
    if not await store.start_approval(db, run_id, approval_id):
        raise ApiError(422, "validation_error", "That approval belongs to another run")
    async with db() as conn:
        settings = await get_grouping_settings(conn)
    with gmail_guard(request):
        done = await approve(
            db,
            gmail,
            run_id,
            items,
            settings,
            lambda exc: failure_text(request, exc),
            checked=checked,
            approval_id=approval_id,
            archive=archive,
        )
    await _refresh_inbox(db, gmail, config, done)
    return done


@router.post(
    "/fresh-start/runs/{id}/decide",
    operation_id="decideFreshStart",
    tags=["fresh start"],
    response_model=s.DecideResult,
)
async def decide(
    id: UUID, request: Request, body: s.DecideRequest, config: Cfg, gmail: Gm, key: IdemKey = None
) -> Response:
    """Approve (adds the label in the mailbox, and archives when asked) or reject."""
    db = _db(request)

    async def handler() -> StoredResponse:
        ids = [x.proposal_id for x in body.items]
        if len(set(ids)) != len(ids):
            raise ApiError(422, "validation_error", "The same suggestion is in the list twice")
        await _run_or_404(db, id)
        try:
            if body.decision == "reject":
                done = await reject(db, id, ids)
            else:
                done = await _approve(
                    request,
                    config,
                    gmail,
                    id,
                    [(x.proposal_id, x.label) for x in body.items],
                    checked={x.proposal_id for x in body.items if x.checked},
                    archive=body.archive,
                    approval_id=body.approval_id or uuid4(),
                )
        except UnknownProposal:
            raise ApiError(404, "not_found", "No such suggestion in this run") from None
        return stored(_decided(ids, done))

    return await _once(request, key, handler)


@router.post(
    "/fresh-start/runs/{id}/sender",
    operation_id="decideFreshStartSender",
    tags=["fresh start"],
    response_model=s.DecideResult,
)
async def decide_sender(
    id: UUID, request: Request, body: s.SenderDecideRequest, config: Cfg, gmail: Gm, key: IdemKey = None
) -> Response:
    """One label for everything waiting from the sender of one suggestion. Flagged emails are always left out."""
    db = _db(request)

    async def handler() -> StoredResponse:
        await _run_or_404(db, id)
        found = await store.sender_emails(db, id, body.proposal_id, limit=100)
        if found is None:
            raise ApiError(404, "not_found", "No such suggestion in this run")
        ids, remaining, left_out = found
        done = Decisions()
        if ids:
            done = await _approve(
                request,
                config,
                gmail,
                id,
                [(i, body.label) for i in ids],
                checked=set(),  # never: a flagged email is checked one at a time
                archive=body.archive,
                approval_id=body.approval_id or uuid4(),
            )
        return stored(_decided(ids, done) | {"remaining": remaining, "left_out": left_out})

    return await _once(request, key, handler)


@router.get(
    "/fresh-start/runs/{id}/approvals",
    operation_id="listFreshStartApprovals",
    tags=["fresh start"],
    response_model=s.ApprovalList,
)
async def approvals(id: UUID, request: Request) -> Response:
    db = _db(request)
    await _run_or_404(db, id)
    return answer(s.ApprovalList(items=[s.Approval.model_validate(r) for r in await store.list_approvals(db, id)]))


@router.post(
    "/fresh-start/runs/{id}/approvals/{approval_id}/undo",
    operation_id="undoFreshStartApproval",
    tags=["fresh start"],
    response_model=s.UndoResult,
)
async def undo_approval(
    id: UUID, approval_id: UUID, request: Request, config: Cfg, gmail: Gm, key: IdemKey = None
) -> Response:
    """Take back what one approval changed, up to 100 emails a request."""
    db = _db(request)

    async def handler() -> StoredResponse:
        await _run_or_404(db, id)
        if not await store.has_approval(db, id, approval_id):
            raise ApiError(404, "not_found", "No such approval in this run")
        with gmail_guard(request):
            done, remaining = await undo(db, gmail, id, approval_id, lambda exc: failure_text(request, exc))
        await _refresh_inbox(db, gmail, config, done)
        return stored({"results": _results(list(done.results), done), "remaining": remaining})

    return await _once(request, key, handler)


def _results(ids: Sequence[UUID], done: Decisions) -> list[dict[str, Any]]:
    results = []
    for i in ids:
        d = done.results[i]
        said = {k: v for k, v in (("error", d.error), ("note", d.note)) if v}
        results.append({"proposal_id": str(i), "status": d.status} | said)
    return results


def _decided(ids: Sequence[UUID], done: Decisions) -> dict[str, Any]:
    return {
        "results": _results(ids, done),
        "created_labels": done.created,
        "reproposed": done.reproposed,
        "remaining": 0,
        "left_out": 0,
    }


async def _refresh_inbox(db: Db, gmail: GmailClient, config: Config, done: Decisions) -> None:
    """Show the new labels in the Everyday inbox (real Gmail only: it reads a cache). The change was made, so a
    problem here is only logged; the next sync repairs the cache."""
    if config.gmail_mode == "demo":
        return
    try:
        owner = await mailbox_address(gmail)
        async with db() as conn:
            for thread in done.threads:
                await write_through(conn, thread, mode=config.gmail_mode, now=clock.now(), owner_address=owner)
        if done.created:
            async with db() as conn:
                await refresh_label_cache(conn, gmail, config)
    except Exception as exc:
        logger.warning("inbox cache not refreshed: %s", type(exc).__name__)
