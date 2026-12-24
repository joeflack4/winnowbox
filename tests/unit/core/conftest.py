"""Fixtures for the core tests: a migrated and seeded throwaway database, and connections to it."""

from __future__ import annotations

import secrets
from collections.abc import AsyncIterator
from datetime import UTC, datetime, timedelta
from typing import Any

import pytest
from fastapi import FastAPI
from psycopg import AsyncConnection

from app.core.auth import FEATURES, User, _token_hash, session_cache
from app.core.config import Config, CoreSecrets
from app.core.db import OWNER_ID, Database
from tests.pgfixtures import owner_connect, prepare_database

Conn = AsyncConnection[dict[str, Any]]


async def connect(dsn: str) -> Conn:
    """The owner's connection."""
    return await owner_connect(dsn)


@pytest.fixture
async def dsn(fresh_db: str) -> str:
    """A fresh database with migrations applied and seeds inserted."""
    await prepare_database(fresh_db)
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


def put_session(app: FastAPI) -> str:
    """Give ``app`` a signed-in owner without a database, and return the cookie's value."""
    db = getattr(app.state, "pool", None) or Database("postgresql://unused")
    app.state.pool = db
    token = secrets.token_urlsafe(32)
    user = User(OWNER_ID, "owner@example.com", True, False, FEATURES)
    session_cache(db).put(_token_hash(token), datetime.now(UTC) + timedelta(days=14), user)
    return token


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
