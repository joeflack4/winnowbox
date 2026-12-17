"""Starting, reading, cancelling and queueing runs (guide 4.4, 4.5, 11.3, 16.2)."""

from __future__ import annotations

import asyncio
import json
from collections.abc import Callable
from datetime import timedelta
from typing import Any

import psycopg
import pytest

from app.core.config import Config
from app.core.errors import ApiError
from app.domain.models import ClassificationRules, JobArgs, Run
from app.gmail.fake import FakeGmail
from app.gmail.fixtures import THREAD_IDS
from app.runner.base import (
    MAX_THREADS_PER_RUN,
    JobSpec,
    RunnerRateLimited,
    RunnerStatus,
    RunnerTimeout,
    RunnerUnavailable,
    StartResult,
)
from app.runner.fake import FakeRunner
from app.runner.jobspec import hash_nonce
from app.runner.results import apply_run_result, claim_run_for_result
from app.runner.service import cancel_run, get_run, list_runs, next_queued_job, start_runs
from app.runner.store import fetch_run
from tests.runner.conftest import NOW, Connect, job_threads, load_action, make_run

T1 = THREAD_IDS["uncategorized_plain"]
DEMO_T = THREAD_IDS["priority_only"]  # the demo classifier files this one under finance
T2 = THREAD_IDS["priority_only"]
BODY = "SECRET BODY TEXT"

Conn = psycopg.AsyncConnection[Any]


class StubRunner:
    """A runner that records the specs it was given and then does what it is told."""

    def __init__(self, name: str = "stub", *, raises: Exception | None = None, status: str = "running") -> None:
        self.name = name
        self.raises = raises
        self.start_status = status
        self.specs: list[JobSpec] = []

    async def status(self) -> RunnerStatus:
        return RunnerStatus("connected", "callback")

    async def start(self, job: JobSpec) -> StartResult:
        self.specs.append(job)
        if self.raises is not None:
            raise self.raises
        return StartResult(session_url="https://claude.ai/code/s_1", status=self.start_status)  # type: ignore[arg-type]


async def start(
    conn: Conn,
    runner: Any,
    config: Config,
    *,
    action_key: str | None = "classify-emails",
    thread_ids: list[str] | None = None,
    kind: Any = "skill",
    args: JobArgs | None = None,
    rules: ClassificationRules | None = None,
) -> list[Run]:
    action = None if action_key is None else await load_action(conn, action_key)
    ids = thread_ids if thread_ids is not None else [T1]
    return await start_runs(
        conn, runner, kind=kind, action=action, thread_ids=ids, thread_inputs=job_threads(*ids, text=BODY),
        args=args, rules=rules, config=config, now=NOW,
    )  # fmt: skip


# ---------------------------------------------------------------- start_runs


async def test_start_creates_a_running_run_and_stores_no_text(conn: Conn, config: Config) -> None:
    runner = StubRunner()
    [run] = await start(conn, runner, config)
    assert run.status == "running" and run.session_url == "https://claude.ai/code/s_1"
    assert run.thread_ids == (T1,) and run.skill == "classify-emails" and run.id.startswith("run_")
    [spec] = runner.specs
    assert spec.run_id == run.id and spec.skill == "classify-emails" and spec.threads[0].text == BODY
    assert spec.callback_url == f"http://localhost:8000/api/agent/runs/{run.id}/result"
    assert hash_nonce(spec.nonce) == run.nonce_hash and spec.nonce not in json.dumps(run.args)
    cur = await conn.execute("select * from runs")
    dump = json.dumps(await cur.fetchall(), default=str)
    assert BODY not in dump and spec.nonce not in dump
    # the thread is claimed in the database
    cur = await conn.execute("select thread_id, active from run_threads where run_id = %s", (run.id,))
    assert [(r["thread_id"], r["active"]) for r in await cur.fetchall()] == [(T1, True)]


async def test_the_run_is_committed_before_the_fire_request(connect: Connect, config: Config) -> None:
    conn, other = await connect(), await connect()
    seen: list[str | None] = []

    class Peek(StubRunner):
        async def start(self, job: JobSpec) -> StartResult:
            run = await fetch_run(other, job.run_id)  # a second connection must already see it
            seen.append(None if run is None else run.status)
            return await super().start(job)

    await start(conn, Peek(), config)
    assert seen == ["firing"]


async def test_bulk_is_split_into_runs_of_50(conn: Conn, config: Config) -> None:
    ids = [f"thread_{i:03d}" for i in range(120)]
    runner = StubRunner()
    runs = await start(conn, runner, config, thread_ids=ids)
    assert [len(r.thread_ids) for r in runs] == [50, 50, 20] and len(runner.specs) == 3
    assert sorted(t for r in runs for t in r.thread_ids) == sorted(ids)
    assert MAX_THREADS_PER_RUN == 50


async def test_a_second_click_returns_the_existing_run(conn: Conn, config: Config) -> None:
    runner = StubRunner()
    [first] = await start(conn, runner, config)
    again = await start(conn, runner, config)
    assert [r.id for r in again] == [first.id] and len(runner.specs) == 1


async def test_overlap_starts_runs_only_for_the_new_threads(conn: Conn, config: Config) -> None:
    runner = StubRunner()
    [first] = await start(conn, runner, config, thread_ids=[T1])
    runs = await start(conn, runner, config, thread_ids=[T1, T2])
    assert {r.id for r in runs} >= {first.id} and len(runs) == 2
    assert next(r for r in runs if r.id != first.id).thread_ids == (T2,)


async def test_the_same_thread_with_another_action_is_a_separate_run(conn: Conn, config: Config) -> None:
    runner = StubRunner()
    [a] = await start(conn, runner, config, action_key="classify-emails")
    [b] = await start(conn, runner, config, action_key="organize-hierarchy")
    assert a.id != b.id


async def test_two_clicks_at_once_make_one_run(connect: Connect, config: Config) -> None:
    one, two = await connect(), await connect()
    runner = StubRunner()
    first, second = await asyncio.gather(start(one, runner, config), start(two, runner, config))
    assert {r.id for r in first} == {r.id for r in second} and len(first) == 1
    cur = await one.execute("select count(*) as n from runs")
    row = await cur.fetchone()
    assert row is not None and row["n"] == 1 and len(runner.specs) == 1


async def test_overlapping_bulk_requests_do_not_deadlock(connect: Connect, config: Config) -> None:
    one, two = await connect(), await connect()
    runner = StubRunner()
    ids = [f"thread_{i}" for i in range(10)]
    first, second = await asyncio.wait_for(
        asyncio.gather(
            start(one, runner, config, thread_ids=ids), start(two, runner, config, thread_ids=list(reversed(ids)))
        ),
        timeout=20,
    )
    distinct = {r.id: r for r in [*first, *second]}
    covered = sorted(t for r in distinct.values() for t in r.thread_ids)
    assert covered == sorted(ids)  # every thread is in exactly one run, however the race fell
    assert len(distinct) == len(runner.specs)


async def test_a_finished_run_frees_the_thread(conn: Conn, config: Config) -> None:
    runner = StubRunner()
    [first] = await start(conn, runner, config)
    await cancel_run(conn, first.id, now=NOW)
    await conn.commit()
    [second] = await start(conn, runner, config)
    assert second.id != first.id


async def test_needs_input_is_replaced_by_a_new_choice(conn: Conn, config: Config) -> None:
    run_id = await make_run(conn, "apply-to-jobs", [T1], status="needs_input")
    [new] = await start(conn, StubRunner(), config, action_key="apply-to-jobs", args=JobArgs(mode="full", jobs=("1",)))
    old = await fetch_run(conn, run_id)
    assert old is not None and old.status == "cancelled" and old.error_code == "superseded"
    assert new.id != run_id and new.status == "running"


async def test_apply_to_jobs_args_and_stop_and_ask(conn: Conn, config: Config) -> None:
    runner = StubRunner()
    [run] = await start(conn, runner, config, action_key="apply-to-jobs", args=JobArgs(mode="full"))
    assert run.args == {"mode": "full"}  # no job text or limits: JobArgs only
    assert runner.specs[0].args == {"mode": "full", "on_multiple": "stop_and_ask"}
    runner2 = StubRunner()
    await start(
        conn, runner2, config, action_key="apply-to-jobs", thread_ids=[T2], args=JobArgs(mode="full", jobs=("1", "2"))
    )
    assert runner2.specs[0].args == {"mode": "full", "jobs": ["1", "2"]}


async def test_rules_travel_in_the_spec_only(conn: Conn, config: Config) -> None:
    runner = StubRunner()
    rules = ClassificationRules(version=7, skill_synced_version=0, general="Be careful", categories=())
    await start(conn, runner, config, rules=rules)
    assert runner.specs[0].rules is not None and runner.specs[0].rules.version == 7
    assert "Be careful" in runner.specs[0].rules.text


async def test_list_skills_has_one_active_run(conn: Conn, config: Config) -> None:
    runner = StubRunner()
    [first] = await start(conn, runner, config, action_key=None, kind="list_skills", thread_ids=[])
    [again] = await start(conn, runner, config, action_key=None, kind="list_skills", thread_ids=[])
    assert first.id == again.id and first.skill is None and first.thread_ids == ()
    assert len(runner.specs) == 1 and runner.specs[0].skill is None and runner.specs[0].kind == "list_skills"


async def test_a_skill_run_needs_an_action(conn: Conn, config: Config) -> None:
    with pytest.raises(ValueError, match="action"):
        await start(conn, StubRunner(), config, action_key=None)


# ---------------------------------------------------------------- what the runner answers


async def test_a_timeout_leaves_the_run_unknown_and_is_not_retried(conn: Conn, config: Config) -> None:
    runner = StubRunner(raises=RunnerTimeout("slow"))
    [run] = await start(conn, runner, config)
    assert run.status == "unknown" and run.error_code == "timeout" and run.finished_at is not None
    assert len(runner.specs) == 1
    # a new click may start a fresh run: the unknown one no longer holds the thread
    [again] = await start(conn, StubRunner(), config)
    assert again.id != run.id and again.status == "running"


async def test_a_refusal_fails_the_run_frees_the_claim_and_is_502(conn: Conn, config: Config) -> None:
    runner = StubRunner(raises=RunnerUnavailable("Claude refused"))
    with pytest.raises(ApiError) as caught:
        await start(conn, runner, config)
    assert caught.value.status_code == 502 and caught.value.code == "runner_unavailable"
    cur = await conn.execute("select status, error_code, fired_at from runs")
    row = await cur.fetchone()
    assert row == {"status": "failed", "error_code": "runner_unavailable", "fired_at": None}
    [again] = await start(conn, StubRunner(), config)
    assert again.status == "running"


async def test_429_from_the_provider_is_fire_limit_with_retry_after(conn: Conn, config: Config) -> None:
    runner = StubRunner(raises=RunnerRateLimited(retry_after=90))
    with pytest.raises(ApiError) as caught:
        await start(conn, runner, config)
    assert caught.value.status_code == 429 and caught.value.code == "fire_limit"
    assert caught.value.headers["Retry-After"] == "90"


async def test_queued_for_the_local_runner(conn: Conn, config: Config) -> None:
    [run] = await start(conn, StubRunner(status="queued"), config)
    assert run.status == "queued" and run.active


async def test_an_unexpected_error_leaves_the_run_unknown(conn: Conn, config: Config) -> None:
    with pytest.raises(RuntimeError):
        await start(conn, StubRunner(raises=RuntimeError("bug")), config)
    cur = await conn.execute("select status from runs")
    assert [r["status"] for r in await cur.fetchall()] == ["unknown"]


# ---------------------------------------------------------------- the hourly cap


async def test_fires_per_hour_cap(conn: Conn, make_config: Callable[..., Config]) -> None:
    config = make_config(RUNNER_MODE="routine", RUNNER_MAX_FIRES_PER_HOUR="2")
    runner = StubRunner("routine")
    await start(conn, runner, config, thread_ids=["a"])
    await start(conn, runner, config, thread_ids=["b"])
    with pytest.raises(ApiError) as caught:
        await start(conn, runner, config, thread_ids=["c"])
    assert caught.value.status_code == 429 and caught.value.code == "fire_limit"
    assert 1 <= int(caught.value.headers["Retry-After"]) <= 3601
    assert len(runner.specs) == 2


async def test_a_bulk_that_would_pass_the_cap_starts_nothing(conn: Conn, make_config: Callable[..., Config]) -> None:
    config = make_config(RUNNER_MODE="routine", RUNNER_MAX_FIRES_PER_HOUR="2")
    runner = StubRunner("routine")
    with pytest.raises(ApiError):
        await start(conn, runner, config, thread_ids=[f"t{i}" for i in range(101)])  # three runs
    assert runner.specs == []
    cur = await conn.execute("select count(*) as n from runs")
    row = await cur.fetchone()
    assert row is not None and row["n"] == 0


async def test_fires_older_than_an_hour_do_not_count(conn: Conn, make_config: Callable[..., Config]) -> None:
    config = make_config(RUNNER_MODE="routine", RUNNER_MAX_FIRES_PER_HOUR="1")
    runner = StubRunner("routine")
    await start(conn, runner, config, thread_ids=["a"])
    await conn.execute("update runs set fired_at = %s", (NOW - timedelta(hours=1, seconds=1),))
    await conn.commit()
    await start(conn, runner, config, thread_ids=["b"])
    assert len(runner.specs) == 2


async def test_the_cap_applies_to_the_routine_runner_only(conn: Conn, make_config: Callable[..., Config]) -> None:
    config = make_config(RUNNER_MODE="local", RUNNER_MAX_FIRES_PER_HOUR="1")
    runner = StubRunner(status="queued")
    for t in "abc":
        await start(conn, runner, config, thread_ids=[t])
    assert len(runner.specs) == 3


# ---------------------------------------------------------------- reading: time-outs and demo delays


async def test_a_silent_run_becomes_unknown_after_the_time_out(conn: Conn, config: Config) -> None:
    run_id = await make_run(conn, "classify-emails", [T1])
    early = await get_run(conn, run_id, config=config, now=NOW + timedelta(minutes=19))
    assert early is not None and early.status == "running"
    late = await get_run(conn, run_id, config=config, now=NOW + timedelta(minutes=21))
    assert late is not None and late.status == "unknown" and late.error_code == "timeout"
    assert late.finished_at is not None and not late.active
    again = await get_run(conn, run_id, config=config, now=NOW + timedelta(minutes=22))
    assert again is not None and again.status == "unknown"


async def test_the_time_out_follows_the_setting(conn: Conn, make_config: Callable[..., Config]) -> None:
    config = make_config(RUN_TIMEOUT_MINUTES="5")
    run_id = await make_run(conn, "classify-emails", [T1])
    run = await get_run(conn, run_id, config=config, now=NOW + timedelta(minutes=6))
    assert run is not None and run.status == "unknown"


@pytest.mark.parametrize("status", ["needs_input", "completed", "failed", "cancelled"])
async def test_other_statuses_never_time_out(conn: Conn, config: Config, status: str) -> None:
    run_id = await make_run(conn, "classify-emails", [T1], status=status)
    run = await get_run(conn, run_id, config=config, now=NOW + timedelta(days=3))
    assert run is not None and run.status == status


async def test_a_queued_run_nobody_fetched_times_out(conn: Conn, config: Config) -> None:
    run_id = await make_run(conn, "classify-emails", [T1], status="queued")
    run = await get_run(conn, run_id, config=config, now=NOW + timedelta(hours=1))
    assert run is not None and run.status == "unknown"


async def test_a_missing_run_is_none(conn: Conn, config: Config) -> None:
    assert await get_run(conn, "run_nope", config=config, now=NOW) is None
    assert await cancel_run(conn, "run_nope", now=NOW) is None


async def test_demo_run_completes_after_the_delay_through_apply_run_result(
    conn: Conn, make_config: Callable[..., Config], gmail: FakeGmail
) -> None:
    config = make_config(RUNNER_MODE="demo")
    [run] = await start(conn, FakeRunner(), config, thread_ids=[DEMO_T])
    assert run.status == "running"
    too_soon = await get_run(conn, run.id, config=config, now=NOW + timedelta(seconds=2), gmail=gmail)
    assert too_soon is not None and too_soon.status == "running" and gmail.calls() == []
    done = await get_run(conn, run.id, config=config, now=NOW + timedelta(seconds=3), gmail=gmail)
    assert done is not None and done.status == "completed" and done.outcome is not None and done.outcome.applied == 1
    labels = {x.id: x.name for x in await gmail.list_labels()}
    assert {labels[i] for i in (await gmail.get_thread(DEMO_T, full=False)).label_ids} >= {"?finance"}
    again = await get_run(conn, run.id, config=config, now=NOW + timedelta(seconds=9), gmail=gmail)
    assert again is not None and again.status == "completed" and gmail.calls().count("modify_thread") == 1


async def test_canned_answers_are_never_applied_with_a_real_mailbox(
    conn: Conn, make_config: Callable[..., Config], gmail: FakeGmail
) -> None:
    """Start-up refuses GMAIL_MODE=real with RUNNER_MODE=demo; even if a config got through, reading applies nothing."""
    config = make_config(RUNNER_MODE="demo")
    [run] = await start(conn, FakeRunner(), config, thread_ids=[DEMO_T])
    real = config.model_copy(update={"gmail_mode": "real"})
    seen = await get_run(conn, run.id, config=real, now=NOW + timedelta(seconds=9), gmail=gmail)
    assert seen is not None and seen.status == "running" and "modify_thread" not in gmail.calls()


async def test_demo_polls_at_once_change_gmail_once(
    connect: Connect, make_config: Callable[..., Config], gmail: FakeGmail
) -> None:
    config = make_config(RUNNER_MODE="demo")
    one, two = await connect(), await connect()
    [run] = await start(one, FakeRunner(), config, thread_ids=[DEMO_T])
    later = NOW + timedelta(seconds=5)
    a, b = await asyncio.gather(
        get_run(one, run.id, config=config, now=later, gmail=gmail),
        get_run(two, run.id, config=config, now=later, gmail=gmail),
    )
    assert a is not None and b is not None and gmail.calls().count("modify_thread") == 1
    assert {a.status, b.status} <= {"completed", "applying"}


async def test_demo_list_skills_run_saves_the_names(conn: Conn, make_config: Callable[..., Config]) -> None:
    config = make_config(RUNNER_MODE="demo")
    [run] = await start(conn, FakeRunner(), config, action_key=None, kind="list_skills", thread_ids=[])
    done = await get_run(conn, run.id, config=config, now=NOW + timedelta(seconds=4))
    assert done is not None and done.status == "completed"
    cur = await conn.execute("select count(*) as n from skills where source = 'runner'")
    row = await cur.fetchone()
    assert row is not None and row["n"] == 2


async def test_non_demo_runs_are_not_completed_by_reading(conn: Conn, config: Config) -> None:
    run_id = await make_run(conn, "classify-emails", [T1])
    run = await get_run(conn, run_id, config=config, now=NOW + timedelta(seconds=30))
    assert run is not None and run.status == "running"


# ---------------------------------------------------------------- list and cancel


async def test_list_runs_newest_first_active_filter_and_limit(conn: Conn, config: Config) -> None:
    a = await make_run(conn, "classify-emails", [T1], created_at=NOW)
    b = await make_run(conn, "organize-hierarchy", [T1], created_at=NOW + timedelta(minutes=1))
    c = await make_run(conn, "list-job-postings", [T1], status="completed", created_at=NOW + timedelta(minutes=2))
    now = NOW + timedelta(minutes=3)
    assert [r.id for r in await list_runs(conn, active_only=False, config=config, now=now)] == [c, b, a]
    assert [r.id for r in await list_runs(conn, active_only=True, config=config, now=now)] == [b, a]
    assert [r.id for r in await list_runs(conn, active_only=False, config=config, now=now, limit=2)] == [c, b]


async def test_list_runs_applies_time_outs(conn: Conn, config: Config) -> None:
    run_id = await make_run(conn, "classify-emails", [T1])
    assert await list_runs(conn, active_only=True, config=config, now=NOW + timedelta(hours=1)) == []
    run = await get_run(conn, run_id, config=config, now=NOW + timedelta(hours=1))
    assert run is not None and run.status == "unknown"


async def test_cancel_stops_waiting_and_frees_the_thread(conn: Conn, config: Config) -> None:
    run_id = await make_run(conn, "classify-emails", [T1])
    run = await cancel_run(conn, run_id, now=NOW)
    assert run is not None and run.status == "cancelled" and run.finished_at is not None
    cur = await conn.execute("select active from run_threads where run_id = %s", (run_id,))
    assert [r["active"] for r in await cur.fetchall()] == [False]


@pytest.mark.parametrize("status", ["applying", "completed", "failed"])
async def test_cancel_leaves_applying_and_finished_runs_alone(conn: Conn, status: str) -> None:
    run_id = await make_run(conn, "classify-emails", [T1], status=status)
    run = await cancel_run(conn, run_id, now=NOW)
    assert run is not None and run.status == status


async def test_a_cancelled_run_takes_no_result(conn: Conn, config: Config, gmail: FakeGmail) -> None:
    run_id = await make_run(conn, "classify-emails", [T1], nonce="n")
    await cancel_run(conn, run_id, now=NOW)
    with pytest.raises(ApiError) as caught:
        await claim_run_for_result(conn, run_id, "n", now=NOW)
    assert caught.value.status_code == 409


# ---------------------------------------------------------------- the local runner's queue


async def test_next_queued_job_hands_out_one_job_and_marks_it_running(
    conn: Conn, make_config: Callable[..., Config]
) -> None:
    config = make_config(RUNNER_MODE="local")
    await conn.execute(
        "insert into threads_cache (id, subject, sender, last_date, last_message_id, last_from_owner, label_ids, history_id)"
        " values (%s, 'Cached subject', 'a@example.com', %s, 'm1', true, '{}', '1')",
        (T1, NOW),
    )
    await conn.commit()
    [run] = await start(conn, StubRunner(status="queued"), config)
    first_hash = run.nonce_hash
    spec = await next_queued_job(conn, config=config, now=NOW)
    assert spec is not None and spec.run_id == run.id and spec.kind == "skill" and spec.skill == "classify-emails"
    assert spec.threads[0].subject == "Cached subject" and spec.threads[0].last_message_from_owner
    assert spec.threads[0].text is None  # email text is never stored, so the local session reads the thread itself
    assert spec.rules is not None and spec.delivery == "callback"
    assert spec.callback_url == f"http://localhost:8000/api/agent/runs/{run.id}/result"
    running = await fetch_run(conn, run.id)
    assert running is not None and running.status == "running" and running.nonce_hash != first_hash
    assert hash_nonce(spec.nonce) == running.nonce_hash
    assert await next_queued_job(conn, config=config, now=NOW) is None  # handed out once
    # the new nonce is the one that works
    assert (await claim_run_for_result(conn, run.id, spec.nonce, now=NOW)).id == run.id


async def test_two_local_runners_never_get_the_same_job(connect: Connect, make_config: Callable[..., Config]) -> None:
    config = make_config(RUNNER_MODE="local")
    one, two = await connect(), await connect()
    await make_run(one, "classify-emails", [T1], status="queued")
    results = await asyncio.gather(
        next_queued_job(one, config=config, now=NOW), next_queued_job(two, config=config, now=NOW)
    )
    assert sum(r is not None for r in results) == 1


async def test_queue_order_and_other_modes(conn: Conn, make_config: Callable[..., Config]) -> None:
    config = make_config(RUNNER_MODE="local")
    later = await make_run(conn, "organize-hierarchy", [T1], status="queued", created_at=NOW + timedelta(minutes=1))
    earlier = await make_run(conn, "classify-emails", [T2], status="queued", created_at=NOW)
    first = await next_queued_job(conn, config=config, now=NOW)
    second = await next_queued_job(conn, config=config, now=NOW)
    assert first is not None and second is not None and (first.run_id, second.run_id) == (earlier, later)
    other = make_config(RUNNER_MODE="routine")
    await make_run(conn, "list-job-postings", [T1], status="queued")
    assert await next_queued_job(conn, config=other, now=NOW) is None


async def test_queued_apply_to_jobs_asks_when_several(conn: Conn, make_config: Callable[..., Config]) -> None:
    config = make_config(RUNNER_MODE="local")
    [run] = await start(
        conn, StubRunner(status="queued"), config, action_key="apply-to-jobs", args=JobArgs(mode="full", threshold=8)
    )
    spec = await next_queued_job(conn, config=config, now=NOW)
    assert spec is not None and spec.run_id == run.id and spec.args == {"mode": "full", "threshold": 8}
    [run2] = await start(
        conn,
        StubRunner(status="queued"),
        config,
        action_key="apply-to-jobs",
        thread_ids=[T2],
        args=JobArgs(mode="full"),
    )
    spec2 = await next_queued_job(conn, config=config, now=NOW)
    assert spec2 is not None and spec2.run_id == run2.id and spec2.args["on_multiple"] == "stop_and_ask"


# ---------------------------------------------------------------- the whole path


async def test_start_then_callback_completes_the_run(conn: Conn, config: Config, gmail: FakeGmail) -> None:
    from app.runner.base import ClassifyItem, ClassifyResult, RunResultPayload

    runner = StubRunner()
    [run] = await start(conn, runner, config)
    nonce = runner.specs[0].nonce
    claimed = await claim_run_for_result(conn, run.id, nonce, now=NOW)
    payload = RunResultPayload("completed", result=ClassifyResult((ClassifyItem(T1, "news", "r"),)))
    done = await apply_run_result(conn, claimed, payload, gmail=gmail, config=config, now=NOW)
    assert done.status == "completed"
    [again] = await start(conn, StubRunner(), config)  # the thread is free for a new run
    assert again.id != run.id
