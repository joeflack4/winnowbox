"""Apply ``migrations/*.sql`` once each, in file-name order (guide 7.2).

A Postgres advisory lock serialises instances that start at the same moment. Each file runs in
its own transaction together with its ``schema_migrations`` row. Files are never edited after
release.
"""

from __future__ import annotations

from pathlib import Path
from typing import Any

from psycopg import AsyncConnection

__all__ = ["MIGRATIONS_DIR", "migrate"]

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
