"""Database access: one short-lived connection per request, no background work.

Cloud Run gives no CPU between requests, so there is no connection pool with worker tasks or
timers. ``Database`` opens a connection when a request needs one and closes it afterwards; a
semaphore keeps the number of open connections bounded. Point ``DATABASE_URL`` at Neon's pooled
endpoint so opening a connection is cheap. Prepared statements are off (``prepare_threshold=None``)
because that endpoint runs pgbouncer in transaction mode.

Two kinds of connection:

- ``Database.connection(user_id)`` belongs to one person, for good. Before the first statement of EVERY
  transaction it switches to the role ``winnowbox_app`` and names the person, both only for that transaction
  (the pooled endpoint keeps nothing longer, and the next client must not inherit it). Row-level security then
  hides everyone else's rows, also from a query that forgets its ``where``. This is what routes get.
- ``Database.system()`` sees everything. Only for start-up, sign-in and sign-up.
"""

from __future__ import annotations

import asyncio
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from typing import Any, NoReturn
from uuid import UUID
from weakref import WeakValueDictionary

from fastapi import Request
from psycopg import AsyncConnection, AsyncCursor
from psycopg.pq import TransactionStatus
from psycopg.rows import dict_row

from app.core.errors import ApiError

__all__ = ["APP_ROLE", "OWNER_ID", "Database", "UserConnection", "get_conn"]

#: Most connections one process holds open at once.
MAX_CONNECTIONS = 10
SYSTEM_CONNECTIONS = 5
#: A request can hold its connection while Gmail is slow. So one person has this many such requests at work at a time,
#: and everybody but the owner together this many; the others wait. The owner always finds a connection.
REQUESTS_PER_PERSON = 3
REQUESTS_OF_OTHERS = 7
CONNECT_TIMEOUT_SECONDS = 15
#: The role that row-level security applies to (migration 0006).
APP_ROLE = "winnowbox_app"
#: The owner's row in ``users`` (migration 0006).
OWNER_ID = UUID("00000000-0000-4000-8000-000000000001")

_SCOPE = f"select set_config('app.user_id', %s, true), set_config('role', '{APP_ROLE}', true)"


class _UserCursor(AsyncCursor[Any]):
    """Names the person before the first statement of each transaction."""

    async def _scope(self) -> None:
        conn = self.connection
        assert isinstance(conn, UserConnection)
        if conn.info.transaction_status != TransactionStatus.IDLE:
            return  # a transaction only ever starts here, so it is scoped already
        if conn.user_id is None or conn.autocommit:
            raise RuntimeError("a user connection needs a person and a transaction")
        await AsyncCursor(conn).execute(_SCOPE, (str(conn.user_id),))

    async def execute(self, *args: Any, **kwargs: Any) -> _UserCursor:
        await self._scope()
        await super().execute(*args, **kwargs)
        return self

    async def executemany(self, *args: Any, **kwargs: Any) -> None:
        await self._scope()
        await super().executemany(*args, **kwargs)

    def copy(self, *args: Any, **kwargs: Any) -> NoReturn:
        raise NotImplementedError("not on a user connection")

    def stream(self, *args: Any, **kwargs: Any) -> NoReturn:
        raise NotImplementedError("not on a user connection")


class UserConnection(AsyncConnection[Any]):
    """A connection that can only see and change one person's rows. Made by ``open_for``."""

    user_id: UUID | None = None

    @classmethod
    async def open_for(cls, dsn: str, user_id: UUID) -> UserConnection:
        conn = await cls.connect(
            dsn,
            row_factory=dict_row,
            cursor_factory=_UserCursor,
            prepare_threshold=None,
            connect_timeout=CONNECT_TIMEOUT_SECONDS,
        )
        conn.user_id = user_id
        return conn

    # These send BEGIN themselves, before a cursor could name the person.
    def transaction(self, *args: Any, **kwargs: Any) -> NoReturn:
        raise NotImplementedError("use commit() and rollback() on a user connection")

    def pipeline(self) -> NoReturn:
        raise NotImplementedError("not on a user connection")


class Database:
    """Hands out connections to one Postgres database. Stored as ``app.state.pool``."""

    def __init__(self, dsn: str, *, max_connections: int = MAX_CONNECTIONS) -> None:
        self._dsn = dsn
        self._slots = asyncio.Semaphore(max_connections)
        # Separate, so a request that holds its own connection and needs a system one can't wait for itself.
        self._system_slots = asyncio.Semaphore(SYSTEM_CONNECTIONS)
        self._others = asyncio.Semaphore(REQUESTS_OF_OTHERS)
        self._turns: WeakValueDictionary[UUID, asyncio.Semaphore] = WeakValueDictionary()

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
    async def _use(self, user_id: UUID | None) -> AsyncIterator[AsyncConnection[dict[str, Any]]]:
        async with self._system_slots if user_id is None else self._slots:
            conn = await self._connect() if user_id is None else await UserConnection.open_for(self._dsn, user_id)
            try:
                yield conn
                await conn.commit()
            except BaseException:
                await conn.rollback()
                raise
            finally:
                await conn.close()

    @asynccontextmanager
    async def connection(self, user_id: UUID) -> AsyncIterator[AsyncConnection[dict[str, Any]]]:
        """One person's connection. It commits when the block ends well, rolls back on an error, then closes."""
        if not isinstance(user_id, UUID):
            raise TypeError("connection() needs a user id")
        async with self._use(user_id) as conn:
            yield conn

    @asynccontextmanager
    async def system(self) -> AsyncIterator[AsyncConnection[dict[str, Any]]]:
        """A connection that sees every person's rows: start-up, sign-in and sign-up only. Never give it to a route's
        ordinary code. Commits, rolls back and closes like ``connection``."""
        async with self._use(None) as conn:
            yield conn

    @asynccontextmanager
    async def turn(self, user_id: UUID) -> AsyncIterator[None]:
        """Wait for one's turn before a request takes its connection. Only for ``get_conn``: a connection opened
        inside a request must not wait for a turn that the request itself has."""
        if user_id == OWNER_ID:
            yield
            return
        own = self._turns.setdefault(user_id, asyncio.Semaphore(REQUESTS_PER_PERSON))
        async with own, self._others:
            yield

    async def close(self) -> None:
        """Nothing is kept open between requests, so there is nothing to close."""


async def get_conn(request: Request) -> AsyncIterator[AsyncConnection[dict[str, Any]]]:
    """FastAPI dependency: the signed-in person's connection, committed on success, rolled back on error.

    The person is set by ``require_session`` or ``require_agent``, which run first. Without one there is no
    connection at all."""
    user = getattr(request.state, "user", None)
    if user is None:
        raise ApiError(401, "unauthorized", "Sign in required")
    db: Database = request.app.state.pool
    async with db.turn(user.id), db.connection(user.id) as conn:
        yield conn
