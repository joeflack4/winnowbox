"""Starting, reading and cancelling runs (guide sections 4.4, 4.5, 11.3).

No background work: run time-outs and demo-runner delays are worked out from timestamps when a run
is read (``get_run``, ``list_runs``). A stuck run becomes ``unknown`` and is never retried.

Transactions: ``start_runs`` commits each run as ``queued``, then ``dispatch.drain`` fires what there is room
for (committing ``firing`` before the fire request and the outcome after it); ``apply_run_result``
(results.py) commits its own claim and final status.
"""

from __future__ import annotations

import logging
import time
from collections.abc import Mapping, Sequence
from datetime import datetime, timedelta
from typing import Any

from psycopg import AsyncConnection
from psycopg.errors import UniqueViolation
from psycopg.types.json import Jsonb

from app import skill_library
from app.ai.local import LOCAL_LABEL
from app.core.config import ClaudeSecrets, Config
from app.core.errors import ApiError
from app.domain.batching import pack
from app.domain.models import ACTIVE_RUN_STATUSES, ActionDef, ClassificationRules, JobArgs, Run
from app.fresh_start.detect import call_groups
from app.gmail.base import GmailClient
from app.runner.base import (
    MAX_THREADS_PER_RUN,
    JobSpec,
    JobThread,
    RunKind,
    SkillRunner,
)
from app.runner.disabled import DisabledRunner
from app.runner.dispatch import (
    APPLYING_STALE,
    DRAIN_BUDGET_SECONDS,
    IN_FLIGHT,
    FireContext,
    claim_next,
    drain,
    lock_queue,
    ready_to_rebuild,
    rebuild_spec,
)
from app.runner.fake import FAKE_RUNNER_DELAY_SECONDS, FakeRunner
from app.runner.jobspec import args_to_dict, hash_nonce, make_nonce, may_run_library, new_run_id
from app.runner.local import LocalRunner
from app.runner.results import apply_run_result
from app.runner.routine import RoutineRunner
from app.runner.store import RUN_SELECT, fetch_run, run_from_row, transition

logger = logging.getLogger("winnowbox.runs")

_ACTIVE = tuple(sorted(ACTIVE_RUN_STATUSES))
_MAX_ATTEMPTS = 3
#: Runs of email that seems to give orders to an AI that may be active at once. Anyone can send such email, from as
#: many addresses as they like, so without a limit they could fill the queue and spend the day's runs.
MAX_APART_RUNS = 5
monotonic = time.monotonic  # a module attribute so tests can move time
#: Statuses a list always shows, however old: a long queue must not push the runs at work off the page.
_AT_WORK = ["applying", "firing", "needs_input", "running"]


def make_runner(config: Config, secrets: ClaudeSecrets | None) -> SkillRunner:
    """The runner for ``RUNNER_MODE``: demo is ``FakeRunner``; routine without a secret is not connected."""
    delivery = config.runner_delivery
    if config.runner_mode == "demo":
        return FakeRunner(delivery)
    if config.runner_mode == "local":
        return LocalRunner(delivery)
    if config.runner_mode == "routine":
        if secrets is None:
            return DisabledRunner(delivery, configured=True)
        return RoutineRunner(secrets.fire_url, secrets.fire_token, delivery=delivery)
    return DisabledRunner(delivery)


# ---------------------------------------------------------------- reading


async def get_run(
    conn: AsyncConnection[Any], run_id: str, *, config: Config, now: datetime, gmail: GmailClient | None = None
) -> Run | None:
    """The run, after applying time-outs and (demo mode) the fake runner's canned answer.

    ``gmail`` is an optional extension of the frozen signature: a demo classify run applies its canned
    labels through it. Routes should pass ``request.app.state.gmail``."""
    run = await fetch_run(conn, run_id)
    return None if run is None else await _refresh(conn, run, config=config, now=now, gmail=gmail)


async def list_runs(
    conn: AsyncConnection[Any],
    *,
    active_only: bool,
    config: Config,
    now: datetime,
    limit: int = 50,
    gmail: GmailClient | None = None,
) -> list[Run]:
    """Newest first. Time-outs and demo delays are applied to each run before it is returned.

    The active list is complete (a queue can be long); the full list is the newest ``limit`` runs plus any
    older one that is at work."""
    if active_only:
        where = " where r.status = any(%s)"
        params: tuple[Any, ...] = (list(_ACTIVE),)
    else:
        where = " where r.status = any(%s) or r.id in (select id from runs order by created_at desc, id desc limit %s)"
        params = (_AT_WORK, limit)
    cur = await conn.execute(RUN_SELECT + where + " order by r.created_at desc, r.id desc", params)
    runs = [run_from_row(r) for r in await cur.fetchall()]
    refreshed = [await _refresh(conn, r, config=config, now=now, gmail=gmail) for r in runs]
    return [r for r in refreshed if r.active] if active_only else refreshed


async def advance_queue(
    conn: AsyncConnection[Any], runner: SkillRunner, *, config: Config, now: datetime, gmail: GmailClient | None
) -> None:
    """One person's queue moves on: finish what is due, then fire what there is room for.

    Routes call it on the events that happen anyway. It never fails the request that carried it."""
    try:
        cur = await conn.execute(RUN_SELECT + " where r.status in ('applying', 'firing', 'running')")
        for row in await cur.fetchall():
            await _refresh(conn, run_from_row(row), config=config, now=now, gmail=gmail)
        await drain(conn, runner, config=config, now=now, gmail=gmail)
        await conn.commit()
    except Exception as exc:
        logger.warning("the run queue did not advance: %s", type(exc).__name__)
        await conn.rollback()


async def _refresh(
    conn: AsyncConnection[Any], run: Run, *, config: Config, now: datetime, gmail: GmailClient | None
) -> Run:
    """A ``queued`` run waits as long as it takes; the time-out counts from when it left the queue."""
    since = run.started_at or run.created_at
    demo_due = (now - since).total_seconds() >= FAKE_RUNNER_DELAY_SECONDS
    demo = config.runner_mode == "demo" and config.gmail_mode == "demo"  # canned answers never meet a real mailbox
    if run.status in ("firing", "running") and demo and demo_due:
        try:
            return await apply_run_result(
                conn, run, FakeRunner().canned_result(run), gmail=gmail, config=config, now=now, runner=FakeRunner()
            )
        except ApiError:  # another read finished it first, or the canned result did not fit
            return await fetch_run(conn, run.id) or run
    if run.status in ("firing", "running") and now - since > timedelta(minutes=config.run_timeout_minutes):
        moved = await transition(
            conn, run.id, from_statuses=("firing", "running"), to_status="unknown", now=now,
            error_code="timeout", finish=True,
        )  # fmt: skip
        return moved or await fetch_run(conn, run.id) or run
    if run.status == "applying" and now - run.updated_at > APPLYING_STALE:
        moved = await transition(
            conn, run.id, from_statuses=("applying",), to_status="unknown", now=now,
            error_code="apply_interrupted", finish=True,
        )  # fmt: skip
        return moved or await fetch_run(conn, run.id) or run
    return run


async def cancel_run(conn: AsyncConnection[Any], run_id: str, *, now: datetime) -> Run | None:
    """Stop waiting for a run (it cannot stop the session). A run being applied cannot be cancelled."""
    moved = await transition(
        conn, run_id, from_statuses=("queued", "firing", "running", "needs_input"), to_status="cancelled", now=now,
        error_code="cancelled", finish=True,
    )  # fmt: skip
    return moved or await fetch_run(conn, run_id)


# ---------------------------------------------------------------- starting


def _chunks(
    action: ActionDef, ids: list[str], inputs: Sequence[JobThread], per_run: int, flagged: Mapping[str, str]
) -> tuple[list[list[str]], list[list[str]]]:
    """The emails of each run, as few as ``per_run`` allows: ``(ordinary runs, runs apart)``. A library skill's
    model reads only what it is handed, so its runs are also split to keep every text whole. Other skills' sessions
    read by ID whatever doesn't fit the job spec, so text does not split those.

    ``flagged`` is ``thread id -> sender key`` of the emails that seem to give orders to an AI. They go in runs
    apart, one sender's together and nobody else's with them (``call_groups``)."""
    texts = {t.id: len(t.text or "") for t in inputs}
    most = min(per_run, MAX_THREADS_PER_RUN)
    budget = skill_library.MAX_TEXT_CHARS if skill_library.is_library(action.skill) else None

    def split(group: list[str]) -> list[list[str]]:
        sizes = [texts.get(t, 0) for t in group]
        return [[group[i] for i in part] for part in pack(sizes, most=most, budget=budget)]

    ordinary = [t for t in ids if t not in flagged]
    odd = [t for t in ids if t in flagged]
    apart: list[list[str]] = []
    if odd:
        for group in call_groups([(flagged[t], True) for t in odd]):
            apart += split([odd[i] for i in group])
    return split(ordinary), apart


async def _active_runs_for_threads(
    conn: AsyncConnection[Any], action_id: Any, thread_ids: Sequence[str]
) -> dict[str, str]:
    """``thread_id -> run_id`` of active runs for this action on these threads."""
    cur = await conn.execute(
        "select thread_id, run_id from run_threads where active and action_id = %s and thread_id = any(%s)",
        (action_id, list(thread_ids)),
    )
    return {r["thread_id"]: r["run_id"] for r in await cur.fetchall()}


async def start_runs(
    conn: AsyncConnection[Any],
    runner: SkillRunner,
    *,
    kind: RunKind,
    action: ActionDef | None,
    thread_ids: Sequence[str],
    thread_inputs: Sequence[JobThread],
    args: JobArgs | None,
    rules: ClassificationRules | None,
    config: Config,
    now: datetime,
    label_names: Sequence[str] | None = None,
    gmail: GmailClient | None = None,
    per_run: int = MAX_THREADS_PER_RUN,
    flagged: Mapping[str, str] | None = None,
    held: list[str] | None = None,
) -> list[Run]:
    """One run per chunk of at most ``per_run`` (and 50) threads, see ``_chunks``, each queued, then fired while
    there is room (``dispatch.drain``). The rest stay ``queued``: no request is refused for being large. Each run
    is queued only after the ones before it were sent, so a refusal stops the rest from being started.

    Sending stops for this request once a start gets no answer, or after ``DRAIN_BUDGET_SECONDS``: the rest are only
    queued.

    ``flagged`` emails get runs apart, at most ``MAX_APART_RUNS`` active at once, those not tried lately first; the
    emails of any more are not started and are added to ``held``.

    A thread that already has an active run for this action returns that run (the database rule
    ``run_threads_one_active`` decides, not a check-then-insert). A run waiting in ``needs_input`` is
    superseded by the new one. ``label_names`` are the labels a classify run may choose (see
    ``classify_label_names``); they are written into the rules text. Raises ``ApiError`` 502
    ``runner_unavailable`` when the runner refuses one of these runs; a timeout leaves the run ``unknown``.
    """
    ids = list(dict.fromkeys(thread_ids))
    if kind == "skill" and action is None:
        raise ValueError("a skill run needs an action")
    runs: list[Run] = []
    seen: set[str] = set()

    def add(run: Run) -> None:
        if run.id not in seen:
            seen.add(run.id)
            runs.append(run)

    if action is None:  # list_skills and propose_skill_update: one active run of the kind
        cur = await conn.execute(
            RUN_SELECT
            + " where r.kind = %s and r.action_id is null and r.status = any(%s) order by r.created_at limit 1",
            (kind, list(_ACTIVE)),
        )
        row = await cur.fetchone()
        if row is not None:
            return [run_from_row(row)]
        chunks: list[list[str]] = [[]]
        apart: list[list[str]] = []
    else:
        existing = await _active_runs_for_threads(conn, action.id, ids)
        for run_id in dict.fromkeys(existing.values()):
            found = await fetch_run(conn, run_id)
            if found is None:
                continue
            if found.status == "needs_input":  # answered by choosing again: start a new run
                await transition(
                    conn, run_id, from_statuses=("needs_input",), to_status="cancelled", now=now,
                    error_code="superseded", finish=True,
                )  # fmt: skip
                existing = {t: r for t, r in existing.items() if r != run_id}
            else:
                add(found)
        free = [t for t in ids if t not in existing]
        chunks, apart = _chunks(action, free, thread_inputs, per_run, flagged or {})
        if apart:
            apart = await _least_tried_first(conn, apart)
        await conn.commit()
    if not chunks and not apart:
        return runs

    own: list[str] = []
    context = FireContext(own=own, inputs={t.id: t for t in thread_inputs}, rules=rules, label_names=label_names)
    sending, until, started_apart = True, monotonic() + DRAIN_BUDGET_SECONDS, 0
    for chunk, is_apart in [*((c, False) for c in chunks if c or action is None), *((c, True) for c in apart)]:
        new_id: str | None = None
        others: list[Run] = []
        full = is_apart and started_apart >= MAX_APART_RUNS
        if not full:
            new_id, others, full = await _queue_chunk(
                conn, kind=kind, action=action, chunk=chunk, inputs=thread_inputs, args=args, now=now, apart=is_apart
            )
        if full and held is not None:
            held += chunk
        for run in others:
            add(run)
        if new_id is not None:
            own.append(new_id)
            started_apart += is_apart
            if sending and monotonic() < until:
                sending = await drain(conn, runner, config=config, now=now, context=context, gmail=gmail, until=until)
    for run_id in own:
        queued = await fetch_run(conn, run_id)
        assert queued is not None
        add(queued)
    await conn.commit()
    return runs


async def _least_tried_first(conn: AsyncConnection[Any], chunks: list[list[str]]) -> list[list[str]]:
    """Runs apart are few, so those never tried go first, then the longest waiting. Otherwise the same senders would
    be picked at every click and the others never."""
    cur = await conn.execute(
        "select t, max(r.created_at) as last from runs r, unnest(r.thread_ids) as t"
        " where r.apart and t = any(%s) group by t",
        ([t for chunk in chunks for t in chunk],),
    )
    tried = {row["t"]: row["last"].timestamp() for row in await cur.fetchall()}
    return sorted(chunks, key=lambda chunk: max(tried.get(t, 0.0) for t in chunk))


async def _queue_chunk(
    conn: AsyncConnection[Any],
    *,
    kind: RunKind,
    action: ActionDef | None,
    chunk: list[str],
    inputs: Sequence[JobThread],
    args: JobArgs | None,
    now: datetime,
    apart: bool,
) -> tuple[str | None, list[Run], bool]:
    """Insert one ``queued`` run (and its thread rows) and commit. Returns its ID, the runs that already held some
    of the threads, and ``True`` when it is a run apart and there is no room for one."""
    pending = list(chunk)
    subjects_by_id = {t.id: t.subject for t in inputs}
    others: list[Run] = []
    for _attempt in range(_MAX_ATTEMPTS):
        run_id = new_run_id()
        try:
            if apart:  # counted under the queue's lock, so that two clicks at once can't both fill the last place
                await lock_queue(conn)
                cur = await conn.execute(
                    # one waiting for a model on the person's own computer takes none of the runner's places
                    "select count(*) as n from runs where apart and status = any(%s) and ai is distinct from %s",
                    (["queued", *IN_FLIGHT], LOCAL_LABEL),
                )
                busy: Any = await cur.fetchone()
                if busy["n"] >= MAX_APART_RUNS:
                    await conn.rollback()
                    return None, others, True
            await conn.execute(
                "insert into runs (id, action_id, kind, status, thread_ids, thread_subjects, args, nonce_hash,"
                " created_at, updated_at, apart) values (%s, %s, %s, 'queued', %s, %s, %s, %s, %s, %s, %s)",
                (run_id, None if action is None else action.id, kind, pending,
                 [subjects_by_id.get(t, "") for t in pending], Jsonb(args_to_dict(args)),
                 hash_nonce(make_nonce()), now, now, apart),
            )  # fmt: skip
            if action is not None:
                for thread_id in sorted(pending):  # sorted: overlapping bulk requests lock in one order
                    await conn.execute(
                        "insert into run_threads (run_id, thread_id, action_id) values (%s, %s, %s)",
                        (run_id, thread_id, action.id),
                    )
            await conn.commit()
            return run_id, others, False
        except UniqueViolation:
            # Another request got an active run on one of these threads first: return that run instead.
            await conn.rollback()
            assert action is not None
            taken = await _active_runs_for_threads(conn, action.id, pending)
            await conn.rollback()
            for other_id in dict.fromkeys(taken.values()):
                other = await fetch_run(conn, other_id)
                if other is not None:
                    others.append(other)
            pending = [t for t in pending if t not in taken]
            if not pending:
                break
    return None, others, False


# ---------------------------------------------------------------- local runner queue


async def next_queued_job(
    conn: AsyncConnection[Any], *, config: Config, now: datetime, gmail: GmailClient | None = None
) -> JobSpec | None:
    """The oldest ``queued`` run as a job spec, marked ``running`` (local runner only), while fewer than the
    "runs at once" limit are in flight. It gets a fresh nonce (see ``dispatch.rebuild_spec``)."""
    if config.runner_mode != "local":
        return None
    if not await ready_to_rebuild(conn, config, gmail):
        return None
    claimed = await claim_next(conn, config=config, now=now, to_status="running", fired=False)
    if claimed is None:
        return None
    run = await fetch_run(conn, claimed[0])
    assert run is not None
    if skill_library.is_library(run.skill) and not may_run_library(
        LocalRunner(config.runner_delivery), config, run.skill, len(run.thread_ids)
    ):
        await transition(
            conn, run.id, from_statuses=("running",), to_status="failed", now=now,
            error_code="skill_not_allowed", finish=True,
        )  # fmt: skip
        await conn.commit()
        return await next_queued_job(conn, config=config, now=now, gmail=gmail)
    return await rebuild_spec(conn, run, nonce=claimed[1], config=config)
