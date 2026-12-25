"""Migration 0010 and scripts/rollback_0010.sql: there and back."""

from __future__ import annotations

from pathlib import Path

import pytest

from app.core.migrate import MIGRATIONS_DIR, migrate
from tests.pgfixtures import system_connect
from tests.unit.core.test_migration_0006 import schema, upto

pytestmark = pytest.mark.db

ROLLBACK = MIGRATIONS_DIR.parent / "scripts" / "rollback_0010.sql"


async def test_forward_and_back(fresh_db: str, tmp_path: Path) -> None:
    conn = await system_connect(fresh_db)
    try:
        await migrate(conn, directory=upto(tmp_path, 9))
        before = await schema(conn)
        await migrate(conn, directory=upto(tmp_path, 10))
        assert await schema(conn) != before
        await conn.execute(ROLLBACK.read_text())
        await conn.commit()
        assert await schema(conn) == before
    finally:
        await conn.close()
