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
- ``Database.auth()`` is for sign-in, sign-up and one's own account; ``Database.billing()`` for payment records;
  ``Database.admin()`` for the owner's Accounts page, the alerts to the owner and the help assistant's daily counts.
- ``Database.system()`` is the database owner and sees everything: start-up and test hooks only.

One login or three (docs/runbooks/separate-db-logins.md). With only ``DATABASE_URL``, all of these are the owner's
login. With a request address and an auth address, ``connection`` uses a login that can only switch to
``winnowbox_app``, ``auth`` one that only reaches the sign-in tables, and the running app has no owner login:
``system()`` raises. Migrations then run in the deploy step (``python -m app.core.migrate``).
"""

from __future__ import annotations

import asyncio
from collections.abc import AsyncIterator, Awaitable, Callable
from contextlib import asynccontextmanager
from typing import Any, NoReturn
from uuid import UUID
from weakref import WeakValueDictionary

from fastapi import Request
from psycopg import AsyncConnection, AsyncCursor
from psycopg.pq import TransactionStatus
from psycopg.rows import dict_row

from app.core.errors import ApiError

__all__ = ["ADMIN_ROLE", "APP_ROLE", "BILLING_ROLE", "OWNER_ID", "Database", "UserConnection", "get_conn"]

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
#: With separate logins, what the auth login switches to for payment records (scripts/db_logins.sql).
BILLING_ROLE = "winnowbox_billing"
#: And for the Accounts page and the alerts.
ADMIN_ROLE = "winnowbox_admin"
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

    def __init__(
        self,
        dsn: str,
        *,
        auth_dsn: str | None = None,
        owner_dsn: str | None = None,
        max_connections: int = MAX_CONNECTIONS,
    ) -> None:
        """``dsn`` alone: one login, the owner's, for everything. With ``auth_dsn``: ``dsn`` is the request login,
        and ``owner_dsn`` is normally ``None`` (only tests with test hooks give it)."""
        self.split = auth_dsn is not None
        self._dsn = dsn
        self._auth_dsn = auth_dsn or dsn
        self._owner_dsn = owner_dsn if self.split else dsn
        self._slots = asyncio.Semaphore(max_connections)
        # Separate, so a request that holds its own connection and needs a system one can't wait for itself.
        self._system_slots = asyncio.Semaphore(SYSTEM_CONNECTIONS)
        self._others = asyncio.Semaphore(REQUESTS_OF_OTHERS)
        self._turns: WeakValueDictionary[UUID, asyncio.Semaphore] = WeakValueDictionary()

    def __repr__(self) -> str:
        return "Database(<dsn hidden>)"

    async def _connect(self, dsn: str) -> AsyncConnection[dict[str, Any]]:
        return await AsyncConnection.connect(
            dsn,
            row_factory=dict_row,
            prepare_threshold=None,
            connect_timeout=CONNECT_TIMEOUT_SECONDS,
        )

    @asynccontextmanager
    async def _use(
        self, slots: asyncio.Semaphore, open_one: Callable[[], Awaitable[AsyncConnection[dict[str, Any]]]]
    ) -> AsyncIterator[AsyncConnection[dict[str, Any]]]:
        async with slots:
            conn = await open_one()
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
        async with self._use(self._slots, lambda: UserConnection.open_for(self._dsn, user_id)) as conn:
            yield conn

    @asynccontextmanager
    async def auth(self) -> AsyncIterator[AsyncConnection[dict[str, Any]]]:
        """For sign-in, sign-up and one's own account: ``users``, ``sessions`` and the sign-in tables, for everyone.
        Never give it to a route's ordinary code. Commits, rolls back and closes like ``connection``."""
        async with self._use(self._system_slots, lambda: self._connect(self._auth_dsn)) as conn:
            yield conn

    @asynccontextmanager
    async def billing(self) -> AsyncIterator[AsyncConnection[dict[str, Any]]]:
        """For ``app/billing`` only: payment records and leases. ONE transaction: don't commit inside the block."""
        async with self._switched(BILLING_ROLE) as conn:
            yield conn

    @asynccontextmanager
    async def admin(self) -> AsyncIterator[AsyncConnection[dict[str, Any]]]:
        """For ``app/core/owner.py``, ``app/core/alerts.py`` and the help assistant's counts (``app/help/limits.py``)
        only: every account, switching one off, the alerts and the counts. ONE transaction: don't commit inside."""
        async with self._switched(ADMIN_ROLE) as conn:
            yield conn

    @asynccontextmanager
    async def _switched(self, role: str) -> AsyncIterator[AsyncConnection[dict[str, Any]]]:
        """The auth login, switched to ``role`` for one transaction. With one login it is the owner's, as it is."""
        async with self.auth() as conn:
            if self.split:
                await conn.execute(f"set local role {role}")
            yield conn

    @asynccontextmanager
    async def system(self) -> AsyncIterator[AsyncConnection[dict[str, Any]]]:
        """The owner's login, which sees every person's rows: start-up with one login, and test hooks. With separate
        logins the running app doesn't have it, and this raises."""
        owner = self._owner_dsn
        if owner is None:
            raise RuntimeError("the running app has no owner login")
        async with self._use(self._system_slots, lambda: self._connect(owner)) as conn:
            yield conn

    @asynccontextmanager
    async def request_login(self) -> AsyncIterator[AsyncConnection[dict[str, Any]]]:
        """The request login with no role and no person: for start-up's checks only."""
        async with self._use(self._system_slots, lambda: self._connect(self._dsn)) as conn:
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
