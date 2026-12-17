"""Idempotency: sequential cases, and real concurrency over two database connections."""

from __future__ import annotations

import asyncio
import json
from datetime import UTC, datetime, timedelta
from uuid import UUID, uuid4

import pytest

from app.core.errors import ApiError
from app.core.idempotency import StoredResponse, purge_old_keys, run_idempotent

from .conftest import Conn, connect

T0 = datetime(2031, 5, 5, 12, 0, tzinfo=UTC)
BODY = json.dumps({"thread_ids": ["t1"]}).encode()


class Counter:
    """A handler that counts calls and returns a body-free answer."""

    def __init__(self, delay: float = 0.0) -> None:
        self.calls = 0
        self.delay = delay

    async def __call__(self) -> StoredResponse:
        self.calls += 1
        await asyncio.sleep(self.delay)
        return StoredResponse(200, {"results": [{"thread_id": "t1", "status": "ok"}], "call": self.calls})


async def run(
    conn: Conn, key: UUID | None, handler: Counter, *, route: str = "POST /api/threads/archive", body: bytes = BODY
) -> StoredResponse:
    return await run_idempotent(conn, key=key, route=route, request_body=body, handler=handler, now=T0)


async def test_missing_key_is_refused_and_handler_not_called(conn: Conn) -> None:
    h = Counter()
    with pytest.raises(ApiError) as e:
        await run(conn, None, h)
    assert (e.value.status_code, e.value.code) == (422, "idempotency_key_missing")
    assert h.calls == 0


async def test_repeat_returns_the_first_answer(conn: Conn) -> None:
    h, key = Counter(), uuid4()
    first = await run(conn, key, h)
    second = await run(conn, key, h)
    assert h.calls == 1
    assert first == second == StoredResponse(200, {"results": [{"thread_id": "t1", "status": "ok"}], "call": 1})


async def test_answer_is_committed_for_other_connections(conn: Conn, conn2: Conn) -> None:
    key = uuid4()
    await run(conn, key, Counter())
    h2 = Counter()
    assert (await run(conn2, key, h2)).status_code == 200 and h2.calls == 0


async def test_stored_answer_may_have_no_body(conn: Conn) -> None:
    key = uuid4()

    async def handler() -> StoredResponse:
        return StoredResponse(204, None)

    first = await run_idempotent(conn, key=key, route="r", request_body=b"", handler=handler, now=T0)
    second = await run_idempotent(conn, key=key, route="r", request_body=b"", handler=handler, now=T0)
    assert first == second == StoredResponse(204, None)


async def test_same_key_other_body_or_route_is_422(conn: Conn) -> None:
    h, key = Counter(), uuid4()
    await run(conn, key, h)
    for kwargs in ({"body": b'{"thread_ids": ["t2"]}'}, {"route": "POST /api/threads/trash"}):
        with pytest.raises(ApiError) as e:
            await run(conn, key, h, **kwargs)
        assert (e.value.status_code, e.value.code) == (422, "idempotency_key_reused")
    assert h.calls == 1


async def test_different_keys_run_separately(conn: Conn) -> None:
    h = Counter()
    await run(conn, uuid4(), h)
    await run(conn, uuid4(), h)
    assert h.calls == 2


async def test_request_body_is_never_stored(conn: Conn) -> None:
    key = uuid4()
    secret = b'{"text": "a private sentence"}'
    await run(conn, key, Counter(), body=secret)
    cur = await conn.execute("select * from idempotency_keys where key = %s", (key,))
    row = await cur.fetchone()
    assert row is not None and "private" not in json.dumps(row, default=str)


async def test_api_error_removes_the_claim_and_rolls_back_handler_writes(conn: Conn, conn2: Conn) -> None:
    key = uuid4()

    async def failing() -> StoredResponse:
        await conn.execute("insert into settings (key, value) values ('leak', '1')")
        raise ApiError(422, "validation_error", "bad")

    with pytest.raises(ApiError):
        await run_idempotent(conn, key=key, route="r", request_body=b"", handler=failing, now=T0)
    cur = await conn2.execute(
        "select (select count(*) from idempotency_keys where key = %s) as k, (select count(*) from settings where key = 'leak') as s",
        (key,),
    )
    row = await cur.fetchone()
    assert row == {"k": 0, "s": 0}
    h = Counter()  # the owner may try again with the same key
    assert (await run_idempotent(conn, key=key, route="r", request_body=b"", handler=h, now=T0)).status_code == 200
    assert h.calls == 1


async def test_unexpected_error_keeps_the_key_and_never_runs_again(conn: Conn) -> None:
    key = uuid4()
    calls = 0

    async def broken() -> StoredResponse:
        nonlocal calls
        calls += 1
        raise RuntimeError("something with private text")

    with pytest.raises(RuntimeError):
        await run_idempotent(conn, key=key, route="r", request_body=b"", handler=broken, now=T0)
    again = await run_idempotent(conn, key=key, route="r", request_body=b"", handler=broken, now=T0)
    assert calls == 1
    assert again.status_code == 500 and again.body is not None
    assert "private" not in json.dumps(again.body)


async def test_handler_writes_commit_with_the_stored_answer(conn: Conn, conn2: Conn) -> None:
    key = uuid4()

    async def handler() -> StoredResponse:
        await conn.execute("insert into settings (key, value) values ('kept', '1')")
        return StoredResponse(200, {"ok": True})

    await run_idempotent(conn, key=key, route="r", request_body=b"", handler=handler, now=T0)
    cur = await conn2.execute("select count(*) as n from settings where key = 'kept'")
    row = await cur.fetchone()
    assert row == {"n": 1}


async def test_second_connection_sees_in_flight_while_first_is_running(conn: Conn, conn2: Conn) -> None:
    key = uuid4()
    started, release = asyncio.Event(), asyncio.Event()
    calls = 0

    async def slow() -> StoredResponse:
        nonlocal calls
        calls += 1
        started.set()
        await release.wait()
        return StoredResponse(200, {"done": True})

    first = asyncio.create_task(run_idempotent(conn, key=key, route="r", request_body=b"x", handler=slow, now=T0))
    await started.wait()
    with pytest.raises(ApiError) as e:
        await run_idempotent(conn2, key=key, route="r", request_body=b"x", handler=slow, now=T0)
    assert (e.value.status_code, e.value.code) == (409, "idempotency_in_flight")
    release.set()
    assert (await first).body == {"done": True}
    replay = await run_idempotent(conn2, key=key, route="r", request_body=b"x", handler=slow, now=T0)
    assert replay.body == {"done": True} and calls == 1


async def test_in_flight_with_another_body_is_reported_as_reuse(conn: Conn, conn2: Conn) -> None:
    key = uuid4()
    started, release = asyncio.Event(), asyncio.Event()

    async def slow() -> StoredResponse:
        started.set()
        await release.wait()
        return StoredResponse(200, None)

    first = asyncio.create_task(run_idempotent(conn, key=key, route="r", request_body=b"a", handler=slow, now=T0))
    await started.wait()
    with pytest.raises(ApiError) as e:
        await run_idempotent(conn2, key=key, route="r", request_body=b"b", handler=slow, now=T0)
    assert e.value.code == "idempotency_key_reused"
    release.set()
    await first


@pytest.mark.parametrize("racers", [2, 6])
async def test_simultaneous_requests_run_the_handler_once(dsn: str, racers: int) -> None:
    """Real connections, started at the same moment: exactly one handler call."""
    key = uuid4()
    h = Counter(delay=0.3)
    gate = asyncio.Event()

    async def racer() -> str:
        c = await connect(dsn)
        try:
            await gate.wait()
            try:
                r = await run_idempotent(c, key=key, route="r", request_body=b"x", handler=h, now=T0)
                return f"ok:{r.status_code}"
            except ApiError as e:
                return str(e.code)
        finally:
            await c.close()

    tasks = [asyncio.create_task(racer()) for _ in range(racers)]
    await asyncio.sleep(0.2)  # let every task connect
    gate.set()
    outcomes = await asyncio.gather(*tasks)
    assert h.calls == 1
    assert outcomes.count("ok:200") >= 1
    assert all(o in ("ok:200", "idempotency_in_flight") for o in outcomes)


async def test_purge_removes_keys_older_than_48_hours(conn: Conn) -> None:
    old, new = uuid4(), uuid4()
    await conn.execute(
        "insert into idempotency_keys (key, route, request_hash, status, created_at) values (%s, 'r', 'h', 'done', %s)",
        (old, T0 - timedelta(hours=49)),
    )
    await conn.execute(
        "insert into idempotency_keys (key, route, request_hash, status, created_at) values (%s, 'r', 'h', 'done', %s)",
        (new, T0 - timedelta(hours=47)),
    )
    assert await purge_old_keys(conn, now=T0) == 1
    cur = await conn.execute("select key from idempotency_keys")
    assert [r["key"] for r in await cur.fetchall()] == [new]
