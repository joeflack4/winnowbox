"""Database access: one short-lived connection per request, no background work.

Cloud Run gives no CPU between requests, so there is no connection pool with worker tasks or
timers. ``Database`` opens a connection when a request needs one and closes it afterwards; a
semaphore keeps the number of open connections bounded. Point ``DATABASE_URL`` at Neon's pooled
endpoint so opening a connection is cheap. Prepared statements are off (``prepare_threshold=None``)
because that endpoint runs pgbouncer in transaction mode.
"""

from __future__ import annotations

import asyncio
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from typing import Any

from fastapi import Request
from psycopg import AsyncConnection
from psycopg.rows import dict_row

__all__ = ["Database", "get_conn"]

#: Most connections one process holds open at once.
MAX_CONNECTIONS = 10
CONNECT_TIMEOUT_SECONDS = 15


class Database:
    """Hands out connections to one Postgres database. Stored as ``app.state.pool``."""

    def __init__(self, dsn: str, *, max_connections: int = MAX_CONNECTIONS) -> None:
        self._dsn = dsn
        self._slots = asyncio.Semaphore(max_connections)

    def __repr__(self) -> str:
        return "Database(<dsn hidden>)"

    async def _connect(self) -> AsyncConnection[dict[str, Any]]:
        return await AsyncConnection.connect(
            self._dsn,
            row_factory=dict_row,
            prepare_threshold=None,
            connect_timeout=CONNECT_TIMEOUT_SECONDS,
        )

    @asynccontextmanager
    async def connection(self) -> AsyncIterator[AsyncConnection[dict[str, Any]]]:
        """A connection that commits when the block ends well, rolls back on an error, then closes."""
        async with self._slots:
            conn = await self._connect()
            try:
                yield conn
                await conn.commit()
            except BaseException:
                await conn.rollback()
                raise
            finally:
                await conn.close()

    async def close(self) -> None:
        """Nothing is kept open between requests, so there is nothing to close."""


async def get_conn(request: Request) -> AsyncIterator[AsyncConnection[dict[str, Any]]]:
    """FastAPI dependency: one connection per request, committed on success, rolled back on error."""
    db: Database = request.app.state.pool
    async with db.connection() as conn:
        yield conn
