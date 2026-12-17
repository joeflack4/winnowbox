"""Starting runs from a click: re-checking the request on the server, then ``start_runs``.

The browser's word is never enough. Every request is checked again here: the section exists and holds
each thread, the action is allowed in that section (``resolve_actions`` and ``is_action_allowed``), and
each thread is read from Gmail and is really in the inbox.
"""

from __future__ import annotations

import logging
from collections.abc import Sequence
from typing import Any

from fastapi import Request

from app.api import schemas as s
from app.api.common import gmail_guard, release, runner_of, stored
from app.api.gmailops import Changes, run_limited, safe_modify
from app.api.inboxdata import InboxView, build_patch, load_view
from app.api.views import run_view, thread_text
from app.core import clock
from app.core.config import Config
from app.core.errors import ApiError
from app.core.idempotency import StoredResponse
from app.core.stores import get_classification_rules, list_actions, list_pipeline_steps
from app.domain.actions import is_action_allowed, resolve_actions
from app.domain.classify import partition_for_classify
from app.domain.jobs import clean_job_names, newest_known_postings, validate_job_request
from app.domain.models import ActionDef, ClassificationRules, JobArgs, Section
from app.domain.text import last_message_text
from app.gmail.base import INBOX, GmailClient, GmailNotFound, GmailThread
from app.runner.base import JobThread
from app.runner.service import start_runs

logger = logging.getLogger("winnowbox.runflow")

#: Handlers that have their own routes, or live in the top bar: ``POST /actions/{id}/run`` refuses them.
OWN_ROUTE_HANDLERS = frozenset({"archive", "trash", "reply", "forward", "confirm_classification", "classify_all"})
FIT_ANALYSIS_STEP = "fit_analysis"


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
) -> StoredResponse:
    patch = await build_patch(
        request,
        conn,
        config,
        changed=() if changes is None else changes.changed,
        removed=[*(() if changes is None else changes.removed), *gone],
    )
    return stored(s.RunsStarted(runs=[run_view(r) for r in runs], archived=list(archived), inbox_patch=patch), 202)


async def run_action(
    request: Request, conn: Any, config: Config, gmail: GmailClient, action: ActionDef, body: s.RunActionRequest
) -> StoredResponse:
    """``POST /actions/{id}/run``."""
    handler = action.handler
    if action.deleted or action.draft:
        raise _refuse("That action is not available")
    if handler in OWN_ROUTE_HANDLERS:
        raise _refuse("That is a built-in action with its own button")
    if action.kind != "skill" or not (action.skill or "").strip():
        raise _refuse("That action has no skill to run")
    if body.args is not None and handler != "apply_to_jobs":
        raise ApiError(422, "validation_error", "Only Apply to jobs takes arguments")
    ids = list(dict.fromkeys(body.thread_ids))
    view = await load_view(request, conn, config)
    if view is None:
        raise ApiError(502, "gmail_unavailable", "Gmail is not connected")
    check_section(view, action, body.section_key, ids)
    runner = runner_of(request)

    if handler == "classify":
        return await _classify(request, conn, config, gmail, view, action, ids)

    rules: ClassificationRules | None = None
    args: JobArgs | None = None
    if handler == "apply_to_jobs":
        if len(ids) != 1:
            raise ApiError(422, "job_request_invalid", "Apply to one email at a time")
        if body.args is None:
            raise ApiError(422, "job_request_invalid", "Choose the full pipeline or one step")
        args = _job_args(body.args)
    needs_read = handler in ("apply_to_jobs", "organize_hierarchy") or action.input_mode != "ref"
    await release(conn)
    threads = await read_inbox_threads(request, gmail, ids, strict=True) if needs_read else {}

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

    one_per_run = handler in ("apply_to_jobs", "organize_hierarchy")
    batches = [[t] for t in ids] if one_per_run else [ids]
    runs: list[Any] = []
    for batch in batches:
        inputs = [_input(view, t, _text_for(action, threads[t]) if t in threads else None) for t in batch]
        runs += await start_runs(
            conn,
            runner,
            kind="skill",
            action=action,
            thread_ids=batch,
            thread_inputs=inputs,
            args=args,
            rules=rules,
            config=config,
            now=clock.now(),
        )
    return await _answer(request, conn, config, list({r.id: r for r in runs}.values()))


async def classify_all(request: Request, conn: Any, config: Config, gmail: GmailClient) -> StoredResponse:
    """``POST /classify-all``: every Uncategorized inbox thread."""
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
    return await _classify(request, conn, config, gmail, view, action, list(uncategorized.thread_ids))


async def _classify(
    request: Request,
    conn: Any,
    config: Config,
    gmail: GmailClient,
    view: InboxView,
    action: ActionDef,
    ids: list[str],
) -> StoredResponse:
    """The ``done`` rule first (the app archives those itself), then runs of at most 50 for the rest."""
    runner = runner_of(request)
    if (await runner.status()).state == "disabled":
        raise ApiError(502, "runner_unavailable", "Claude is not connected")
    rules = await get_classification_rules(conn)
    await release(conn)
    threads = await read_inbox_threads(request, gmail, ids, strict=False)
    present = [t for t in ids if t in threads]
    gone = [t for t in ids if t not in threads]
    partition = partition_for_classify([threads[t] for t in present], archive_done=rules.archive_done)

    changes = Changes(request, conn, config, gmail, view.labels, view.settings)
    outcomes = await run_limited(list(partition.to_archive), lambda t: safe_modify(request, gmail, t, [], [INBOX]))
    for outcome in outcomes:
        await changes.settle(outcome)
    archived = list(changes.results)

    inputs = [
        JobThread(
            id=t,
            subject=threads[t].subject,
            last_message_from_owner=threads[t].last_message.sent_by_owner,
            text=last_message_text(threads[t]),
        )
        for t in partition.to_classify
    ]
    await release(conn)
    runs = await start_runs(
        conn,
        runner,
        kind="skill",
        action=action,
        thread_ids=list(partition.to_classify),
        thread_inputs=inputs,
        args=None,
        rules=rules,
        config=config,
        now=clock.now(),
    )
    return await _answer(request, conn, config, runs, archived, changes, gone)


__all__ = ["classify_all", "run_action"]
