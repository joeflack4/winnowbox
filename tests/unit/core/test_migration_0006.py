"""Migration 0006 gives everything to the owner, and scripts/rollback_0006.sql gives it back unchanged."""

from __future__ import annotations

import shutil
from pathlib import Path
from typing import Any

import psycopg
import pytest

from app.core.db import OWNER_ID
from app.core.migrate import MIGRATIONS_DIR, migrate
from app.core.seed import seed
from tests.pgfixtures import owner_connect, system_connect

pytestmark = pytest.mark.db

ROLLBACK = MIGRATIONS_DIR.parent / "scripts" / "rollback_0006.sql"
TABLES = ("settings", "actions", "skills", "pipeline_steps", "classification_rules", "runs", "run_threads",
          "idempotency_keys", "sync_state", "labels_cache", "threads_cache")  # fmt: skip


def upto(tmp_path: Path, last: int) -> Path:
    folder = tmp_path / f"to-{last}"
    folder.mkdir()
    for f in sorted(MIGRATIONS_DIR.glob("*.sql")):
        if int(f.name[:4]) <= last:
            shutil.copy(f, folder / f.name)
    return folder


async def fill_old(conn: psycopg.AsyncConnection[Any]) -> None:
    """Rows of every kind, as the app before accounts wrote them."""
    for statement in (
        "insert into settings (key, value) values ('row_buttons', '4'), ('label_order', '[\"bills\"]')",
        "insert into actions (seed_key, label, icon, kind, position) values ('classify-emails', 'Classify', 'x', 'skill', 2)",
        "insert into actions (label, icon, kind, position) values ('Mine', 'star', 'skill', 9)",
        "insert into skills (name, source) values ('classify-emails', 'seed')",
        "insert into pipeline_steps (position, key, label) values (1, 'resume', 'Mine')",
        "insert into classification_rules (general, version) values ('my rules', 7)",
        "insert into runs (id, action_id, kind, status, thread_ids, nonce_hash) select 'run_1', id, 'skill', 'running', "
        "'{t1,t2}', 'h' from actions where seed_key = 'classify-emails'",
        "insert into run_threads (run_id, thread_id, action_id) select 'run_1', t, action_id from runs, unnest(thread_ids) t",
        "insert into idempotency_keys (key, route, request_hash, status) values (gen_random_uuid(), 'r', 'h', 'done')",
        "update sync_state set history_id = '42', complete = true, mailbox_hash = 'm'",
        "insert into labels_cache values ('Label_1', 'bills', 'user')",
        "insert into threads_cache (id, subject, sender, last_date, last_message_id, last_from_owner, label_ids, history_id) "
        "values ('t1', 'Hello', 'a@example.com', now(), 'm1', false, '{INBOX}', '42')",
    ):
        await conn.execute(statement)
    await conn.commit()


async def one(cur: Any) -> dict[str, Any]:
    row: dict[str, Any] | None = await cur.fetchone()
    assert row is not None
    return row


async def dump(conn: psycopg.AsyncConnection[Any]) -> dict[str, list[str]]:
    out = {}
    for t in TABLES:
        cur = await conn.execute(f"select * from {t}")
        rows = await cur.fetchall()
        assert all(r.pop("user_id", OWNER_ID) == OWNER_ID for r in rows), t
        out[t] = sorted(str(sorted(r.items())) for r in rows)
    await conn.commit()
    return out


async def schema(conn: psycopg.AsyncConnection[Any]) -> list[str]:
    cur = await conn.execute(
        "select conrelid::regclass::text || ' ' || pg_get_constraintdef(oid) as d from pg_constraint "
        "where connamespace = 'public'::regnamespace and contype <> 'n' "
        "union all select indexdef from pg_indexes where schemaname = 'public' "
        "union all select table_name || '.' || column_name || ' ' || data_type || ' ' || is_nullable "
        "  || coalesce(column_default, '') from information_schema.columns where table_schema = 'public' order by 1"
    )
    return [r["d"] for r in await cur.fetchall()]


async def test_the_owner_keeps_everything_forward_and_back(fresh_db: str, tmp_path: Path) -> None:
    conn = await system_connect(fresh_db)
    try:
        await migrate(conn, directory=upto(tmp_path, 5))
        await fill_old(conn)
        old_rows, old_schema = await dump(conn), await schema(conn)
        assert all(old_rows.values())

        assert await migrate(conn, directory=upto(tmp_path, 6)) == ["0006_accounts.sql"]
        assert await dump(conn) == old_rows
        async with await owner_connect(fresh_db) as owner:  # and the owner can really reach it
            for t in TABLES:
                cur = await owner.execute(f"select count(*) as n from {t}")
                assert (await one(cur))["n"] == len(old_rows[t]), t
            await seed(owner)
            cur = await owner.execute("select value from settings where key = 'row_buttons'")
            assert (await one(cur))["value"] == 4
        cur = await conn.execute("insert into users (email) values ('bea@example.com') returning id")
        bea = (await one(cur))["id"]
        await conn.execute("insert into settings (user_id, key, value) values (%s, 'row_buttons', '9')", (bea,))
        with_seeds = await _owner_rows(conn)
        await conn.commit()

        await conn.execute(ROLLBACK.read_text(encoding="utf-8"))
        await conn.commit()
        assert await dump(conn) == with_seeds
        assert await schema(conn) == old_schema
        # The previous version's own statements work again, and going forward once more does too.
        await conn.execute("insert into settings (key, value) values ('row_buttons', '5') on conflict (key) do nothing")
        await conn.execute("update runs set status = 'completed' where id = 'run_1'")
        cur = await conn.execute("select bool_or(active) as active from run_threads")
        assert (await one(cur))["active"] is False
        await conn.commit()
        assert await migrate(conn, directory=tmp_path / "to-6") == ["0006_accounts.sql"]
    finally:
        await conn.close()


async def _owner_rows(conn: psycopg.AsyncConnection[Any]) -> dict[str, list[str]]:
    out = {}
    for t in TABLES:
        cur = await conn.execute(f"select * from {t} where user_id = %s", (OWNER_ID,))
        rows = await cur.fetchall()
        for r in rows:
            r.pop("user_id")
        out[t] = sorted(str(sorted(r.items())) for r in rows)
    return out


async def test_a_row_cannot_point_at_someone_elses(fresh_db: str) -> None:
    async with await system_connect(fresh_db) as conn:
        await migrate(conn)
        cur = await conn.execute("insert into users (email) values ('bea@example.com') returning id")
        bea = (await one(cur))["id"]
        await conn.execute(
            "insert into actions (user_id, label, icon, kind, position) values (%s, 'A', 'x', 'skill', 1)", (OWNER_ID,)
        )
        with pytest.raises(psycopg.errors.ForeignKeyViolation):
            await conn.execute(
                "insert into runs (user_id, id, action_id, kind, status, nonce_hash) "
                "select %s, 'r', id, 'skill', 'running', 'h' from actions",
                (bea,),
            )
