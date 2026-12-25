"""Migration 0015 (Fresh Start: more ways to sort) and scripts/rollback_0015.sql: there and back."""

from __future__ import annotations

from pathlib import Path

import pytest

from app.core.db import OWNER_ID
from app.core.migrate import MIGRATIONS_DIR, migrate
from tests.pgfixtures import system_connect
from tests.unit.core.test_migration_0006 import schema, upto

pytestmark = pytest.mark.db

ROLLBACK = MIGRATIONS_DIR.parent / "scripts" / "rollback_0015.sql"


async def test_there_and_back_keeps_the_suggestions(fresh_db: str, tmp_path: Path) -> None:
    conn = await system_connect(fresh_db)
    try:
        await migrate(conn, directory=upto(tmp_path, 14))
        before = await schema(conn)
        await migrate(conn, directory=upto(tmp_path, 15))
        cur = await conn.execute(
            "insert into fresh_start_runs (user_id, scope, depth, requested, labels) "
            "values (%s, 'inbox', 'headers', 5, '[]') returning id",
            (OWNER_ID,),
        )
        row = await cur.fetchone()
        assert row is not None
        await conn.execute(
            "insert into fresh_start_emails (user_id, run_id, position, thread_id, status) "
            "values (%s, %s, 1, 't1', 'undoing')",
            (OWNER_ID, row["id"]),
        )
        await conn.execute(ROLLBACK.read_text())
        await conn.commit()
        assert await schema(conn) == before
        cur = await conn.execute("select status from fresh_start_emails")
        assert await cur.fetchall() == [{"status": "applied"}]
    finally:
        await conn.close()
