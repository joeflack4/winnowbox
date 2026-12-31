"""Separate database logins (docs/runbooks/separate-db-logins.md): what each login can't do, and the way back."""

from __future__ import annotations

import itertools
from pathlib import Path
from typing import Any
from uuid import uuid4

import psycopg
import pytest
from psycopg.conninfo import conninfo_to_dict

from app.core.config import ConfigError, load_config
from app.core.db import OWNER_ID, UserConnection
from app.core.isolation import IsolationError, verify_logins
from app.core.migrate import MIGRATIONS_DIR, migrate
from tests.api.test_isolation import sign_up
from tests.conftest import WbFactory
from tests.pgfixtures import add_db_logins, run_sql_file, system_connect

MAIL_TABLES = ("threads_cache", "labels_cache", "actions", "runs", "fresh_start_runs", "fresh_start_emails")


async def refused(conn: psycopg.AsyncConnection[Any], statement: str) -> None:
    with pytest.raises(psycopg.errors.InsufficientPrivilege):
        await conn.execute(statement)
    await conn.rollback()


async def count(conn: psycopg.AsyncConnection[Any], query: str, params: tuple[Any, ...] = ()) -> int:
    row = await (await conn.execute(query, params)).fetchone()
    assert row is not None
    return int(row["n"])


async def test_the_request_login_cannot_get_past_row_level_security(make_wb: WbFactory) -> None:
    wb = await make_wb(logins="split", env={"SIGNUPS_OPEN": "1"})
    bea = await sign_up(wb)
    assert (await bea.send("PATCH", "/api/settings", {"row_buttons": 7})).status_code == 200
    db = wb.app.state.pool
    with pytest.raises(RuntimeError, match="no owner login"):
        async with db.system():
            pass
    async with await system_connect(wb.dsn) as conn:
        cur = await conn.execute("select id from users where not is_owner")
        bea_id = (await cur.fetchone())["id"]  # type: ignore[index]
    owner = conninfo_to_dict(wb.dsn)["user"]
    async with db.request_login() as conn:
        for statement in (
            f'set role "{owner}"',
            f'set session authorization "{owner}"',
            "set role winnowbox_auth",
            "set role winnowbox_billing",
            "set role winnowbox_admin",
            "select * from users",
            "select * from sessions",
            "select * from settings",  # nothing at all until it switches to the app's role
        ):
            await refused(conn, statement)
    person = await UserConnection.open_for(db._dsn, bea_id)
    try:
        assert await count(person, "select count(*) as n from settings where user_id = %s", (OWNER_ID,)) == 0
        assert await count(person, "select count(*) as n from settings where user_id = %s", (bea_id,)) > 0
        await person.commit()
        assert await count(person, "select skill_take_run(current_date, 1)::int as n") == 1
        await person.commit()
        for statement in (
            "reset role; select * from settings",
            "reset role; select * from users",
            f'set role "{owner}"',
            "alter table settings disable row level security",
            "alter table settings add column x int",
            "drop table settings",
            "truncate settings",
            "create table mine (x int)",
            "create policy all_rows on settings using (true)",
            "select * from skill_daily",  # only through its two functions
            "select * from account_switches",
            "select protect_user_table('settings')",
        ):
            await refused(person, statement)
    finally:
        await person.close()


async def test_the_auth_login_reaches_the_sign_in_tables_only(make_wb: WbFactory) -> None:
    wb = await make_wb(logins="split")
    async with wb.app.state.pool.auth() as conn:
        assert await count(conn, "select count(*) as n from users") == 1
        await conn.commit()
        for table in (*MAIL_TABLES, "settings", "sample_mailboxes", "payment_customers", "schema_migrations"):
            await refused(conn, f"select * from {table}")
        for statement in (
            "insert into users (email, is_owner) values ('eve@example.com', true)",
            "update users set is_owner = true",
            "update users set disabled_at = now()",
            "select * from account_switches",
            "delete from users",
            "set role winnowbox_app",
            "create table mine (x int)",
            "select winnowbox_purge()",
            "delete from users where not is_owner",
        ):
            await refused(conn, statement)
    async with wb.app.state.pool.auth() as conn:  # the help assistant's counts need the admin role
        await refused(conn, "select * from help_daily")
    async with wb.app.state.pool.admin() as conn:  # accounts and alerts: no hashes, no mail, no owner
        assert await count(conn, "select count(disabled_at) as n from users") == 0
        await conn.commit()
    for statement in (
        "select password_hash from users",
        "update users set password_hash = null",
        "select * from threads_cache",
        "insert into users (email) values ('eve@example.com')",
    ):
        async with wb.app.state.pool.admin() as conn:
            await refused(conn, statement)
    async with wb.app.state.pool.billing() as conn:  # payment records, and still no mail
        assert await count(conn, "select count(*) as n from payment_customers") == 0
        await refused(conn, "select * from threads_cache")


async def test_deleting_an_account_needs_no_delete_right_and_no_billing_role(make_wb: WbFactory) -> None:
    wb = await make_wb(logins="split", env={"SIGNUPS_OPEN": "1"})
    add_db_logins(wb.dsn, billing=False)  # payments are off, so the auth login has no billing role
    bea = await sign_up(wb)
    async with wb.app.state.pool.auth() as conn:  # the function refuses the owner, whatever it is given
        cur = await conn.execute(
            "select * from winnowbox_delete_account(%s, (select password_hash from users where is_owner))", (OWNER_ID,)
        )
        assert await cur.fetchall() == []
    r = await bea.post("/api/account/delete", {"password": "bea's own password"})
    assert r.status_code == 204, r.text
    async with await system_connect(wb.dsn) as conn:
        assert await count(conn, "select count(*) as n from users") == 1


async def test_start_up_with_separate_logins(make_wb: WbFactory) -> None:
    wb = await make_wb(logins="split")
    async with await system_connect(wb.dsn) as conn:
        await conn.execute(
            "insert into idempotency_keys (user_id, key, route, request_hash, status, created_at) "
            "values (%s, %s, 'x', 'x', 'done', now() - interval '3 days')",
            (OWNER_ID, uuid4()),
        )
    await make_wb(logins="split")  # a second start: the old key goes, through winnowbox_purge()
    async with await system_connect(wb.dsn) as conn:
        assert await count(conn, "select count(*) as n from idempotency_keys where route = 'x'") == 0

    # The owner's address put where a login belongs is refused.
    db = wb.app.state.pool
    good = db._dsn
    db._dsn = wb.dsn
    with pytest.raises(IsolationError, match="request login"):
        await verify_logins(db, billing=False)
    db._dsn = good
    db._auth_dsn = wb.dsn
    with pytest.raises(IsolationError, match="auth login"):
        await verify_logins(db, billing=False)


def test_the_settings_want_both_logins_and_no_owner() -> None:
    both = {"DATABASE_REQUEST_URL": "postgresql://r@x/db", "DATABASE_AUTH_URL": "postgresql://a@x/db"}
    config = load_config(both)
    assert config.database_url == "" and config.request_database_url and config.auth_database_url
    assert load_config({**both, "DATABASE_OWNER_URL": "postgresql://o@x/db"}).database_url == ""
    with pytest.raises(ConfigError, match="both"):
        load_config({"DATABASE_REQUEST_URL": "postgresql://r@x/db"})
    with pytest.raises(ConfigError, match="remove DATABASE_URL"):
        load_config({**both, "DATABASE_URL": "postgresql://o@x/db"})
    single = load_config({"DATABASE_URL": "postgresql://o@x/db"})
    assert single.request_database_url is None and single.database_url == "postgresql://o@x/db"


async def _shape(conn: psycopg.AsyncConnection[Any]) -> list[str]:
    cur = await conn.execute(
        "select concat_ws(' ', table_name, column_name, data_type) as line from information_schema.columns "
        "where table_schema = 'public' "
        "union all select concat_ws(' ', 'function', proname) from pg_proc where pronamespace = 'public'::regnamespace "
        "union all select concat_ws(' ', 'policy', tablename, policyname) from pg_policies "
        "union all select concat_ws(' ', 'index', indexname) from pg_indexes where schemaname = 'public'"
    )
    return sorted(r["line"] for r in await cur.fetchall())


def _upto(tmp_path: Path, number: int) -> Path:
    folder = tmp_path / f"to-{number}"
    folder.mkdir()
    for path in MIGRATIONS_DIR.glob("*.sql"):
        if int(path.name[:4]) <= number:
            (folder / path.name).write_text(path.read_text())
    return folder


async def test_every_migration_since_0006_rolls_back_and_applies_again(fresh_db: str, tmp_path: Path) -> None:
    async with await system_connect(fresh_db) as conn:
        shapes = {}
        numbers = sorted(int(p.name[:4]) for p in MIGRATIONS_DIR.glob("*.sql") if int(p.name[:4]) >= 5)
        for number in numbers:
            await migrate(conn, directory=_upto(tmp_path, number))
            shapes[number] = await _shape(conn)
            await conn.commit()
        add_db_logins(fresh_db)
        add_db_logins(fresh_db, billing=False)  # safe to run again
        run_sql_file(fresh_db, "db_logins_undo.sql")
        assert await _shape(conn) == shapes[numbers[-1]]
        await conn.commit()

        with pytest.raises(RuntimeError, match="later migrations first"):
            run_sql_file(fresh_db, "rollback_0007.sql")
        for before, number in reversed(list(itertools.pairwise(numbers))):  # a script for each one
            run_sql_file(fresh_db, f"rollback_{number:04d}.sql")
            assert await _shape(conn) == shapes[before], number
            await conn.commit()

        newer = sorted(p.name for p in MIGRATIONS_DIR.glob("*.sql") if int(p.name[:4]) >= 6)
        assert await migrate(conn) == newer
        assert await _shape(conn) == shapes[numbers[-1]]
    add_db_logins(fresh_db)
    run_sql_file(fresh_db, "db_logins_undo.sql")
