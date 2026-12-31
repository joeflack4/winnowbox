"""Starting runs from a click: re-checking the request on the server, then ``start_runs``.

The browser's word is never enough. Every request is checked again here: the section exists and holds
each thread, the action is allowed in that section (``resolve_actions`` and ``is_action_allowed``), and
each thread is read from Gmail and is really in the inbox.
"""

from __future__ import annotations

import asyncio
import logging
import time
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from functools import partial
from typing import Any

from fastapi import Request

from app import skill_library
from app.ai.local import LocalProvider
from app.api import schemas as s
from app.api.common import gmail_guard, own_connection, release, require_loaded, runner_of, stored
from app.api.gmailops import Changes, Outcome, failure_text, run_limited, safe_modify
from app.api.images import off_loop
from app.api.inboxdata import InboxView, build_patch, load_view
from app.api.local_skill import EMAILS_PER_JOB
from app.api.skill_runs import model_runner, place_for, run_now, too_slow
from app.api.views import run_view
from app.core import clock
from app.core.config import Config
from app.core.errors import ApiError
from app.core.idempotency import StoredResponse
from app.core.stores import get_classification_rules, list_actions, list_pipeline_steps
from app.domain.actions import emails_per_call, is_action_allowed, resolve_actions
from app.domain.classify import SKIP_CLASSIFY_LABELS, classify_label_names, partition_for_classify
from app.domain.jobs import clean_job_names, newest_known_postings, validate_job_request
from app.domain.models import (
    ActionDef,
    ClassificationRules,
    JobArgs,
    Section,
    ThreadHeader,
    address_key,
)
from app.domain.text import last_message_text, message_text, thread_text
from app.fresh_start.detect import gives_instructions
from app.gmail.base import (
    INBOX,
    GmailAuthError,
    GmailClient,
    GmailError,
    GmailMessage,
    GmailNotFound,
    GmailThread,
)
from app.runner.base import JobThread, SkillRunner
from app.runner.jobspec import library_text, may_run_library
from app.runner.model import MODEL_MIN_SECONDS, ModelRunner
from app.runner.service import start_runs
from app.runner.store import fetch_run

logger = logging.getLogger("winnowbox.runflow")

#: Handlers that have their own routes, or live in the top bar: ``POST /actions/{id}/run`` refuses them.
OWN_ROUTE_HANDLERS = frozenset({"archive", "trash", "reply", "forward", "confirm_classification", "classify_all"})
FIT_ANALYSIS_STEP = "fit_analysis"

#: One classify request does at most this much work, so it fits Cloud Run's 60-second limit: it stops
#: reading after this many seconds or this many threads, starts runs for what it read, and answers with
#: ``remaining``. The browser repeats the request until ``remaining`` is 0.
CLASSIFY_BUDGET_SECONDS = 25.0
CLASSIFY_THREAD_CAP = 150
READ_BATCH = 5
#: A skill action that passes mail text reads at most this many threads' text per request; the rest are
#: sent without text and the session reads them through its Gmail connector (the job spec is capped anyway).
LAST_MESSAGE_TEXT_CAP = 150
FULL_THREAD_TEXT_CAP = 20
#: Organize starts one run per thread (queued, see ``app.runner.dispatch``) and reads each thread first, so
#: one request takes at most this many to fit Cloud Run's 60-second limit.
MAX_ORGANIZE_THREADS = 100
#: A queued library skill reads each email first, so one request takes this many; the browser asks again for the rest.
MAX_LIBRARY_READ = 100
monotonic = time.monotonic  # a module attribute so tests can move time


def _refuse(message: str) -> ApiError:
    return ApiError(422, "action_not_allowed_here", message)


async def read_inbox_threads(
    request: Request, gmail: GmailClient, thread_ids: Sequence[str], *, strict: bool
) -> dict[str, GmailThread]:
    """Full reads, at most 5 at once. A thread that is gone or not in the inbox is refused (strict) or left out."""

    async def one(thread_id: str) -> tuple[str, GmailThread | None]:
        try:
            thread = await gmail.get_thread(thread_id, full=True)
        except GmailNotFound:
            return thread_id, None
        return thread_id, thread if INBOX in thread.label_ids else None

    found: dict[str, GmailThread] = {}
    with gmail_guard(request):
        for thread_id, thread in await run_limited(list(thread_ids), one):
            if thread is not None:
                found[thread_id] = thread
            elif strict:
                raise _refuse("A thread is no longer in your inbox. Sync and try again.")
    return found


def _allowed_in(view: InboxView, action: ActionDef, section: Section) -> bool:
    allowed = {a.id for a in resolve_actions(section, view.actions, view.settings)}
    return action.id in allowed and is_action_allowed(action, section, view.settings)


def check_section(view: InboxView, action: ActionDef, section_key: str, thread_ids: Sequence[str]) -> None:
    """Re-check a run request against the inbox as the server sees it now.

    One thread: it must be in ``section_key`` and the action allowed there. Several (a bulk selection may
    mix sections; ``section_key`` is only the first checked row's): each thread must be in the inbox and
    the action allowed in at least one section it is in. Any thread that fails refuses the whole request.
    """
    if len(thread_ids) == 1:
        section = next((sec for sec in view.sections if sec.key == section_key), None)
        if section is None:
            raise _refuse("That section is not in your inbox")
        if thread_ids[0] not in section.thread_ids:
            raise _refuse("That email is not in this section")
        if not _allowed_in(view, action, section):
            raise _refuse("That action is not available in this section")
        return
    for thread_id in thread_ids:
        mine = [sec for sec in view.sections if thread_id in sec.thread_ids]
        if not mine:
            raise _refuse("An email is no longer in your inbox. Sync and try again.")
        if not any(_allowed_in(view, action, sec) for sec in mine):
            raise _refuse("That action is not available for every selected email")


def _job_args(args: s.JobArgs) -> JobArgs:
    try:
        jobs = clean_job_names(args.jobs)
    except ValueError:
        raise ApiError(422, "job_request_invalid", "Jobs must be names or numbers") from None
    return JobArgs(
        mode=args.mode,
        step=args.step if args.mode == "step" else None,
        jobs=jobs or None,
        threshold=args.threshold,
    )


def _text_for(action: ActionDef, thread: GmailThread) -> str | None:
    if action.input_mode == "full_thread":
        return thread_text(thread)
    if action.input_mode == "last_message":
        return last_message_text(thread)
    return None


def _input(view: InboxView, thread_id: str, text: str | None) -> JobThread:
    header = next(h for h in view.headers if h.id == thread_id)
    return JobThread(id=thread_id, subject=header.subject, last_message_from_owner=header.last_from_owner, text=text)


async def _answer(
    request: Request,
    conn: Any,
    config: Config,
    runs: Sequence[Any],
    archived: Sequence[s.ThreadResult] = (),
    changes: Changes | None = None,
    gone: Sequence[str] = (),
    remaining: int = 0,
    held: Sequence[str] = (),
    unsorted: Sequence[str] = (),
    retry: Sequence[str] = (),
) -> StoredResponse:
    patch = await build_patch(
        request,
        conn,
        config,
        changed=() if changes is None else changes.changed,
        removed=[*(() if changes is None else changes.removed), *gone],
    )
    started = s.RunsStarted(
        runs=[run_view(r) for r in runs],
        archived=list(archived),
        inbox_patch=patch,
        remaining=remaining,
        held_thread_ids=list(held),
        unsorted_thread_ids=list(unsorted),
        retry_thread_ids=list(retry),
    )
    return stored(started, 202)


async def read_last_messages(
    request: Request,
    gmail: GmailClient,
    headers: dict[str, ThreadHeader],
    thread_ids: Sequence[str],
    *,
    deadline: float,
    cap: int,
) -> tuple[dict[str, GmailMessage | None], int]:
    """Read each thread's last message by Gmail's own ID (20 units each instead of 120 for the thread).

    Works in batches of 5 and stops at ``cap`` threads or when ``deadline`` has passed (after at least
    one batch). Returns ``(messages, attempted)``: ``None`` means Gmail no longer has that message.
    Raises on a refused token; other Gmail errors for one thread also give ``None``.
    """
    out: dict[str, GmailMessage | None] = {}
    attempted = 0
    ids = list(thread_ids)[:cap]

    async def one(thread_id: str) -> tuple[str, GmailMessage | None]:
        header = headers.get(thread_id)
        if header is None:
            return thread_id, None
        try:
            message = await gmail.get_message(header.last_message_id)
        except GmailAuthError:
            raise
        except GmailError as exc:
            logger.warning("last message not read: %s", type(exc).__name__)
            return thread_id, None
        return thread_id, message if message.thread_id == thread_id else None

    with gmail_guard(request):
        while attempted < len(ids) and (attempted == 0 or monotonic() < deadline):
            batch = ids[attempted : attempted + READ_BATCH]
            attempted += len(batch)
            for thread_id, message in await run_limited(batch, one):
                out[thread_id] = message
    return out, attempted


def _orders(sender: str, job: JobThread, thread: GmailThread | None) -> str | None:
    """``None`` for ordinary email. Else whose it is, for grouping: the address that gave the orders, or ``""`` (a
    run of its own) when several did. Each message of a conversation is checked by itself, so a long one can't
    push a later one past what is read. A text the server hasn't read can't be checked."""
    if thread is not None:
        by = {
            address_key(m.from_)
            for m in thread.messages
            if gives_instructions(m.from_, m.subject, message_text(m).text)
        }
        if by:
            return by.pop() if len(by) == 1 else ""
    return address_key(sender) if gives_instructions(sender, job.subject, job.text or "") else None


async def _flagged(view: InboxView, inputs: Sequence[JobThread], threads: Mapping[str, GmailThread]) -> dict[str, str]:
    """``thread id -> sender key`` of the emails that seem to give orders to an AI (``_orders``)."""
    senders = {h.id: h.sender for h in view.headers}

    def check() -> dict[str, str]:
        found = {j.id: _orders(senders.get(j.id, ""), j, threads.get(j.id)) for j in inputs}
        return {t: key for t, key in found.items() if key is not None}

    return await off_loop(check)


async def _text_inputs(
    request: Request,
    gmail: GmailClient,
    view: InboxView,
    action: ActionDef,
    ids: list[str],
    threads: dict[str, GmailThread],
) -> list[JobThread]:
    """Thread inputs for a skill action by its input mode. Threads past the read caps get no text."""
    headers = {h.id: h for h in view.headers}
    texts: dict[str, str | None] = {}
    if action.input_mode == "full_thread":
        texts = await off_loop(lambda: {t: thread_text(threads[t]) for t in ids if t in threads})
    elif action.input_mode == "last_message":
        messages, _ = await read_last_messages(
            request, gmail, headers, ids, deadline=monotonic() + CLASSIFY_BUDGET_SECONDS, cap=LAST_MESSAGE_TEXT_CAP
        )
        for thread_id, message in messages.items():
            if message is not None:
                one = GmailThread(thread_id, "", (message,))
                texts[thread_id] = await off_loop(partial(last_message_text, one))
    return [_input(view, t, texts.get(t)) for t in ids]


async def run_action(
    request: Request, conn: Any, config: Config, gmail: GmailClient, action: ActionDef, body: s.RunActionRequest
) -> StoredResponse:
    """``POST /actions/{id}/run``."""
    handler = action.handler
    ids = _checked_ids(action, body)
    view = await load_view(request, conn, config)
    if view is None:
        raise ApiError(502, "gmail_unavailable", "Gmail is not connected")
    check_section(view, action, body.section_key, ids)
    runner = runner_of(request)

    if skill_library.is_library(action.skill):  # first: its listing decides the data, whatever the action says
        return await _run_library(request, conn, config, gmail, runner, view, action, ids)
    if handler == "classify":
        return await _classify(request, conn, config, gmail, view, action, ids)

    args: JobArgs | None = None
    if handler == "apply_to_jobs":
        if len(ids) != 1:
            raise ApiError(422, "job_request_invalid", "Apply to one email at a time")
        if body.args is None:
            raise ApiError(422, "job_request_invalid", "Choose the full pipeline or one step")
        args = _job_args(body.args)
    if handler == "organize_hierarchy" and len(ids) > MAX_ORGANIZE_THREADS:
        raise _refuse(f"Organize works on at most {MAX_ORGANIZE_THREADS} emails at a time")
    per_run = emails_per_call(action)
    one_per_run = handler in ("apply_to_jobs", "organize_hierarchy") or action.skill == "list-job-postings-from-email"
    full_cap = FULL_THREAD_TEXT_CAP if action.input_mode == "full_thread" else len(ids)
    to_read = ids if one_per_run else ids[:full_cap] if action.input_mode == "full_thread" else []
    await release(conn)
    threads = await read_inbox_threads(request, gmail, to_read, strict=True) if to_read else {}

    if handler == "organize_hierarchy":
        from app.domain.organize import organize_info

        if any(organize_info(t).stage == "copy" for t in threads.values()):
            raise _refuse("Already organized: copy the text instead")
    if args is not None:
        known = newest_known_postings(threads[ids[0]])
        decision = validate_job_request(args, known)
        if not decision.allowed:
            raise ApiError(422, "job_request_invalid", decision.message or "That job request is not allowed")
        if args.mode == "step" and args.step != FIT_ANALYSIS_STEP:
            steps = {st.key for st in await list_pipeline_steps(conn)}
            await release(conn)
            if args.step not in steps:
                raise ApiError(422, "job_request_invalid", "Unknown step")

    inputs = await _text_inputs(request, gmail, view, action, ids, threads)
    held: list[str] = []
    runs = await start_runs(
        conn,
        runner,
        kind="skill",
        action=action,
        thread_ids=ids,
        thread_inputs=inputs,
        args=args,
        rules=None,
        config=config,
        now=clock.now(),
        gmail=gmail,
        per_run=per_run,
        # One at a time, every email has a run of its own already.
        flagged=await _flagged(view, inputs, threads) if per_run > 1 else None,
        held=held,
    )
    return await _answer(request, conn, config, runs, held=held)


async def can_run_library(request: Request, config: Config, conn: Any) -> bool:
    """Only a runner that hands the model the job and nothing else can be held to a skill's listing."""
    try:
        runner = await model_runner(request, conn) or runner_of(request)
    except ApiError:
        return False
    return any(may_run_library(runner, config, k.action_skill, 1) for k in skill_library.LIBRARY.values())


def _library_skill(config: Config, runner: SkillRunner, action: ActionDef) -> skill_library.Skill:
    """The action's library skill, if ``runner`` may run it; else the refusal. However many emails were ticked,
    each call holds no more than the listing allows (``emails_per_call``)."""
    skill = skill_library.find(action.skill)
    if skill is None:
        raise _refuse("Winnowbox has no such skill")
    if not may_run_library(runner, config, action.skill, 1):
        raise _refuse("Library skills can't run with your current AI yet")
    return skill


def _checked_ids(action: ActionDef, body: s.RunActionRequest) -> list[str]:
    """Refuses an action this route can't run, before anything is read. The thread ids, without repeats."""
    if action.deleted or action.draft:
        raise _refuse("That action is not available")
    if action.handler in OWN_ROUTE_HANDLERS:
        raise _refuse("That is a built-in action with its own button")
    if action.kind != "skill" or not (action.skill or "").strip():
        raise _refuse("That action has no skill to run")
    if body.args is not None and action.handler != "apply_to_jobs":
        raise ApiError(422, "validation_error", "Only Apply to jobs takes arguments")
    return list(dict.fromkeys(body.thread_ids))


async def run_on_model(
    request: Request,
    config: Config,
    gmail: GmailClient,
    model: ModelRunner,
    action: ActionDef,
    body: s.RunActionRequest,
    *,
    deadline: float,
) -> StoredResponse:
    """A library skill answered now by a model, and not stored. No database connection is held while Gmail or the
    model is waited for, and it all ends by ``deadline`` (``time.monotonic``)."""
    ids = _checked_ids(action, body)
    async with own_connection(request) as conn:
        await require_loaded(conn, config, gmail)
        view = await load_view(request, conn, config)
    if view is None:
        raise ApiError(502, "gmail_unavailable", "Gmail is not connected")
    check_section(view, action, body.section_key, ids)
    skill = _library_skill(config, model, action)
    # One request, one call: ``remaining`` says how many are left, and the browser asks again for those.
    per_call = emails_per_call(action)
    if isinstance(model.provider, LocalProvider):  # a model on a laptop gets fewer at once
        per_call = min(per_call, EMAILS_PER_JOB)
    now, later = ids[:per_call], ids[per_call:]
    with place_for(request, model):
        try:
            async with asyncio.timeout(deadline - time.monotonic() - MODEL_MIN_SECONDS):
                threads = await read_inbox_threads(request, gmail, now, strict=True)
        except TimeoutError:
            raise too_slow() from None
        pairs = [(_input(view, t, None), threads[t]) for t in now]
        run, unfit = await run_now(request, config, model, skill, action, pairs, deadline)
    async with own_connection(request) as conn:
        return await _answer(request, conn, config, [run], remaining=len(unfit) + len(later))


async def _run_library(
    request: Request,
    conn: Any,
    config: Config,
    gmail: GmailClient,
    runner: SkillRunner,
    view: InboxView,
    action: ActionDef,
    ids: list[str],
) -> StoredResponse:
    """A library skill. The listing alone says which emails and how much of each are handed over: the action's
    own settings (input mode) are not looked at."""
    skill = _library_skill(config, runner, action)
    now, later = ids[:MAX_LIBRARY_READ], ids[MAX_LIBRARY_READ:]
    await release(conn)
    threads = await read_inbox_threads(request, gmail, now, strict=True)
    inputs = [_input(view, t, library_text(skill, threads[t], 1)[0]) for t in now]
    held: list[str] = []
    runs = await start_runs(
        conn,
        runner,
        kind="skill",
        action=action,
        thread_ids=now,
        thread_inputs=inputs,
        args=None,
        rules=None,
        config=config,
        now=clock.now(),
        gmail=gmail,
        per_run=emails_per_call(action),
        flagged=await _flagged(view, inputs, threads) if emails_per_call(action) > 1 else None,
        held=held,
    )
    return await _answer(request, conn, config, runs, remaining=len(later), held=held)


async def classify_all(
    request: Request, conn: Any, config: Config, gmail: GmailClient, skip: Sequence[str] = ()
) -> StoredResponse:
    """``POST /classify-all``: every Uncategorized inbox thread, a bounded part per request."""
    actions = await list_actions(conn)
    action = next((a for a in actions if a.handler == "classify_all" and not a.deleted), None)
    if action is None:
        raise ApiError(404, "not_found", "No such action")
    view = await load_view(request, conn, config)
    if view is None:
        raise ApiError(502, "gmail_unavailable", "Gmail is not connected")
    if not view.complete:
        raise ApiError(422, "validation_error", "Finish syncing the inbox first")
    uncategorized = next(sec for sec in view.sections if sec.kind == "uncategorized")
    return await _classify(request, conn, config, gmail, view, action, list(uncategorized.thread_ids), skip)


async def _classify(
    request: Request,
    conn: Any,
    config: Config,
    gmail: GmailClient,
    view: InboxView,
    action: ActionDef,
    ids: list[str],
    skip: Sequence[str] = (),
) -> StoredResponse:
    """One bounded step of classifying: the ``done`` rule first, then a run for the rest.

    Reads only each thread's last message (by Gmail's message ID), at most ``CLASSIFY_THREAD_CAP`` threads
    and ``CLASSIFY_BUDGET_SECONDS``. A thread already in an active run of this action is skipped, so
    repeating the request never classifies anything twice. ``remaining`` counts the threads not reached.
    """
    runner = runner_of(request)
    if (await runner.status()).state == "disabled":
        raise ApiError(502, "runner_unavailable", "Claude is not connected")
    label_names = classify_label_names(view.labels, view.settings)
    if not label_names:
        raise ApiError(
            422,
            "validation_error",
            "You have no labels for Claude to choose from. Create a label first (Settings, or the Classification page), then classify.",
        )
    rules = await get_classification_rules(conn)
    cur = await conn.execute(
        "select thread_id, run_id from run_threads where active and action_id = %s and thread_id = any(%s)",
        (action.id, ids),
    )
    active = {row["thread_id"]: row["run_id"] for row in await cur.fetchall()}
    existing = [r for r in [await fetch_run(conn, rid) for rid in dict.fromkeys(active.values())] if r is not None]
    await release(conn)
    headers = {h.id: h for h in view.headers}
    skip_ids = {lb.id for lb in view.labels if lb.name.casefold() in SKIP_CLASSIFY_LABELS}
    done_with = set(skip) | set(active)
    candidates = [t for t in ids if t not in done_with and not (t in headers and skip_ids & set(headers[t].label_ids))]

    changes = Changes(request, conn, config, gmail, view.labels, view.settings)
    failed: list[s.ThreadResult] = []
    found = await read_for_classify(
        request, gmail, view, rules, candidates, failed, most=CLASSIFY_THREAD_CAP,
        deadline=monotonic() + CLASSIFY_BUDGET_SECONDS,
    )  # fmt: skip
    for outcome in await archive_outcomes(request, gmail, failed, found.threads, found.done):
        await changes.settle(outcome)
    inputs, read, attempted = found.inputs, found.threads, found.attempted
    remaining = len(candidates) - attempted
    archived = [*changes.results, *failed]

    await release(conn)
    held: list[str] = []
    runs = await start_runs(
        conn,
        runner,
        kind="skill",
        action=action,
        thread_ids=[j.id for j in inputs],
        thread_inputs=inputs,
        args=None,
        rules=rules,
        config=config,
        now=clock.now(),
        label_names=label_names,
        gmail=gmail,
        per_run=emails_per_call(action),
        flagged=await _flagged(view, inputs, read),
        held=held,
    )
    merged = list({r.id: r for r in [*existing, *runs]}.values())
    return await _answer(request, conn, config, merged, archived, changes, (), remaining, held)


@dataclass
class ReadForClassify:
    """What ``read_for_classify`` read: the threads (newest message only), which the ``done`` rule archives, what
    is left to classify, and how many of the candidates were reached."""

    threads: dict[str, GmailThread]
    done: list[str]
    inputs: list[JobThread]
    attempted: int


async def read_for_classify(
    request: Request,
    gmail: GmailClient,
    view: InboxView,
    rules: ClassificationRules,
    candidates: Sequence[str],
    failed: list[s.ThreadResult],
    *,
    most: int,
    deadline: float,
) -> ReadForClassify:
    """Read the newest message of up to ``most`` candidates, in batches of 5, until ``deadline`` (at least one
    batch). What Gmail can't read is added to ``failed``. Nothing is changed."""
    headers = {h.id: h for h in view.headers}
    found = ReadForClassify({}, [], [], 0)
    while found.attempted < min(len(candidates), most) and (found.attempted == 0 or monotonic() < deadline):
        batch = list(candidates[found.attempted : found.attempted + READ_BATCH])
        messages, count = await read_last_messages(request, gmail, headers, batch, deadline=deadline, cap=len(batch))
        found.attempted += count
        threads = {t: GmailThread(t, headers[t].history_id, (m,)) for t, m in messages.items() if m is not None}
        for thread_id in batch:
            if thread_id not in threads:
                failed.append(s.ThreadResult(thread_id=thread_id, status="failed", error="Gmail could not read it"))
        partition = partition_for_classify(list(threads.values()), archive_done=rules.archive_done)
        found.done += partition.to_archive
        found.threads |= threads
        for thread_id in partition.to_classify:
            thread = threads[thread_id]
            found.inputs.append(
                JobThread(
                    id=thread_id,
                    subject=headers[thread_id].subject,
                    last_message_from_owner=thread.last_message.sent_by_owner,
                    text=await off_loop(partial(last_message_text, thread)),
                )
            )
    return found


async def archive_outcomes(
    request: Request,
    gmail: GmailClient,
    failed: list[s.ThreadResult],
    threads: dict[str, GmailThread],
    thread_ids: Sequence[str],
) -> list[Outcome]:
    """Archive threads whose newest message is only ``done`` (from anyone), after re-reading the headers. The
    caller records the outcomes (``Changes.settle``).

    A newer reply (the message read is no longer the last) means it is not archived."""

    async def check(thread_id: str) -> tuple[str, bool | str]:
        try:
            now_thread = await gmail.get_thread(thread_id, full=False)
        except GmailNotFound:
            return thread_id, False
        except GmailAuthError:
            raise
        except GmailError as exc:
            return thread_id, failure_text(request, exc)
        same = now_thread.last_message.id == threads[thread_id].last_message.id and INBOX in now_thread.label_ids
        return thread_id, same

    with gmail_guard(request):
        checked = await run_limited(list(thread_ids), check)
    to_archive: list[str] = []
    for thread_id, verdict in checked:
        if verdict is True:
            to_archive.append(thread_id)
        elif isinstance(verdict, str):
            failed.append(s.ThreadResult(thread_id=thread_id, status="failed", error=verdict))
        else:  # a newer reply, or gone: leave it alone
            failed.append(s.ThreadResult(thread_id=thread_id, status="not_applicable"))
    return await run_limited(to_archive, lambda t: safe_modify(request, gmail, t, [], [INBOX]))


__all__ = ["classify_all", "run_action", "run_on_model"]
