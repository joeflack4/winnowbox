"""Migration 0011: the record of switches outlives the account. And scripts/rollback_0011.sql goes back."""

from __future__ import annotations

from pathlib import Path

import pytest

from app.core.db import OWNER_ID
from app.core.migrate import MIGRATIONS_DIR, migrate
from tests.pgfixtures import system_connect
from tests.unit.core.test_migration_0006 import schema, upto

pytestmark = pytest.mark.db

ROLLBACK = MIGRATIONS_DIR.parent / "scripts" / "rollback_0011.sql"


async def test_a_record_outlives_its_account_and_back(fresh_db: str, tmp_path: Path) -> None:
    conn = await system_connect(fresh_db)
    try:
        await migrate(conn, directory=upto(tmp_path, 10))
        before = await schema(conn)
        await migrate(conn, directory=upto(tmp_path, 11))
        cur = await conn.execute("insert into users (email) values ('bea@example.com') returning id")
        row = await cur.fetchone()
        assert row is not None
        await conn.execute(
            "insert into account_switches (account_id, by_account_id, enabled, switched_at) "
            "values (%s, %s, false, now())",
            (row["id"], OWNER_ID),
        )
        await conn.execute("delete from users where id = %s", (row["id"],))
        cur = await conn.execute("select account_id from account_switches")
        assert await cur.fetchall() == [{"account_id": row["id"]}]
        await conn.execute(ROLLBACK.read_text())
        await conn.commit()
        assert await schema(conn) == before
    finally:
        await conn.close()
