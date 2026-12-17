"""Starting, reading and cancelling runs (guide sections 4.4, 4.5, 11.3).

No background work: run time-outs and demo-runner delays are worked out from timestamps when a run
is read (``get_run``, ``list_runs``). A stuck run becomes ``unknown`` and is never retried.

Transactions: ``start_runs`` commits each run as ``firing`` before its fire request and the outcome
after it; ``apply_run_result`` (results.py) commits its own claim and final status.
"""

from __future__ import annotations

from collections.abc import Sequence
from datetime import datetime, timedelta
from typing import Any

from psycopg import AsyncConnection
from psycopg.errors import UniqueViolation
from psycopg.types.json import Jsonb

from app.core.config import ClaudeSecrets, Config
from app.core.errors import ApiError
from app.core.stores import cached_classify_labels, get_classification_rules, get_fire_cap
from app.domain.classify import render_rules_text
from app.domain.models import ACTIVE_RUN_STATUSES, ActionDef, ClassificationRules, JobArgs, Run
from app.gmail.base import GmailClient
from app.runner.base import (
    MAX_THREADS_PER_RUN,
    JobRules,
    JobSpec,
    JobThread,
    RunKind,
    RunnerError,
    RunnerRateLimited,
    RunnerTimeout,
    SkillRunner,
)
from app.runner.disabled import DisabledRunner
from app.runner.fake import FAKE_RUNNER_DELAY_SECONDS, FakeRunner
from app.runner.jobspec import args_to_dict, build_job_spec, hash_nonce, make_nonce, new_run_id
from app.runner.local import LocalRunner
from app.runner.results import apply_run_result, expected_result_kind
from app.runner.routine import RoutineRunner
from app.runner.store import RUN_SELECT, fetch_run, run_from_row, transition

#: A run left in ``applying`` this long was interrupted (a crash after the claim): it becomes ``unknown``.
APPLYING_STALE = timedelta(minutes=5)
#: Serialises the hourly fire count with the inserts that raise it.
_FIRE_CAP_LOCK = 7_452_031_119
_ACTIVE = tuple(sorted(ACTIVE_RUN_STATUSES))
_MAX_ATTEMPTS = 3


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
    """Newest first. Time-outs and demo delays are applied to each run before it is returned."""
    where = " where r.status = any(%s)" if active_only else ""
    params: tuple[Any, ...] = (list(_ACTIVE), limit) if active_only else (limit,)
    cur = await conn.execute(RUN_SELECT + where + " order by r.created_at desc, r.id desc limit %s", params)
    runs = [run_from_row(r) for r in await cur.fetchall()]
    refreshed = [await _refresh(conn, r, config=config, now=now, gmail=gmail) for r in runs]
    return [r for r in refreshed if r.active] if active_only else refreshed


async def _refresh(
    conn: AsyncConnection[Any], run: Run, *, config: Config, now: datetime, gmail: GmailClient | None
) -> Run:
    demo_due = (now - run.created_at).total_seconds() >= FAKE_RUNNER_DELAY_SECONDS
    demo = config.runner_mode == "demo" and config.gmail_mode == "demo"  # canned answers never meet a real mailbox
    if run.status in ("firing", "running") and demo and demo_due:
        try:
            return await apply_run_result(
                conn, run, FakeRunner().canned_result(run), gmail=gmail, config=config, now=now
            )
        except ApiError:  # another read finished it first, or the canned result did not fit
            return await fetch_run(conn, run.id) or run
    if run.status in ("queued", "firing", "running") and now - run.created_at > timedelta(
        minutes=config.run_timeout_minutes
    ):
        moved = await transition(
            conn, run.id, from_statuses=("queued", "firing", "running"), to_status="unknown", now=now,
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


def _chunks(ids: Sequence[str], size: int) -> list[list[str]]:
    return [list(ids[i : i + size]) for i in range(0, len(ids), size)]


async def _active_runs_for_threads(
    conn: AsyncConnection[Any], action_id: Any, thread_ids: Sequence[str]
) -> dict[str, str]:
    """``thread_id -> run_id`` of active runs for this action on these threads."""
    cur = await conn.execute(
        "select thread_id, run_id from run_threads where active and action_id = %s and thread_id = any(%s)",
        (action_id, list(thread_ids)),
    )
    return {r["thread_id"]: r["run_id"] for r in await cur.fetchall()}


async def _fires_in_last_hour(conn: AsyncConnection[Any], now: datetime) -> tuple[int, datetime | None]:
    cur = await conn.execute(
        "select count(*) as n, min(fired_at) as oldest from runs where fired_at > %s", (now - timedelta(hours=1),)
    )
    row = await cur.fetchone()
    assert row is not None
    return int(row["n"]), row["oldest"]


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
) -> list[Run]:
    """One run per chunk of 50 threads. Commits each run as ``firing`` before its fire request.

    A thread that already has an active run for this action returns that run (the database rule
    ``run_threads_one_active`` decides, not a check-then-insert). A run waiting in ``needs_input`` is
    superseded by the new one. ``label_names`` are the labels a classify run may choose (see
    ``classify_label_names``); they are written into the rules text. Raises ``ApiError`` 429 ``fire_limit`` over the hourly cap and 502
    ``runner_unavailable`` when the runner refuses; a timeout leaves the run ``unknown`` and returns it.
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
        chunks = _chunks(free, MAX_THREADS_PER_RUN)
        await conn.commit()
    if not chunks:
        return runs

    if config.runner_mode == "routine":
        await _check_fire_cap(conn, len(chunks), config=config, now=now)

    for chunk in chunks:
        for run in await _start_chunk(
            conn, runner, kind=kind, action=action, chunk=chunk, inputs=thread_inputs, args=args, rules=rules,
            config=config, now=now, label_names=label_names,
        ):  # fmt: skip
            add(run)
    return runs


async def _check_fire_cap(conn: AsyncConnection[Any], needed: int, *, config: Config, now: datetime) -> None:
    await conn.execute("select pg_advisory_xact_lock(%s)", (_FIRE_CAP_LOCK,))
    count, oldest = await _fires_in_last_hour(conn, now)
    await conn.rollback()  # releases the lock; the inserts below take it again only through unique indexes
    if count + needed > await get_fire_cap(conn, config):
        wait = 60 if oldest is None else max(1, int((oldest + timedelta(hours=1) - now).total_seconds()) + 1)
        raise ApiError(429, "fire_limit", "Too many Claude runs this hour", headers={"Retry-After": str(wait)})


async def _start_chunk(
    conn: AsyncConnection[Any],
    runner: SkillRunner,
    *,
    kind: RunKind,
    action: ActionDef | None,
    chunk: list[str],
    inputs: Sequence[JobThread],
    args: JobArgs | None,
    rules: ClassificationRules | None,
    config: Config,
    now: datetime,
    label_names: Sequence[str] | None = None,
) -> list[Run]:
    """Insert one run as ``firing`` (and its thread rows), commit, fire once, record the outcome."""
    fired_at = now if runner.name == "routine" else None
    pending = list(chunk)
    subjects_by_id = {t.id: t.subject for t in inputs}
    others: list[Run] = []
    run_id = nonce = ""
    for _attempt in range(_MAX_ATTEMPTS):
        run_id, nonce = new_run_id(), make_nonce()
        try:
            await conn.execute(
                "insert into runs (id, action_id, kind, status, thread_ids, thread_subjects, args, nonce_hash, fired_at,"
                " created_at, updated_at) values (%s, %s, %s, 'firing', %s, %s, %s, %s, %s, %s, %s)",
                (run_id, None if action is None else action.id, kind, pending,
                 [subjects_by_id.get(t, "") for t in pending], Jsonb(args_to_dict(args)),
                 hash_nonce(nonce), fired_at, now, now),
            )  # fmt: skip
            if action is not None:
                for thread_id in sorted(pending):  # sorted: overlapping bulk requests lock in one order
                    await conn.execute(
                        "insert into run_threads (run_id, thread_id, action_id) values (%s, %s, %s)",
                        (run_id, thread_id, action.id),
                    )
            await conn.commit()
            break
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
                return others
    else:
        return others

    by_id = {t.id: t for t in inputs}
    threads = [by_id.get(t) or JobThread(id=t, subject="", last_message_from_owner=False) for t in pending]
    handler = action.handler if action is not None else None
    on_multiple = (
        "stop_and_ask"
        if handler == "apply_to_jobs" and args is not None and not args.jobs and args.threshold is None
        else None
    )
    spec = build_job_spec(
        run_id=run_id, nonce=nonce, kind=kind, action=action, args=args, threads=threads,
        rules=None if rules is None else JobRules(version=rules.version, text=render_rules_text(rules, label_names)),
        delivery=config.runner_delivery, public_base_url=config.public_base_url, on_multiple=on_multiple,
    )  # fmt: skip
    await _fire(conn, runner, spec, now)
    run = await fetch_run(conn, run_id)
    await conn.commit()
    assert run is not None
    return [*others, run]


async def _fire(conn: AsyncConnection[Any], runner: SkillRunner, spec: JobSpec, now: datetime) -> None:
    """Send the fire request once and record what happened. Never retries."""
    try:
        started = await runner.start(spec)
    except RunnerRateLimited as exc:
        await _fail_fire(conn, spec.run_id, now, exc.code)
        wait = exc.retry_after or 60
        raise ApiError(
            429, "fire_limit", "Too many Claude runs this hour", headers={"Retry-After": str(wait)}
        ) from None
    except RunnerTimeout as exc:
        # A session may have started. The run is `unknown`; it is not retried and not failed.
        await transition(
            conn, spec.run_id, from_statuses=("firing",), to_status="unknown", now=now, error_code=exc.code, finish=True
        )
        await conn.commit()
        return
    except RunnerError as exc:
        await _fail_fire(conn, spec.run_id, now, exc.code)
        raise ApiError(502, "runner_unavailable", "Claude is not connected or refused the request") from None
    except BaseException:
        # Unexpected: whether a session started is unknown. Leave a trace that times out to `unknown`.
        await conn.rollback()
        await transition(
            conn,
            spec.run_id,
            from_statuses=("firing",),
            to_status="unknown",
            now=now,
            error_code="start_interrupted",
            finish=True,
        )
        await conn.commit()
        raise
    # If the session already reported (status moved on), this does nothing but fill in the link.
    moved = await transition(
        conn, spec.run_id, from_statuses=("firing",), to_status=started.status, now=now, session_url=started.session_url
    )
    if moved is None and started.session_url is not None:
        await conn.execute("update runs set session_url = %s where id = %s", (started.session_url, spec.run_id))
    await conn.commit()


async def _fail_fire(conn: AsyncConnection[Any], run_id: str, now: datetime, code: str) -> None:
    """Nothing was started: the run fails, frees its claim and does not count toward the hourly cap."""
    await transition(conn, run_id, from_statuses=("firing",), to_status="failed", now=now, error_code=code, finish=True)
    await conn.execute("update runs set fired_at = null where id = %s", (run_id,))
    await conn.commit()


# ---------------------------------------------------------------- local runner queue


async def next_queued_job(conn: AsyncConnection[Any], *, config: Config, now: datetime) -> JobSpec | None:
    """The oldest ``queued`` run as a job spec, marked ``running`` (local runner only).

    Job specs are never stored, so this one is rebuilt: it gets a fresh nonce (its hash replaces the
    stored one), thread text is omitted (the local session reads each thread by ID through its Gmail
    connector) and subjects come from the header cache. ``on_multiple`` is ``stop_and_ask`` for
    apply-to-jobs without chosen jobs or a threshold."""
    if config.runner_mode != "local":
        return None
    nonce = make_nonce()
    cur = await conn.execute(
        "update runs set status = 'running', nonce_hash = %s, updated_at = %s where id = ("
        " select id from runs where status = 'queued' order by created_at, id limit 1 for update skip locked"
        ") returning id",
        (hash_nonce(nonce), now),
    )
    claimed = await cur.fetchone()
    if claimed is None:
        return None
    run = await fetch_run(conn, claimed["id"])
    assert run is not None
    cur = await conn.execute(
        "select id, subject, last_from_owner from threads_cache where id = any(%s)", (list(run.thread_ids),)
    )
    cached = {r["id"]: r for r in await cur.fetchall()}
    threads = [
        JobThread(
            id=t,
            subject=cached[t]["subject"] if t in cached else "",
            last_message_from_owner=bool(cached[t]["last_from_owner"]) if t in cached else False,
        )
        for t in run.thread_ids
    ]
    cur = await conn.execute("select handler from actions where id = %s", (run.action_id,))
    arow = await cur.fetchone()
    handler = None if arow is None else arow["handler"]
    rules: JobRules | None = None
    if expected_result_kind(run.kind, handler, run.skill) == "classify":
        stored = await get_classification_rules(conn)
        rules = JobRules(version=stored.version, text=render_rules_text(stored, await cached_classify_labels(conn)))
    raw: dict[str, Any] = dict(run.args)
    job_args = (
        JobArgs(
            mode="step" if raw.get("mode") == "step" else "full",
            step=str(raw["step"]) if raw.get("step") is not None else None,
            jobs=tuple(str(j) for j in raw["jobs"]) if isinstance(raw.get("jobs"), list) else None,
            threshold=int(raw["threshold"]) if isinstance(raw.get("threshold"), int) else None,
        )
        if raw
        else None
    )
    on_multiple = (
        "stop_and_ask"
        if handler == "apply_to_jobs" and job_args is not None and not job_args.jobs and job_args.threshold is None
        else None
    )
    cur = await conn.execute("select extra_prompt from actions where id = %s", (run.action_id,))
    erow = await cur.fetchone()
    spec = build_job_spec(
        run_id=run.id, nonce=nonce, kind=run.kind, action=None, args=job_args, threads=threads, rules=rules,
        delivery=config.runner_delivery, public_base_url=config.public_base_url, on_multiple=on_multiple,
    )  # fmt: skip
    from dataclasses import replace

    return replace(spec, skill=run.skill, extra_prompt="" if erow is None else erow["extra_prompt"])
