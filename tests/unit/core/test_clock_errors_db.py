"""Clock, error handlers and the database helper."""

from __future__ import annotations

from collections.abc import Iterator
from datetime import UTC, datetime, timedelta, timezone

import pytest
from fastapi import FastAPI, HTTPException
from fastapi.testclient import TestClient
from pydantic import BaseModel

from app.core import clock
from app.core.db import OWNER_ID, Database
from app.core.errors import ApiError, install_error_handlers

from .conftest import Conn


@pytest.fixture(autouse=True)
def _reset_clock() -> Iterator[None]:
    yield
    clock.set_now(None)


def test_clock_real_and_frozen() -> None:
    assert abs(clock.now() - datetime.now(UTC)) < timedelta(seconds=5)
    assert clock.now().tzinfo is not None
    t = datetime(2030, 1, 2, 3, 4, 5, tzinfo=timezone(timedelta(hours=2)))
    clock.set_now(t)
    assert clock.now() == t and clock.now().utcoffset() == timedelta(0)
    clock.set_now(None)
    assert clock.now().year != 2030


def test_clock_refuses_naive_time() -> None:
    with pytest.raises(ValueError, match="timezone"):
        clock.set_now(datetime(2030, 1, 1))


class Body(BaseModel):
    n: int


def make_app() -> FastAPI:
    app = FastAPI()

    @app.get("/api/api-error")
    async def api_error() -> None:
        raise ApiError(429, "rate_limited", "Slow down", headers={"Retry-After": "7"})

    @app.get("/api/http-error")
    async def http_error() -> None:
        raise HTTPException(status_code=403, detail="secret detail")

    @app.get("/api/boom")
    async def boom() -> None:
        raise RuntimeError("private text: owner@example.com")

    @app.post("/api/body")
    async def body(b: Body) -> None:
        return None

    install_error_handlers(app)
    return app


def test_api_error_shape_and_headers() -> None:
    r = TestClient(make_app()).get("/api/api-error")
    assert r.status_code == 429
    assert r.json() == {"error": {"code": "rate_limited", "message": "Slow down"}}
    assert r.headers["retry-after"] == "7"


def test_validation_error_is_422_without_input_values() -> None:
    r = TestClient(make_app()).post("/api/body", json={"n": "hunter2-not-a-number"})
    assert r.status_code == 422
    assert r.json()["error"]["code"] == "validation_error"
    assert "hunter2" not in r.text and "body.n" in r.json()["error"]["message"]


def test_http_errors_are_mapped_without_details() -> None:
    c = TestClient(make_app())
    r = c.get("/api/missing")
    assert r.status_code == 404 and r.json()["error"]["code"] == "not_found"
    r = c.get("/api/http-error")
    assert r.status_code == 403 and "secret detail" not in r.text
    assert c.post("/api/api-error").status_code == 405


def test_unhandled_error_is_500_with_no_trace() -> None:
    r = TestClient(make_app(), raise_server_exceptions=False).get("/api/boom")
    assert r.status_code == 500
    assert r.json() == {"error": {"code": "internal_error", "message": "Something went wrong"}}
    assert "owner@example.com" not in r.text


def test_unhandled_error_is_logged_as_error_with_frames_but_no_message(caplog: pytest.LogCaptureFixture) -> None:
    """Error Reporting needs a traceback; email content must never reach it (message, locals, request)."""
    import json

    TestClient(make_app(), raise_server_exceptions=False).get("/api/boom", headers={"x-secret": "BODY-SECRET"})
    recs = [rec for rec in caplog.records if rec.name == "winnowbox.errors.report"]
    assert recs and recs[-1].levelname == "ERROR"
    payload = json.loads(recs[-1].getMessage())
    assert payload["severity"] == "ERROR"
    assert "Traceback (most recent call last):" in payload["message"] and '  File "' in payload["message"]
    assert "owner@example.com" not in payload["message"] and "BODY-SECRET" not in payload["message"]


async def test_database_commits_on_success_and_rolls_back_on_error(dsn: str) -> None:
    db = Database(dsn)
    async with db.connection(OWNER_ID) as c:
        await c.execute("insert into settings (key, value) values ('t1', '1')")
    with pytest.raises(RuntimeError):
        await _insert_then_fail(db)
    async with db.connection(OWNER_ID) as c:
        cur = await c.execute("select key from settings where key in ('t1', 't2')")
        assert [r["key"] for r in await cur.fetchall()] == ["t1"]  # dict rows, prepared statements off
    assert "postgres" not in repr(db)


async def _insert_then_fail(db: Database) -> None:
    async with db.connection(OWNER_ID) as c:
        await c.execute("insert into settings (key, value) values ('t2', '2')")
        raise RuntimeError("fail")


async def test_database_bounds_open_connections(dsn: str) -> None:
    db = Database(dsn, max_connections=1)
    async with db.connection(OWNER_ID) as first:
        import asyncio

        waiter = asyncio.create_task(_one(db))
        await asyncio.sleep(0.2)
        assert not waiter.done()  # blocked on the semaphore
        await first.execute("select 1")
    assert await waiter == 1


async def _one(db: Database) -> int:
    async with db.connection(OWNER_ID) as c:
        cur = await c.execute("select 1 as x")
        row = await cur.fetchone()
        assert row is not None
        return int(row["x"])


async def test_conn_fixture_is_dict_rows(conn: Conn) -> None:
    cur = await conn.execute("select 1 as x")
    assert await cur.fetchone() == {"x": 1}


async def test_get_conn_dependency_commits_on_success_and_rolls_back_on_api_error(dsn: str) -> None:
    from typing import Any

    from fastapi import Depends, Request
    from fastapi.testclient import TestClient
    from psycopg import AsyncConnection

    from app.core.auth import act_as_owner
    from app.core.db import get_conn

    app = make_app()

    @app.post("/api/ok")
    async def ok(conn: AsyncConnection[Any] = Depends(get_conn)) -> None:  # noqa: B008
        await conn.execute("insert into settings (key, value) values ('via-dep-ok', '1')")

    @app.post("/api/fail")
    async def fail(conn: AsyncConnection[Any] = Depends(get_conn)) -> None:  # noqa: B008
        await conn.execute("insert into settings (key, value) values ('via-dep-fail', '1')")
        raise ApiError(422, "validation_error", "no")

    app.state.pool = Database(dsn)

    @app.middleware("http")
    async def owner(request: Request, call_next: Any) -> Any:
        act_as_owner(request)
        return await call_next(request)

    client = TestClient(app)
    assert client.post("/api/ok").status_code == 200
    assert client.post("/api/fail").status_code == 422
    async with app.state.pool.connection(OWNER_ID) as c:
        cur = await c.execute("select key from settings where key like 'via-dep-%'")
        assert [r["key"] for r in await cur.fetchall()] == ["via-dep-ok"]
