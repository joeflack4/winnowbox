"""Migration 0003: Archive and Delete leave the owner's order, Classify gets the AI icon (live data stays safe)."""

from __future__ import annotations

import shutil
from pathlib import Path
from typing import Any

import psycopg
import pytest

from app.core.migrate import MIGRATIONS_DIR, migrate
from app.core.seed import seed
from app.core.stores import list_actions
from tests.pgfixtures import owner_connect, system_connect

pytestmark = pytest.mark.db


def only_to_0005(tmp_path: Path) -> Path:
    """Running 0003 again only makes sense on the schema of its time, before accounts."""
    folder = tmp_path / "to-0005"
    folder.mkdir()
    for f in sorted(MIGRATIONS_DIR.glob("*.sql"))[:5]:
        shutil.copy(f, folder / f.name)
    return folder


async def live_database(fresh_db: str, tmp_path: Path) -> psycopg.AsyncConnection[Any]:
    """A database as the deployed app has it: migrations 0001 and 0002 applied, the old seeds, an owner's own order."""
    before = tmp_path / "before"
    before.mkdir()
    for name in ("0001_init.sql", "0002_thread_counterpart.sql"):
        shutil.copy(MIGRATIONS_DIR / name, before / name)
    conn = await system_connect(fresh_db)
    await migrate(conn, directory=before)
    rows = [  # (seed_key, handler, icon, position)
        ("confirm-classification", "confirm_classification", "check-check", 1),
        ("classify-emails", "classify", "tags", 2),
        ("apply-to-jobs", "apply_to_jobs", "briefcase", 3),
        ("classify-all", "classify_all", "sparkles", 4),
        ("archive", "archive", "archive", 3),  # the owner moved Archive down...
        ("trash", "trash", "trash-2", 1),  # ...and Delete up
        ("list-job-postings", None, "list-ordered", 2),
        ("organize-hierarchy", "organize_hierarchy", "list-tree", 4),
        ("reply", "reply", "reply", 5),
        ("forward", "forward", "forward", 6),
    ]
    for key, handler, icon, position in rows:
        await conn.execute(
            "insert into actions (seed_key, label, icon, kind, handler, input_mode, locked, position) "
            "values (%s, %s, %s, 'builtin', %s, 'ref', true, %s)",
            (key, key, icon, handler, position),
        )
    await conn.execute(  # an action the owner made, with the old Classify icon on purpose: it is not a seed
        "insert into actions (label, icon, kind, input_mode, locked, position) values ('Mine', 'tags', 'skill', 'ref', false, 7)"
    )
    await conn.commit()
    return conn


async def test_archive_and_delete_leave_the_order_and_the_rest_keeps_its_order(fresh_db: str, tmp_path: Path) -> None:
    conn = await live_database(fresh_db, tmp_path)
    try:
        assert (await migrate(conn))[0] == "0003_fixed_row_buttons.sql"  # later migrations follow it
        by = {a.key: a for a in await list_actions(conn, include_deleted=True)}
        assert by["archive"].deleted and by["trash"].deleted  # soft-deleted: nothing is removed
        assert not any(a.deleted for k, a in by.items() if k not in ("archive", "trash"))
        live = [a for a in await list_actions(conn) if not a.forced]
        # the owner's relative order (Delete's old place 1 is gone, Archive's 3 too) closes up: 1, 2, 3...
        assert [(a.label, a.position) for a in live] == [
            ("list-job-postings", 1),
            ("organize-hierarchy", 2),
            ("reply", 3),
            ("forward", 4),
            ("Mine", 5),
        ]
        forced = [a for a in await list_actions(conn) if a.forced]
        assert [(a.key, a.position) for a in forced] == [
            ("confirm-classification", 1),
            ("classify-emails", 2),
            ("apply-to-jobs", 3),
            ("classify-all", 4),
        ]  # the always-first group is untouched
    finally:
        await conn.close()


async def test_classify_icons_change_only_where_they_still_hold_the_old_seed_value(
    fresh_db: str, tmp_path: Path
) -> None:
    conn = await live_database(fresh_db, tmp_path)
    try:
        await conn.execute("update actions set icon = 'star' where seed_key = 'classify-all'")  # the owner picked one
        await conn.commit()
        await migrate(conn)
        cur = await conn.execute("select seed_key, icon from actions where seed_key like 'classify%' or label = 'Mine'")
        icons = {r["seed_key"] or "mine": r["icon"] for r in await cur.fetchall()}
        assert icons == {"classify-emails": "brain-circuit", "classify-all": "star", "mine": "tags"}
    finally:
        await conn.close()


async def test_it_is_safe_to_run_twice_and_the_seed_does_not_bring_the_actions_back(
    fresh_db: str, tmp_path: Path
) -> None:
    conn = await live_database(fresh_db, tmp_path)
    try:
        await migrate(conn, directory=only_to_0005(tmp_path))
        cur = await conn.execute("select id, position, deleted_at, icon, updated_at from actions order by id")
        first = await cur.fetchall()
        await conn.execute((MIGRATIONS_DIR / "0003_fixed_row_buttons.sql").read_text(encoding="utf-8"))  # again
        await conn.commit()
        cur = await conn.execute("select id, position, deleted_at, icon, updated_at from actions order by id")
        assert await cur.fetchall() == first  # nothing moved, nothing re-deleted (deleted_at kept)
        await migrate(conn)
        async with await owner_connect(fresh_db) as owner:
            await seed(owner)
        keys = [a.key for a in await list_actions(conn)]
        assert "archive" not in keys and "trash" not in keys
        assert await migrate(conn) == []
    finally:
        await conn.close()


async def test_a_fresh_database_has_no_archive_or_delete_action(fresh_db: str) -> None:
    conn = await system_connect(fresh_db)
    try:
        await migrate(conn)
        async with await owner_connect(fresh_db) as owner:
            await seed(owner)
        keys = [a.key for a in await list_actions(conn, include_deleted=True)]
        assert "archive" not in keys and "trash" not in keys
        by = {a.key: a for a in await list_actions(conn)}
        assert by["classify-emails"].icon == by["classify-all"].icon == "brain-circuit"
    finally:
        await conn.close()
