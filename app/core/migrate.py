"""Apply ``migrations/*.sql`` once each, in file-name order (guide 7.2).

A Postgres advisory lock serialises instances that start at the same moment. Each file runs in
its own transaction together with its ``schema_migrations`` row. Files are never edited after
release.

With one database login the app applies them when it starts. With separate logins
(docs/runbooks/separate-db-logins.md) the deploy step runs ``python -m app.core.migrate``, the only
thing that reads ``DATABASE_OWNER_URL``.
"""

from __future__ import annotations

import asyncio
import os
import sys
from pathlib import Path
from typing import Any

import psycopg
from psycopg import AsyncConnection

__all__ = ["MIGRATIONS_DIR", "migrate", "pending"]

MIGRATIONS_DIR = Path(__file__).resolve().parents[2] / "migrations"
#: Arbitrary constant, shared by every instance of the app.
LOCK_KEY = 7_452_031_118


async def migrate(conn: AsyncConnection[Any], *, directory: Path | None = None) -> list[str]:
    """Apply any migration not yet recorded. Returns the file names applied by this call."""
    folder = directory or MIGRATIONS_DIR
    files = sorted(p for p in folder.glob("*.sql") if p.is_file())
    applied: list[str] = []
    await conn.commit()
    await conn.execute("select pg_advisory_lock(%s)", (LOCK_KEY,))
    try:
        await conn.execute(
            "create table if not exists schema_migrations (name text primary key, applied_at timestamptz not null default now())"
        )
        await conn.commit()
        cur = await conn.execute("select name from schema_migrations")
        done = {row["name"] if isinstance(row, dict) else row[0] for row in await cur.fetchall()}
        await conn.commit()
        for path in files:
            if path.name in done:
                continue
            await conn.execute(path.read_text(encoding="utf-8"))
            await conn.execute("insert into schema_migrations (name) values (%s)", (path.name,))
            await conn.commit()
            applied.append(path.name)
    except BaseException:
        await conn.rollback()
        raise
    finally:
        await conn.execute("select pg_advisory_unlock(%s)", (LOCK_KEY,))
        await conn.commit()
    return applied


async def pending(conn: AsyncConnection[Any], *, directory: Path | None = None) -> list[str]:
    """The migration files that are not recorded yet. Only reads."""
    cur = await conn.execute("select name from schema_migrations")
    done = {row["name"] if isinstance(row, dict) else row[0] for row in await cur.fetchall()}
    return sorted(p.name for p in (directory or MIGRATIONS_DIR).glob("*.sql") if p.name not in done)


async def _run(dsn: str) -> list[str]:
    async with await AsyncConnection.connect(dsn, prepare_threshold=None, connect_timeout=15) as conn:
        return await migrate(conn)


def main() -> int:
    """Apply the migrations as the owner. Prints file names only: the log may be public."""
    dsn = os.environ.get("DATABASE_OWNER_URL")
    if not dsn:
        print("Set DATABASE_OWNER_URL to the database owner's connection string.", file=sys.stderr)
        return 2
    try:
        applied = asyncio.run(_run(dsn))
    except psycopg.Error as exc:  # a connection error's text names the server
        detail = exc.diag.message_primary or "no connection"
        print(f"Migrating failed: {type(exc).__name__}: {detail}", file=sys.stderr)
        return 1
    print(f"Migrations applied: {', '.join(applied) or 'none, up to date'}.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
