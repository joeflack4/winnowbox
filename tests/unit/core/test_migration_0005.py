"""Migration 0005: a saved non_group_names gets hierarchified-to-archive once; no saved row stays unsaved."""

from __future__ import annotations

import pytest
from psycopg.types.json import Jsonb

from app.core.migrate import MIGRATIONS_DIR

pytestmark = pytest.mark.db

SQL = (MIGRATIONS_DIR / "0005_exclude_hierarchified_to_archive.sql").read_text()


async def names(conn) -> object:  # type: ignore[no-untyped-def]
    cur = await conn.execute("select value from settings where key = 'non_group_names'")
    row = await cur.fetchone()
    return None if row is None else row["value"]


async def test_adds_the_label_once_and_keeps_the_rest(conn) -> None:  # type: ignore[no-untyped-def]
    await conn.execute("delete from settings where key = 'non_group_names'")
    await conn.execute("insert into settings (key, value) values ('non_group_names', %s)", (Jsonb(["priority:low"]),))
    await conn.execute(SQL)
    await conn.execute(SQL)
    assert await names(conn) == ["priority:low", "hierarchified-to-archive"]


async def test_leaves_a_case_variant_and_a_missing_row_alone(conn) -> None:  # type: ignore[no-untyped-def]
    await conn.execute("delete from settings where key = 'non_group_names'")
    await conn.execute(SQL)
    assert await names(conn) is None
    await conn.execute(
        "insert into settings (key, value) values ('non_group_names', %s)", (Jsonb(["Hierarchified-To-Archive"]),)
    )
    await conn.execute(SQL)
    assert await names(conn) == ["Hierarchified-To-Archive"]
