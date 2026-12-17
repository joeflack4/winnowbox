"""Fixtures for the core tests: a migrated and seeded throwaway database, and connections to it."""

from __future__ import annotations

from collections.abc import AsyncIterator
from typing import Any

import pytest
from psycopg import AsyncConnection
from psycopg.rows import dict_row

from app.core.config import Config, CoreSecrets
from app.core.migrate import migrate
from app.core.seed import seed

Conn = AsyncConnection[dict[str, Any]]


async def connect(dsn: str) -> Conn:
    return await AsyncConnection.connect(dsn, row_factory=dict_row)


@pytest.fixture
async def dsn(fresh_db: str) -> str:
    """A fresh database with migrations applied and seeds inserted."""
    conn = await connect(fresh_db)
    try:
        await migrate(conn)
        await seed(conn)
    finally:
        await conn.close()
    return fresh_db


@pytest.fixture
async def conn(dsn: str) -> AsyncIterator[Conn]:
    c = await connect(dsn)
    try:
        yield c
    finally:
        await c.close()


@pytest.fixture
async def conn2(dsn: str) -> AsyncIterator[Conn]:
    """A second, independent connection to the same database (real concurrency)."""
    c = await connect(dsn)
    try:
        yield c
    finally:
        await c.close()


def make_config(**overrides: Any) -> Config:
    """A config built directly, with a cheap password hash and a fixed session key."""
    from app.core.auth import hash_password

    core = CoreSecrets(
        database_url=None,
        password_hash=hash_password("correct horse", n=2**4),
        session_key="k" * 40,
        agent_token_hash=None,
    )
    values: dict[str, Any] = {"database_url": "postgresql://unused", "core": core}
    values.update(overrides)
    return Config(**values)
