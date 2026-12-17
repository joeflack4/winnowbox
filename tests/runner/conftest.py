"""Fixtures for the runner tests: a migrated and seeded database, a fake mailbox, a config.

``app.domain.mime`` is WP3's. Until it exists this file installs a minimal stand-in so these tests
can run; once the real module is importable it is used instead and nothing here is needed.
"""

from __future__ import annotations

import importlib.util
import sys
import types
from collections.abc import AsyncIterator, Awaitable, Callable, Sequence
from datetime import UTC, datetime
from email.message import EmailMessage
from typing import Any

import psycopg
import pytest
from psycopg.rows import dict_row

from app.core.config import Config, load_config
from app.core.migrate import migrate
from app.core.seed import seed
from app.domain.models import ActionDef, Visibility
from app.gmail.fake import FakeGmail
from app.gmail.fixtures import OWNER_ADDRESS, THREAD_IDS
from app.runner.base import JobThread


def _install_mime_stand_in() -> None:
    from app.domain.models import GmailMessage, GmailThread

    def build_reply(
        thread: GmailThread,
        in_reply_to: GmailMessage,
        *,
        from_address: str,
        to: Sequence[str],
        cc: Sequence[str],
        text: str,
    ) -> bytes:
        msg = EmailMessage()
        msg["From"] = from_address
        msg["To"] = ", ".join(to)
        if cc:
            msg["Cc"] = ", ".join(cc)
        msg["Subject"] = "Re: " + thread.subject
        msg["In-Reply-To"] = in_reply_to.rfc_message_id
        msg.set_content(text)
        return msg.as_bytes()

    module = types.ModuleType("app.domain.mime")
    module.build_reply = build_reply  # type: ignore[attr-defined]
    sys.modules["app.domain.mime"] = module


if importlib.util.find_spec("app.domain.mime") is None:  # pragma: no cover - depends on WP3's progress
    _install_mime_stand_in()

NOW = datetime(2030, 1, 1, 12, 0, tzinfo=UTC)

Connect = Callable[[], Awaitable["psycopg.AsyncConnection[Any]"]]


@pytest.fixture
async def dsn(fresh_db: str) -> str:
    """A fresh database with the schema and the seeded actions."""
    async with await psycopg.AsyncConnection.connect(fresh_db, row_factory=dict_row) as conn:
        await migrate(conn)
        await seed(conn)
        await conn.commit()
    return fresh_db


@pytest.fixture
async def connect(dsn: str) -> AsyncIterator[Connect]:
    """Opens extra connections to the test database (two of them make a real race); closes them after."""
    opened: list[psycopg.AsyncConnection[Any]] = []

    async def make() -> psycopg.AsyncConnection[Any]:
        conn = await psycopg.AsyncConnection.connect(dsn, row_factory=dict_row)
        opened.append(conn)
        return conn

    yield make
    for conn in opened:
        await conn.close()


@pytest.fixture
async def conn(connect: Connect) -> psycopg.AsyncConnection[Any]:
    return await connect()


@pytest.fixture
def gmail() -> FakeGmail:
    return FakeGmail(clock=lambda: NOW)


@pytest.fixture
def make_config(dsn: str) -> Callable[..., Config]:
    def make(**env: str) -> Config:
        base = {"DATABASE_URL": dsn, "PUBLIC_BASE_URL": "http://localhost:8000", "RUNNER_MODE": "local"}
        return load_config({**base, **env})

    return make


@pytest.fixture
def config(make_config: Callable[..., Config]) -> Config:
    return make_config()


async def load_action(conn: psycopg.AsyncConnection[Any], seed_key: str) -> ActionDef:
    """An ``ActionDef`` for a seeded action, built straight from its row."""
    cur = await conn.execute("select * from actions where seed_key = %s", (seed_key,))
    row = await cur.fetchone()
    assert row is not None
    return ActionDef(
        id=row["id"],
        key=row["seed_key"],
        label=row["label"],
        icon=row["icon"],
        kind=row["kind"],
        handler=row["handler"],
        skill=row["skill"],
        extra_prompt=row["extra_prompt"],
        input_mode=row["input_mode"],
        visibility=Visibility.from_json(row["visibility"]),
        locked=row["locked"],
        draft=row["draft"],
        forced=False,
        position=row["position"],
    )


def job_threads(*ids: str, text: str | None = "SECRET BODY TEXT") -> list[JobThread]:
    return [JobThread(id=i, subject="Subject", last_message_from_owner=False, text=text) for i in ids]


__all__ = ["NOW", "OWNER_ADDRESS", "THREAD_IDS", "job_threads", "load_action"]


async def make_run(
    conn: psycopg.AsyncConnection[Any],
    action_key: str | None,
    thread_ids: Sequence[str],
    *,
    status: str = "running",
    kind: str = "skill",
    nonce: str = "nonce-1",
    created_at: datetime = NOW,
) -> str:
    """Insert a run (and its thread rows) the way ``start_runs`` would, in the given status. Returns its ID."""
    from psycopg.types.json import Jsonb

    from app.runner.jobspec import hash_nonce, new_run_id

    run_id = new_run_id()
    action_id = None if action_key is None else (await load_action(conn, action_key)).id
    await conn.execute(
        "insert into runs (id, action_id, kind, status, thread_ids, args, nonce_hash, created_at, updated_at)"
        " values (%s, %s, %s, %s, %s, %s, %s, %s, %s)",
        (run_id, action_id, kind, status, list(thread_ids), Jsonb({}), hash_nonce(nonce), created_at, created_at),
    )
    if action_id is not None:
        for t in thread_ids:
            await conn.execute(
                "insert into run_threads (run_id, thread_id, action_id) values (%s, %s, %s)", (run_id, t, action_id)
            )
    await conn.commit()
    return run_id
