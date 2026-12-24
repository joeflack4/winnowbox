"""Start-up check that people really are kept apart. The app refuses to start when it fails."""

from __future__ import annotations

from typing import Any
from uuid import uuid4

from psycopg import AsyncConnection

from app.core.db import APP_ROLE, Database

__all__ = ["IsolationError", "verify_isolation"]


class IsolationError(RuntimeError):
    """The database would let one person see another's rows. Names tables only."""


async def _tables(conn: AsyncConnection[dict[str, Any]]) -> list[dict[str, Any]]:
    cur = await conn.execute(
        "select c.oid::regclass::text as name, c.relrowsecurity as protected, "
        "  has_table_privilege(%(role)s, c.oid, 'select, insert, update, delete, truncate') as reachable, "
        "  exists (select 1 from pg_attribute a where a.attrelid = c.oid and a.attname = 'user_id' "
        "    and not a.attisdropped) as personal, "
        "  (select count(*) from pg_policy p where p.polrelid = c.oid) as policies "
        "from pg_class c join pg_namespace n on n.oid = c.relnamespace "
        "where n.nspname = 'public' and c.relkind in ('r', 'p', 'v', 'm')",
        {"role": APP_ROLE},
    )
    return list(await cur.fetchall())


async def verify_isolation(db: Database) -> None:
    """Raise ``IsolationError`` unless every table the app role can reach is protected and a stranger sees nothing."""
    async with db.system() as conn:
        cur = await conn.execute(
            "select rolsuper or rolbypassrls as bypass from pg_roles where rolname = %s", (APP_ROLE,)
        )
        role = await cur.fetchone()
        if role is None or role["bypass"]:
            raise IsolationError("the app role is missing or ignores row-level security")
        reachable = [t for t in await _tables(conn) if t["reachable"]]
    bad = [t["name"] for t in reachable if not (t["protected"] and t["personal"] and t["policies"] == 1)]
    if bad or not reachable:
        raise IsolationError(f"tables without row-level security: {', '.join(sorted(bad)) or 'all'}")
    async with db.connection(uuid4()) as conn:
        cur = await conn.execute("select current_user as who")
        row = await cur.fetchone()
        if row is None or row["who"] != APP_ROLE:
            raise IsolationError("requests don't run as the app role")
        for table in reachable:
            cur = await conn.execute(f"select 1 from {table['name']} limit 1")  # noqa: S608
            if await cur.fetchone() is not None:
                raise IsolationError(f"a stranger can read {table['name']}")
