"""The database rule behind "one active run per thread and action" (migrations/0001_init.sql)."""

from __future__ import annotations

import asyncio
from uuid import UUID

import psycopg.errors
import pytest

from app.domain.models import ACTIVE_RUN_STATUSES

from .conftest import Conn, connect

ALL_STATUSES = ("queued", "firing", "running", "needs_input", "applying", "completed", "failed", "unknown", "cancelled")


async def action_id(conn: Conn, key: str = "classify-emails") -> UUID:
    cur = await conn.execute("select id from actions where seed_key = %s", (key,))
    row = await cur.fetchone()
    assert row is not None
    return row["id"]  # type: ignore[no-any-return]


async def new_run(conn: Conn, run_id: str, action: UUID, threads: list[str], status: str = "firing") -> None:
    """What WP4's start_runs does in one transaction: the run, then its thread rows (sorted)."""
    await conn.execute(
        "insert into runs (id, action_id, kind, status, thread_ids, nonce_hash) values (%s, %s, 'skill', %s, %s, 'h')",
        (run_id, action, status, sorted(threads)),
    )
    for t in sorted(threads):
        await conn.execute(
            "insert into run_threads (run_id, thread_id, action_id) values (%s, %s, %s)", (run_id, t, action)
        )


async def active_runs(conn: Conn, action: UUID, thread: str) -> list[str]:
    cur = await conn.execute(
        "select run_id from run_threads where action_id = %s and thread_id = %s and active", (action, thread)
    )
    return [r["run_id"] for r in await cur.fetchall()]


async def test_second_active_run_for_same_thread_and_action_is_refused(conn: Conn) -> None:
    a = await action_id(conn)
    await new_run(conn, "run_1", a, ["t1", "t2"])
    await conn.commit()
    with pytest.raises(psycopg.errors.UniqueViolation, match="run_threads_one_active"):
        await new_run(conn, "run_2", a, ["t2", "t3"])
    await conn.rollback()
    assert await active_runs(conn, a, "t2") == ["run_1"]  # the existing run is what the second click returns
    assert await active_runs(conn, a, "t3") == []  # the failed bulk run left nothing behind


async def test_same_thread_with_another_action_or_another_thread_is_fine(conn: Conn) -> None:
    a, b = await action_id(conn), await action_id(conn, "list-job-postings")
    await new_run(conn, "run_1", a, ["t1"])
    await new_run(conn, "run_2", b, ["t1"])
    await new_run(conn, "run_3", a, ["t2"])
    await conn.commit()


@pytest.mark.parametrize("status", [s for s in ALL_STATUSES if s not in ACTIVE_RUN_STATUSES])
async def test_leaving_the_active_set_releases_the_threads(conn: Conn, status: str) -> None:
    a = await action_id(conn)
    await new_run(conn, "run_1", a, ["t1", "t2"])
    await conn.execute("update runs set status = %s where id = 'run_1'", (status,))
    assert await active_runs(conn, a, "t1") == [] == await active_runs(conn, a, "t2")
    await new_run(conn, "run_2", a, ["t1", "t2"])  # a new run may start
    await conn.commit()
    assert await active_runs(conn, a, "t1") == ["run_2"]


@pytest.mark.parametrize("status", sorted(ACTIVE_RUN_STATUSES))
async def test_moving_between_active_statuses_keeps_the_claim(conn: Conn, status: str) -> None:
    a = await action_id(conn)
    await new_run(conn, "run_1", a, ["t1"], status="queued")
    await conn.execute("update runs set status = %s where id = 'run_1'", (status,))
    assert await active_runs(conn, a, "t1") == ["run_1"]


async def test_thread_rows_of_an_already_finished_run_are_inactive(conn: Conn) -> None:
    a = await action_id(conn)
    await new_run(conn, "run_1", a, ["t1"], status="completed")
    assert await active_runs(conn, a, "t1") == []
    await new_run(conn, "run_2", a, ["t1"])  # not blocked by the finished one


async def test_sql_active_list_matches_the_python_constant(conn: Conn) -> None:
    a = await action_id(conn)
    for i, status in enumerate(ALL_STATUSES):
        await new_run(conn, f"run_{i}", a, [f"t{i}"], status=status)
        expected = status in ACTIVE_RUN_STATUSES
        assert bool(await active_runs(conn, a, f"t{i}")) is expected, status


async def test_deleting_a_run_deletes_its_thread_rows(conn: Conn) -> None:
    a = await action_id(conn)
    await new_run(conn, "run_1", a, ["t1"])
    await conn.execute("delete from runs where id = 'run_1'")
    cur = await conn.execute("select count(*) as n from run_threads")
    assert await cur.fetchone() == {"n": 0}


async def test_two_real_connections_cannot_both_claim_a_thread(dsn: str) -> None:
    """Both insert before either commits: one waits on the unique index, then fails."""
    c1, c2 = await connect(dsn), await connect(dsn)
    try:
        a = await action_id(c1)
        await c1.commit()
        await new_run(c1, "run_1", a, ["t1", "t2"])  # uncommitted
        second = asyncio.create_task(new_run(c2, "run_2", a, ["t2", "t3"]))
        await asyncio.sleep(0.3)
        assert not second.done()  # waiting for run_1's transaction
        await c1.commit()
        with pytest.raises(psycopg.errors.UniqueViolation):
            await second
        await c2.rollback()
        assert await active_runs(c2, a, "t2") == ["run_1"]
    finally:
        await c1.close()
        await c2.close()


async def test_many_concurrent_clicks_on_one_thread_create_one_active_run(dsn: str) -> None:
    async def click(i: int) -> bool:
        c = await connect(dsn)
        try:
            a = await action_id(c)
            try:
                await new_run(c, f"run_{i}", a, ["t1"])
                await c.commit()
                return True
            except psycopg.errors.UniqueViolation:
                await c.rollback()
                return False
        finally:
            await c.close()

    results = await asyncio.gather(*(click(i) for i in range(8)))
    assert results.count(True) == 1


async def test_overlapping_bulk_runs_with_sorted_ids_never_deadlock(dsn: str) -> None:
    async def bulk(i: int, threads: list[str]) -> str:
        c = await connect(dsn)
        try:
            a = await action_id(c)
            try:
                await new_run(c, f"run_{i}", a, threads)
                await c.commit()
                return "started"
            except psycopg.errors.UniqueViolation:
                await c.rollback()
                return "exists"
        finally:
            await c.close()

    sets = [["t1", "t2", "t3", "t4"], ["t4", "t3", "t2", "t1"], ["t2", "t4"], ["t3", "t1"], ["t9"]]
    results = await asyncio.gather(*(bulk(i, s) for i, s in enumerate(sets)))
    assert results[-1] == "started"
    assert results.count("started") >= 2  # the disjoint ones win; no DeadlockDetected was raised
