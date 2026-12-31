"""The queue: fire ``queued`` runs while there is room (private to the runner package and the routes).

Every run is inserted as ``queued``. ``drain`` claims the oldest one and fires it while fewer than the
person's "runs at once" limit are in flight and, with the routine runner, the hourly cap has room. Both
limits are per account, like the runs themselves: the connection is one person's (row-level security), so
a drain only ever counts, claims and fires that person's runs, with that person's runner and config.

There is no background loop (Cloud Run gives no CPU between requests). ``drain`` runs on the events that
happen anyway: a new request, a run's result callback, a cancel, and the reads the app polls. With the app
closed, result callbacks keep the queue moving; if none come (or the hourly cap is what holds the queue),
it waits for the next request.

Claims are safe across instances: counting and claiming happen under a per-person advisory lock in one
transaction, committed before the fire request. A crash after the claim leaves ``firing``, which becomes
``unknown`` after ``FIRING_STALE``. It is never fired again, because a session may have started.
"""

from __future__ import annotations

import logging
import time
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field, replace
from datetime import datetime, timedelta
from typing import Any

from psycopg import AsyncConnection

from app import skill_library
from app.ai.local import LOCAL_LABEL
from app.core import clock
from app.core.config import Config
from app.core.errors import ApiError
from app.core.stores import (
    cached_classify_labels,
    get_classification_rules,
    get_concurrency_cap,
    get_fire_cap,
)
from app.domain.classify import render_rules_text
from app.domain.models import ClassificationRules, JobArgs, Run
from app.gmail.base import INBOX, GmailClient, GmailError, GmailNotFound, GmailThread
from app.gmail.headerstore import store_for
from app.gmail.sync import refresh_threads
from app.runner.base import (
    JobRules,
    JobSpec,
    JobThread,
    RunnerError,
    RunnerRateLimited,
    RunnerTimeout,
    SkillRunner,
)
from app.runner.jobspec import (
    build_job_spec,
    hash_nonce,
    library_texts,
    make_nonce,
    may_run_library,
    skill_text,
)
from app.runner.results import expected_result_kind
from app.runner.store import fetch_run, transition

logger = logging.getLogger("winnowbox.dispatch")

#: Statuses that hold a slot. ``applying`` counts while the result is being applied. ``needs_input`` does not:
#: the session reported its question and stopped (answering starts a new run), and such a run never times out.
IN_FLIGHT = ("applying", "firing", "running")
#: A fire request gives up after 20 seconds, so a run still ``firing`` after this was interrupted.
FIRING_STALE = timedelta(minutes=5)
#: A run left in ``applying`` this long was interrupted (a crash after the claim): it becomes ``unknown``.
APPLYING_STALE = timedelta(minutes=5)
#: One request stops firing after this long, to stay inside Cloud Run's 60-second limit.
DRAIN_BUDGET_SECONDS = 25.0
#: A waiting run the runner keeps refusing is tried this many times, this far apart, then fails.
MAX_REFUSALS = 3
REFUSAL_BACKOFF = timedelta(minutes=1)
#: First key of the per-person advisory lock (the second is a hash of the person's id).
_QUEUE_LOCK = 745_203
monotonic = time.monotonic


@dataclass(frozen=True)
class FireContext:
    """What only the request that queued a run has: the mail text (never stored) and the rules. Its runs
    that leave the queue later are rebuilt without text, and the session reads each thread by ID."""

    own: list[str] = field(default_factory=list)
    inputs: Mapping[str, JobThread] = field(default_factory=dict)
    rules: ClassificationRules | None = None
    label_names: Sequence[str] | None = None


async def expire_stale(conn: AsyncConnection[Any], *, config: Config, now: datetime) -> None:
    """Runs that will never report stop holding their slots and threads. Does not commit."""
    started = "coalesce(started_at, created_at)"
    for statuses, column, age, code in (
        (["firing"], started, FIRING_STALE, "start_interrupted"),
        (["firing", "running"], started, timedelta(minutes=config.run_timeout_minutes), "timeout"),
        (["applying"], "updated_at", APPLYING_STALE, "apply_interrupted"),
    ):
        await conn.execute(
            "update runs set status = 'unknown', error_code = %s, updated_at = %s, finished_at = %s"  # noqa: S608
            f" where status = any(%s) and {column} < %s",
            (code, now, now, statuses, now - age),
        )


async def lock_queue(conn: AsyncConnection[Any]) -> None:
    """One person's queue, for the rest of this transaction: counting and then writing is safe under it."""
    await conn.execute(
        "select pg_advisory_xact_lock(%s, hashtext(coalesce(current_setting('app.user_id', true), '')))",
        (_QUEUE_LOCK,),
    )


async def claim_next(
    conn: AsyncConnection[Any], *, config: Config, now: datetime, to_status: str, fired: bool
) -> tuple[str, str] | None:
    """Move the oldest queued run to ``to_status`` if there is room. Commits. Returns ``(run_id, nonce)``."""
    await conn.commit()
    await lock_queue(conn)
    await expire_stale(conn, config=config, now=now)
    cur = await conn.execute(
        # A run waiting for a model on the person's own computer takes none of the runner's places.
        "select count(*) filter (where status = any(%s) and ai is distinct from %s) as busy,"
        " count(*) filter (where status = 'queued' and not_before > %s) as held"
        " from runs where status = any(%s)",
        (list(IN_FLIGHT), LOCAL_LABEL, now, [*IN_FLIGHT, "queued"]),
    )
    row: Any = await cur.fetchone()
    room = not row["held"] and row["busy"] < await get_concurrency_cap(conn, config)
    if room and config.runner_mode == "routine":
        cur = await conn.execute("select count(*) as n from runs where fired_at > %s", (now - timedelta(hours=1),))
        fires: Any = await cur.fetchone()
        room = fires["n"] < await get_fire_cap(conn, config)
    claimed: Any = None
    nonce = make_nonce()
    if room:
        cur = await conn.execute(
            "update runs set status = %s, nonce_hash = %s, fired_at = %s, started_at = %s, updated_at = %s where id = ("
            " select id from runs where status = 'queued' order by created_at, id limit 1 for update skip locked"
            ") returning id",
            (to_status, hash_nonce(nonce), now if fired else None, now, now),
        )
        claimed = await cur.fetchone()
    await conn.commit()
    return None if claimed is None else (claimed["id"], nonce)


async def ready_to_rebuild(conn: AsyncConnection[Any], config: Config, gmail: GmailClient | None) -> bool:
    """Before a waiting run is claimed: its spec needs the labels, and its emails' headers, which this process may not
    have (it has just started and the database keeps no copy). Reads them from Gmail then. ``False`` when Gmail doesn't
    answer: the run stays queued, and the next event tries again. Commits."""
    store = await store_for(conn)
    cur = await conn.execute("select thread_ids from runs where status = 'queued' order by created_at, id limit 1")
    row: Any = await cur.fetchone()
    await conn.commit()
    if row is None or gmail is None or config.gmail_mode == "demo" or not getattr(store, "empty", False):
        return True
    try:
        await store.replace_labels(await gmail.list_labels())
        await refresh_threads(conn, gmail, row["thread_ids"], mode="real", now=clock.now())
    except GmailError as exc:
        logger.warning("a waiting run stays queued: %s", type(exc).__name__)
        await conn.rollback()
        return False
    return True


async def rebuild_spec(conn: AsyncConnection[Any], run: Run, *, nonce: str, config: Config) -> JobSpec:
    """The job spec of a run that waited. Specs are never stored, so thread text is left out (the session
    reads each thread by ID through its Gmail connector) and subjects come from the header cache."""
    cached = {h.id: h for h in await (await store_for(conn)).headers()}
    stored = dict(zip(run.thread_ids, run.thread_subjects, strict=False))
    threads = [
        JobThread(
            id=t,
            subject=cached[t].subject if t in cached else stored.get(t) or "",
            last_message_from_owner=cached[t].last_from_owner if t in cached else False,
        )
        for t in run.thread_ids
    ]
    cur = await conn.execute("select handler, extra_prompt from actions where id = %s", (run.action_id,))
    arow: Any = await cur.fetchone()
    handler = None if arow is None else arow["handler"]
    rules: JobRules | None = None
    if run.kind == "propose_skill_update" or expected_result_kind(run.kind, handler, run.skill) == "classify":
        saved = await get_classification_rules(conn)
        rules = JobRules(version=saved.version, text=render_rules_text(saved, await cached_classify_labels(conn)))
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
    spec = build_job_spec(
        run_id=run.id, nonce=nonce, kind=run.kind, action=None, args=job_args, threads=threads, rules=rules,
        delivery=config.runner_delivery, public_base_url=config.public_base_url,
        on_multiple=_on_multiple(handler, job_args),
    )  # fmt: skip
    extra = "" if arow is None else arow["extra_prompt"]
    return replace(spec, skill=run.skill, extra_prompt=extra, skill_text=skill_text(run.skill))


def _on_multiple(handler: str | None, args: JobArgs | None) -> str | None:
    if handler == "apply_to_jobs" and args is not None and not args.jobs and args.threshold is None:
        return "stop_and_ask"
    return None


async def _spec_for(
    conn: AsyncConnection[Any],
    run_id: str,
    nonce: str,
    context: FireContext,
    config: Config,
) -> JobSpec:
    run = await fetch_run(conn, run_id)
    assert run is not None
    spec = await rebuild_spec(conn, run, nonce=nonce, config=config)
    if run_id not in context.own:
        return spec
    threads = tuple(context.inputs.get(t.id, t) for t in spec.threads)
    rules = spec.rules
    if context.rules is not None:
        rules = JobRules(version=context.rules.version, text=render_rules_text(context.rules, context.label_names))
    return replace(spec, threads=threads, rules=rules)


async def drain(
    conn: AsyncConnection[Any],
    runner: SkillRunner,
    *,
    config: Config,
    now: datetime,
    context: FireContext | None = None,
    gmail: GmailClient | None = None,
    until: float | None = None,
) -> bool:
    """Fire queued runs while there is room, until ``until`` (``monotonic``). Commits. ``False`` when a start didn't
    go through (no answer, or put back) or the time is up: the caller shouldn't go on trying.

    Raises ``ApiError`` 502 only when the runner refuses a run of ``context`` (the click that asked for it)."""
    if runner.name == "local":  # its script takes jobs itself (``service.next_queued_job``)
        return True
    context = context or FireContext()
    deadline = monotonic() + DRAIN_BUDGET_SECONDS if until is None else until
    while True:
        if not await ready_to_rebuild(conn, config, gmail):
            return False
        claimed = await claim_next(conn, config=config, now=now, to_status="firing", fired=runner.name == "routine")
        if claimed is None:
            return True
        run_id, nonce = claimed
        spec = await _spec_for(conn, run_id, nonce, context, config)
        await conn.commit()
        if skill_library.is_library(spec.skill):
            try:
                checked = await _library_spec(spec, runner, config, gmail)
            except GmailError:  # Gmail's trouble, not the email's: back in the queue, a few times
                await _refused(conn, run_id, now, "mail_not_read")
                return False
            if isinstance(checked, str):
                await _fail(conn, run_id, now, checked)
                if monotonic() >= deadline:
                    return False
                continue
            spec = checked
        if not await _fire(conn, runner, spec, context, now) or monotonic() >= deadline:
            return False


async def _library_spec(spec: JobSpec, runner: SkillRunner, config: Config, gmail: GmailClient | None) -> JobSpec | str:
    """The last look before a library run is sent: the runner and the listing still allow it, and a run that
    waited (its spec has no text) has its emails read again. A string is the reason it fails for good; another
    ``GmailError`` is raised, to try again later."""
    skill = skill_library.find(spec.skill)
    if skill is None or not may_run_library(runner, config, spec.skill, len(spec.threads)):
        return "skill_not_allowed"
    threads: list[JobThread] = []
    unread: dict[str, GmailThread] = {}
    for thread in spec.threads:
        if thread.text is None:
            if gmail is None:
                return "mail_not_read"
            try:
                found = await gmail.get_thread(thread.id, full=True)
            except GmailNotFound:
                return "mail_not_read"
            if INBOX not in found.label_ids:
                return "mail_not_read"
            unread[thread.id] = found
        threads.append(thread)
    texts = dict(zip(unread, (text for text, _ in library_texts(skill, list(unread.values()))), strict=True))
    threads = [replace(t, text=texts[t.id]) if t.id in texts else t for t in threads]
    return replace(spec, threads=tuple(threads))


async def _fire(
    conn: AsyncConnection[Any], runner: SkillRunner, spec: JobSpec, context: FireContext, now: datetime
) -> bool:
    """Send the fire request once and record what happened. ``True`` when the next run may be tried."""
    try:
        started = await runner.start(spec)
    except RunnerRateLimited as exc:  # nothing started: back in the queue until the provider has room
        await _requeue(conn, spec.run_id, now, now + timedelta(seconds=exc.retry_after or 60), refusal=False)
        return False
    except RunnerTimeout as exc:
        # A session may have started. The run is `unknown`; it is not retried and not failed.
        await transition(
            conn, spec.run_id, from_statuses=("firing",), to_status="unknown", now=now, error_code=exc.code, finish=True
        )
        await conn.commit()
        return False
    except RunnerError as exc:  # a definite refusal: nothing started
        if spec.run_id in context.own:
            for run_id in context.own:  # the click fails whole: none of its waiting runs is fired later
                await _fail(conn, run_id, now, exc.code, from_statuses=("queued",))
            await _fail(conn, spec.run_id, now, exc.code)
            raise ApiError(502, "runner_unavailable", "Claude is not connected or refused the request") from None
        if exc.code == "job_too_large":
            await _fail(conn, spec.run_id, now, exc.code)
            return True
        await _refused(conn, spec.run_id, now, exc.code)
        return False
    except BaseException:
        # Unexpected: whether a session started is unknown.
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
    return started.status != "queued"  # a runner that leaves jobs queued would be handed the same one again


async def _refused(conn: AsyncConnection[Any], run_id: str, now: datetime, code: str) -> None:
    """A firing run that couldn't be sent this time: tried again later, up to ``MAX_REFUSALS``."""
    cur = await conn.execute("select attempts from runs where id = %s", (run_id,))
    row: Any = await cur.fetchone()
    if row is not None and row["attempts"] + 1 < MAX_REFUSALS:
        await _requeue(conn, run_id, now, now + REFUSAL_BACKOFF, refusal=True)
    else:
        await _fail(conn, run_id, now, code)


async def _fail(
    conn: AsyncConnection[Any], run_id: str, now: datetime, code: str, *, from_statuses: tuple[str, ...] = ("firing",)
) -> None:
    """Nothing was started: the run fails, frees its claim and does not count toward the hourly cap."""
    moved = await transition(
        conn, run_id, from_statuses=from_statuses, to_status="failed", now=now, error_code=code, finish=True
    )
    if moved is not None:
        await conn.execute("update runs set fired_at = null where id = %s", (run_id,))
    await conn.commit()


async def _requeue(
    conn: AsyncConnection[Any], run_id: str, now: datetime, not_before: datetime, *, refusal: bool
) -> None:
    await conn.execute(
        "update runs set status = 'queued', fired_at = null, started_at = null, not_before = %s,"
        " attempts = attempts + %s, updated_at = %s where id = %s and status = 'firing'",
        (not_before, int(refusal), now, run_id),
    )
    await conn.commit()
    logger.warning("run put back in the queue: it could not be sent for now")
