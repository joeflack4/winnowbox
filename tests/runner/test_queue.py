"""The run queue (``app/runner/dispatch.py``): the two caps, what moves the queue, claims and accounts."""

from __future__ import annotations

import asyncio
from collections.abc import Callable
from datetime import timedelta
from typing import Any
from uuid import uuid4

from app.core.config import Config
from app.core.db import UserConnection
from app.core.seed import seed
from app.runner.dispatch import drain
from app.runner.service import cancel_run, start_runs
from app.runner.store import fetch_run
from tests.pgfixtures import system_connect
from tests.runner.conftest import NOW, Connect, job_threads, load_action, make_run
from tests.runner.test_service import Conn, StubRunner


async def click(conn: Conn, runner: StubRunner, config: Config, *ids: str) -> list[str]:
    """One run per thread, as the per-email actions do. Returns the run IDs in click order."""
    action = await load_action(conn, "organize-hierarchy")
    out: list[str] = []
    for n, thread_id in enumerate(ids):
        [run] = await start_runs(
            conn, runner, kind="skill", action=action, thread_ids=[thread_id],
            thread_inputs=job_threads(thread_id), args=None, rules=None, config=config,
            now=NOW + timedelta(seconds=n),
        )  # fmt: skip
        out.append(run.id)
    return out


async def statuses(conn: Conn, ids: list[str]) -> list[str]:
    found = [await fetch_run(conn, i) for i in ids]
    await conn.commit()
    return [run.status for run in found if run is not None]


async def test_a_big_batch_is_accepted_capped_and_drained_as_runs_finish(
    conn: Conn, make_config: Callable[..., Config]
) -> None:
    config = make_config(RUNNER_MODE="routine", RUNNER_MAX_CONCURRENT_RUNS="2")
    runner = StubRunner("routine")
    ids = await click(conn, runner, config, *[f"t{n:02d}" for n in range(30)])  # nothing is refused
    assert await statuses(conn, ids) == ["running"] * 2 + ["queued"] * 28 and len(runner.specs) == 2
    await cancel_run(conn, ids[0], now=NOW)
    await conn.commit()
    await drain(conn, runner, config=config, now=NOW + timedelta(minutes=1))
    assert (await statuses(conn, ids[:4])) == ["cancelled", "running", "running", "queued"]
    later = runner.specs[-1]
    assert later.run_id == ids[2] and later.threads[0].id == "t02" and later.threads[0].text is None
    # A run that never reports (or a crash between claim and fire) gives its slot back; queued runs never expire.
    await conn.execute("update runs set status = 'firing' where id = %s", (ids[1],))
    await conn.commit()
    await drain(conn, runner, config=config, now=NOW + timedelta(minutes=10))
    assert await statuses(conn, ids[1:5]) == ["unknown", "running", "running", "queued"]
    assert [s.run_id for s in runner.specs].count(ids[1]) == 1  # never fired again


async def test_runs_waiting_for_an_answer_hold_no_slot(conn: Conn, make_config: Callable[..., Config]) -> None:
    config = make_config(RUNNER_MODE="routine", RUNNER_MAX_CONCURRENT_RUNS="2")
    for thread_id in ("a", "b"):  # as many questions as the cap, none answered
        await make_run(conn, "organize-hierarchy", [thread_id], status="needs_input")
    queued = await make_run(conn, "organize-hierarchy", ["c"], status="queued")
    runner = StubRunner("routine")
    await drain(conn, runner, config=config, now=NOW)
    assert await statuses(conn, [queued]) == ["running"] and [s.run_id for s in runner.specs] == [queued]


async def test_queued_runs_wait_for_room_in_the_hour(conn: Conn, make_config: Callable[..., Config]) -> None:
    config = make_config(RUNNER_MODE="routine", RUNNER_MAX_FIRES_PER_HOUR="2")
    runner = StubRunner("routine")
    ids = await click(conn, runner, config, "a", "b", "c")
    for run_id in ids[:2]:  # both slots free again, but the hour is used up
        await cancel_run(conn, run_id, now=NOW)
    await conn.commit()
    await drain(conn, runner, config=config, now=NOW + timedelta(minutes=30))
    assert (await statuses(conn, ids))[2] == "queued" and len(runner.specs) == 2
    await drain(conn, runner, config=config, now=NOW + timedelta(hours=1, seconds=5))
    assert (await statuses(conn, ids))[2] == "running" and len(runner.specs) == 3


async def test_drains_at_once_never_fire_twice_or_pass_the_cap(
    connect: Connect, make_config: Callable[..., Config]
) -> None:
    config = make_config(RUNNER_MODE="routine", RUNNER_MAX_CONCURRENT_RUNS="3")
    conns = [await connect() for _ in range(4)]
    ids = [
        await make_run(conns[0], "organize-hierarchy", [f"t{n}"], status="queued", created_at=NOW) for n in range(10)
    ]
    runner = StubRunner("routine")
    await asyncio.gather(*(drain(c, runner, config=config, now=NOW) for c in conns))
    fired = [s.run_id for s in runner.specs]
    assert len(fired) == 3 == len(set(fired))
    assert (await statuses(conns[0], ids)).count("queued") == 7


async def test_each_account_has_its_own_queue_and_never_fires_anothers(
    dsn: str, conn: Conn, make_config: Callable[..., Config]
) -> None:
    config = make_config(RUNNER_MODE="routine", RUNNER_MAX_CONCURRENT_RUNS="1")
    other_id = uuid4()
    async with await system_connect(dsn) as system:
        await system.execute("insert into users (id, email) values (%s, 'other@example.com')", (other_id,))
    other: Any = await UserConnection.open_for(dsn, other_id)
    try:
        await seed(other)
        await other.commit()
        mine_runner, theirs_runner = StubRunner("routine"), StubRunner("routine")
        mine = await click(conn, mine_runner, config, "a", "b")
        # my busy slot doesn't hold theirs back, and my limit of 1 isn't theirs (a sample account's is 5)
        theirs = await click(other, theirs_runner, config, "c", "d", "e", "f", "g", "h")
        assert await statuses(conn, mine) == ["running", "queued"]
        assert await statuses(other, theirs) == ["running"] * 5 + ["queued"]
        await cancel_run(other, theirs[0], now=NOW)
        await other.commit()
        await drain(other, theirs_runner, config=config, now=NOW)
        assert [s.run_id for s in theirs_runner.specs] == theirs and [s.run_id for s in mine_runner.specs] == mine[:1]
        assert await statuses(conn, mine) == ["running", "queued"]
    finally:
        await other.close()
