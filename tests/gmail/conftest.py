"""Fixtures for the Gmail adapter tests. No test here contacts Google."""

from __future__ import annotations

from collections.abc import AsyncIterator, Callable
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any

import psycopg
import pytest

from app.core.migrate import migrate
from app.gmail.base import GmailClient
from app.gmail.fake import FakeGmail
from app.gmail.fixtures import FIXTURE_NOW
from app.gmail.headerstore import choose_store
from app.gmail.real import RealGmail
from tests.gmail.gmail_server import GmailServer, install
from tests.pgfixtures import owner_connect, system_connect

NOW = FIXTURE_NOW


def fixed_clock() -> datetime:
    return datetime(2026, 12, 15, 9, 0, tzinfo=UTC)


class Ticker:
    """A clock that moves forward by ``step`` seconds each time it is read (for sync time budgets)."""

    def __init__(self, step: float = 1.0) -> None:
        self.t = 0.0
        self.step = step

    def __call__(self) -> float:
        self.t += self.step
        return self.t


async def never_sleep(_: float) -> None:
    """A ``sleep`` that returns at once; tests inspect the delays another way."""


def far_future_token() -> tuple[str, float]:
    return "test-token", 4_000_000_000.0


@dataclass
class World:
    """A client under test plus the mailbox behind it."""

    client: GmailClient
    mailbox: FakeGmail
    server: GmailServer | None


@pytest.fixture
def mailbox() -> FakeGmail:
    return FakeGmail(clock=fixed_clock)


def make_real(server: GmailServer, **kwargs: Any) -> RealGmail:
    return RealGmail(
        client_id="id",
        client_secret="secret",
        refresh_token="refresh",
        address="demo.owner@example.com",
        token_refresher=far_future_token,
        sleep=never_sleep,
        jitter=lambda: 0.0,
        clock=lambda: 1_800_000_000.0,
        **kwargs,
    )


@pytest.fixture(params=["fake", "real"])
async def world(request: pytest.FixtureRequest, mailbox: FakeGmail) -> AsyncIterator[World]:
    """The shared contract suite runs once against ``FakeGmail`` and once against ``RealGmail`` over respx."""
    if request.param == "fake":
        yield World(mailbox, mailbox, None)
        return
    server = GmailServer(mailbox)
    router = install(server)
    client = make_real(server)
    try:
        yield World(client, mailbox, server)
    finally:
        await client.aclose()
        router.stop()


@pytest.fixture
async def db(fresh_db: str) -> AsyncIterator[psycopg.AsyncConnection[Any]]:
    """An async connection (dict rows) to an empty database with every migration applied."""
    async with await system_connect(fresh_db) as system:
        await migrate(system)
    conn = await owner_connect(fresh_db)
    await choose_store(conn, on_server=True, now=NOW)  # the tests of the memory store turn it off
    await conn.commit()
    try:
        yield conn
    finally:
        await conn.close()


@pytest.fixture
def connect(fresh_db: str) -> Callable[[], Any]:
    """Opens another connection to the same database (for two syncs at once)."""

    def make() -> Any:
        return owner_connect(fresh_db)

    return make
