"""Migration 0026 (runs kept 30 days): the clearing function of separate logins, and scripts/rollback_0026.sql."""

from __future__ import annotations

import re
from pathlib import Path

import pytest

from app.core.migrate import MIGRATIONS_DIR, migrate
from tests.pgfixtures import add_db_logins, system_connect
from tests.unit.core.test_migration_0006 import upto

pytestmark = pytest.mark.db

SCRIPTS = MIGRATIONS_DIR.parent / "scripts"
MIGRATION = MIGRATIONS_DIR / "0026_runs_kept_30_days.sql"
_FUNCTION = re.compile(r"create or replace function winnowbox_purge\(\).*?\nend \$\$;", re.DOTALL)


def test_the_migration_and_the_logins_script_say_the_same() -> None:
    ours = _FUNCTION.search(MIGRATION.read_text())
    theirs = _FUNCTION.search((SCRIPTS / "db_logins.sql").read_text())
    assert ours and theirs and ours.group() == theirs.group()


async def test_it_replaces_a_function_made_by_hand_and_goes_back(fresh_db: str, tmp_path: Path) -> None:
    conn = await system_connect(fresh_db)

    async def function() -> tuple[str, str] | None:
        cur = await conn.execute(
            "select prosrc, coalesce(proacl::text, '') as acl from pg_proc where proname = 'winnowbox_purge'"
        )
        row = await cur.fetchone()
        return None if row is None else (row["prosrc"], row["acl"])

    async def rules() -> list[tuple[str, str, str]]:
        cur = await conn.execute(
            "select tablename, qual, coalesce(with_check, '') as checked from pg_policies "
            "where policyname = 'own_rows' and tablename like any(array['%%run%%', 'fresh_start_%%']) order by tablename",
            (),
        )
        return [(r["tablename"], r["qual"], r["checked"]) for r in await cur.fetchall()]

    try:
        await migrate(conn, directory=upto(tmp_path, 25))
        await conn.commit()
        first = await rules()
        add_db_logins(fresh_db)  # today's script, so its function is put back to the old one first
        rollback = (SCRIPTS / "rollback_0026.sql").read_text()
        await conn.execute("insert into schema_migrations (name) values (%s)", (MIGRATION.name,))
        await conn.execute(rollback)
        await conn.commit()
        old = await function()
        assert old and "interval '90 days'" in old[0]
        await migrate(conn, directory=upto(tmp_path, 26))
        new = await function()
        assert new and "interval '30 days'" in new[0] and new[1] == old[1]  # who may call it stays
        changed = await rules()
        assert [(t, c) for t, _, c in changed] == [(t, c) for t, _, c in first]  # one policy each, the same checks
        assert len([1 for _, qual, _ in changed if "see_expired" in qual]) == 6
        await conn.execute(rollback)
        await conn.commit()
        assert await function() == old
        assert await rules() == first
    finally:
        await conn.close()


async def test_without_the_function_it_does_nothing(fresh_db: str) -> None:
    async with await system_connect(fresh_db) as conn:
        await migrate(conn)
        cur = await conn.execute("select 1 from pg_proc where proname = 'winnowbox_purge'")
        # The function, when another test made the roles, belongs to another database: none here.
        assert await cur.fetchone() is None
