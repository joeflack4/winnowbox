"""Exporting and deleting an account, and the (switched off) removal of accounts nobody used. Made-up people only."""

from __future__ import annotations

import json
from datetime import timedelta
from typing import Any
from uuid import UUID

import httpx
import pytest

from app.billing.service import Billing
from app.billing.stripe import StandInApi
from app.core import clock
from app.core.account_data import EXPORTED, LEFT_OUT, delete_account, remove_unused_accounts
from app.core.auth import LOGIN_PER_ADDRESS_LIMIT
from app.core.db import OWNER_ID, Database
from app.core.errors import ApiError
from tests.api.test_isolation import sign_up
from tests.conftest import ORIGIN, OWNER_EMAIL, PASSWORD, Wb, WbFactory
from tests.pgfixtures import system_connect

BEAS_PASSWORD = "bea's own password"
ENV = {"SIGNUPS_OPEN": "1", "PAYMENTS_MODE": "standin"}


async def query(wb: Wb, sql: str, *args: Any) -> list[dict[str, Any]]:
    async with await system_connect(wb.dsn) as conn:
        cur = await conn.execute(sql, args or None)
        return list(await cur.fetchall()) if cur.description else []


async def personal_tables(wb: Wb) -> list[str]:
    """Every table with a ``user_id``, as the database itself says, so a new one is not forgotten."""
    found = await query(
        wb,
        "select table_name as t from information_schema.columns where table_schema = 'public' "
        "and column_name = 'user_id' order by 1",
    )
    return [r["t"] for r in found]


async def everything(wb: Wb, user_id: UUID) -> dict[str, list[str]]:
    out = {}
    for table in ["users", *await personal_tables(wb)]:
        key = "id" if table == "users" else "user_id"
        rows = await query(wb, f"select * from {table} where {key} = %s", user_id)
        out[table] = sorted(json.dumps(r, default=str, sort_keys=True) for r in rows)
    return out


async def user_id_of(wb: Wb, email: str) -> UUID:
    found: UUID = (await query(wb, "select id from users where email = %s", email))[0]["id"]
    return found


async def use_everything(person: Wb, user_id: UUID, mark: str) -> None:
    """Leave at least one row of this person in every table that can hold one."""
    assert (await person.send("PATCH", "/api/settings", {"row_buttons": 4})).status_code == 200
    assert (await person.post("/api/threads/archive", {"thread_ids": ["s001"]})).status_code == 200
    made = await person.post("/api/labels", {"name": f"{mark}-label"})
    assert made.status_code == 201, made.text
    started = await person.post(
        "/api/fresh-start/runs", {"limit": 5, "scope": "inbox", "depth": "headers", "presets": ["work"]}
    )
    assert started.status_code < 300, started.text
    for _ in range(5):
        step = await person.post(f"/api/fresh-start/runs/{started.json()['id']}/step")
        assert step.status_code < 300, step.text
    assert (await person.post("/api/billing/checkout", {"plan": "plus"})).status_code == 200
    assert (await person.post("/api/classify-all")).status_code < 300
    # What the sample mailbox never fills, put there directly.
    async with await system_connect(person.dsn) as conn:
        await conn.execute("insert into sync_state (user_id, id) values (%s, true) on conflict do nothing", (user_id,))
        await conn.execute(
            "insert into labels_cache (user_id, id, name, type) values (%s, 'L', %s, 'user')", (user_id, mark)
        )
        await conn.execute(
            "insert into threads_cache (user_id, id, subject, sender, last_date, last_message_id, last_from_owner, "
            "label_ids, history_id) values (%s, 't', %s, 's', now(), 'm', false, '{}', '1')",
            (user_id, f"{mark}-subject"),
        )
        await conn.execute(
            "insert into pipeline_steps (user_id, position, key, label) values (%s, 99, 'k', %s) on conflict do nothing",
            (user_id, mark),
        )
        cur = await conn.execute("select 1 from fresh_start_batches where user_id = %s", (user_id,))
        assert await cur.fetchone(), "Fresh Start read nothing"


async def two_people(make_wb: WbFactory) -> tuple[Wb, Wb, Wb]:
    owner = await make_wb(env=ENV)
    bea = await sign_up(owner, "bea@example.com", ["inbox", "fresh_start"])
    cal = await sign_up(owner, "cal@example.com", ["inbox", "fresh_start"])
    for person, mark in ((bea, "bea"), (cal, "cal")):
        await use_everything(person, await user_id_of(owner, f"{mark}@example.com"), mark)
    return owner, bea, cal


def delete(person: Wb, body: dict[str, str]) -> Any:
    return person.post("/api/account/delete", body)


async def test_deleting_removes_every_row_of_that_account_and_nothing_else(make_wb: WbFactory) -> None:
    owner, bea, cal = await two_people(make_wb)
    bea_id, cal_id = await user_id_of(owner, "bea@example.com"), await user_id_of(owner, "cal@example.com")
    before = await everything(owner, bea_id)
    assert not [t for t, rows in before.items() if not rows], "a table was not tried: fill it in use_everything"
    others = await everything(owner, cal_id), await everything(owner, OWNER_ID)
    cookie = dict(bea.client.cookies)

    r = await delete(bea, {"password": BEAS_PASSWORD})
    assert r.status_code == 204, r.text
    assert all(c.split("=")[1].startswith('""') for c in r.headers.get_list("set-cookie"))

    assert not any((await everything(owner, bea_id)).values())
    assert (await everything(owner, cal_id), await everything(owner, OWNER_ID)) == others
    # The session is dead, also for somebody who kept a copy of the cookie.
    thief = httpx.AsyncClient(transport=bea.client._transport, base_url=ORIGIN, cookies=cookie)
    assert (await thief.get("/api/session")).status_code == 401
    again = await thief.post(
        "/api/login", json={"email": "bea@example.com", "password": BEAS_PASSWORD}, headers={"Origin": ORIGIN}
    )
    assert again.status_code == 401
    assert (await cal.get("/api/session")).status_code == 200


async def test_it_asks_for_the_password_again_and_limits_the_tries(make_wb: WbFactory) -> None:
    owner = await make_wb(env=ENV)
    bea = await sign_up(owner)
    bea_id = await user_id_of(owner, "bea@example.com")
    for body in ({}, {"confirm_email": "bea@example.com"}, {"password": PASSWORD}):
        r = await delete(bea, body)
        assert (r.status_code, r.json()["error"]["code"]) == (403, "invalid_credentials"), body
    for _ in range(LOGIN_PER_ADDRESS_LIMIT - 1):
        await delete(bea, {"password": "guess"})
    r = await delete(bea, {"password": BEAS_PASSWORD})
    assert (r.status_code, r.json()["error"]["code"]) == (429, "rate_limited")
    assert await query(owner, "select 1 from users where id = %s", bea_id)


async def test_the_owner_can_never_be_deleted(make_wb: WbFactory) -> None:
    owner = await make_wb(env=ENV)
    before = await everything(owner, OWNER_ID)
    for body in ({"password": PASSWORD}, {"confirm_email": OWNER_EMAIL}):
        r = await delete(owner, body)
        assert (r.status_code, r.json()["error"]["code"]) == (403, "account_protected")
    stored = (await query(owner, "select password_hash from users where id = %s", OWNER_ID))[0]["password_hash"]
    with pytest.raises(ApiError):
        await delete_account(owner.app.state.pool, owner.app.state.config, OWNER_ID, checked_hash=stored)
    assert await everything(owner, OWNER_ID) == before


async def test_an_account_made_with_google_types_its_address(make_wb: WbFactory) -> None:
    owner = await make_wb(env=ENV)
    bea = await sign_up(owner)
    await query(owner, "update users set password_hash = null, google_sub = 'g-1' where email = 'bea@example.com'")
    for body in ({}, {"password": BEAS_PASSWORD}, {"confirm_email": "cal@example.com"}):
        r = await delete(bea, body)
        assert (r.status_code, r.json()["error"]["code"]) == (422, "validation_error"), body
    assert (await delete(bea, {"confirm_email": " Bea@Example.com "})).status_code == 204
    assert not await query(owner, "select 1 from users where email = 'bea@example.com'")


async def test_a_plan_that_still_charges_has_to_be_ended_first(make_wb: WbFactory) -> None:
    owner = await make_wb(env=ENV)
    api = StandInApi(ORIGIN)  # as Stripe's test mode: the app asks it what is running
    owner.app.state.billing = Billing(owner.app.state.pool, "test", api, "secret", ORIGIN)
    bea = await sign_up(owner)
    assert (await bea.post("/api/billing/checkout", {"plan": "plus"})).status_code == 200
    r = await delete(bea, {"password": BEAS_PASSWORD})
    assert (r.status_code, r.json()["error"]["code"]) == (409, "plan_active")
    assert (await bea.get("/api/session")).status_code == 200
    next(iter(api.subscriptions.values()))["cancel_at_period_end"] = True
    assert (await delete(bea, {"password": BEAS_PASSWORD})).status_code == 204


async def test_the_export_holds_only_the_callers_rows_and_no_secrets(make_wb: WbFactory) -> None:
    owner, bea, _ = await two_people(make_wb)
    r = await bea.get("/api/account/export")
    assert r.status_code == 200 and r.headers["cache-control"] == "no-store"
    assert r.headers["content-disposition"].startswith("attachment;")
    tables = r.json()["tables"]
    assert set(tables) == set(EXPORTED) and all(tables.values())
    assert [u["email"] for u in tables["users"]] == ["bea@example.com"]
    bea_id = await user_id_of(owner, "bea@example.com")
    for table, rows in tables.items():
        key = "id" if table == "users" else "user_id"
        count = (await query(owner, f"select count(*) as n from {table} where {key} = %s", bea_id))[0]["n"]
        assert len(rows) == count, table
    for other in ("cal@example.com", "cal-label", "cal-subject", OWNER_EMAIL):
        assert other not in r.text
    for table, column in [(t, c) for t, columns in LEFT_OUT.items() for c in columns]:
        assert not any(column in row for row in tables[table]), (table, column)
        for row in await query(owner, f"select {column} as v from {table}"):
            if isinstance(row["v"], str) and len(row["v"]) > 10:
                assert row["v"] not in r.text, (table, column)
    for value in bea.client.cookies.values():
        assert value not in r.text
    signed_out = httpx.AsyncClient(transport=bea.client._transport, base_url=ORIGIN)
    assert (await signed_out.get("/api/account/export")).status_code == 401


async def test_every_personal_table_is_exported_and_goes_with_its_account(make_wb: WbFactory) -> None:
    owner = await make_wb()
    tables = await personal_tables(owner)
    assert set(EXPORTED) == {"users", *tables}
    for table in EXPORTED:
        columns = {
            r["c"]
            for r in await query(
                owner,
                "select column_name as c from information_schema.columns where table_schema = 'public' "
                "and table_name = %s",
                table,
            )
        }
        assert columns - {"user_id"} == {*EXPORTED[table], *LEFT_OUT.get(table, ())}, table
    cascading = await query(
        owner,
        "select conrelid::regclass::text as t from pg_constraint where contype = 'f' and confdeltype = 'c' "
        "and confrelid = 'users'::regclass",
    )
    # subscriptions cascades by way of users too; every table with a user_id has its own cascading key
    assert set(tables) <= {r["t"] for r in cascading}


async def test_unused_accounts_are_only_listed_unless_asked_and_used_ones_stay(make_wb: WbFactory) -> None:
    owner = await make_wb(env=ENV)
    await sign_up(owner, "idle@example.com")
    busy = await sign_up(owner, "busy@example.com", ["inbox"])
    assert (await busy.post("/api/threads/archive", {"thread_ids": ["s001"]})).status_code == 200
    db: Database = owner.app.state.pool
    now = clock.now() + timedelta(days=400)
    await query(owner, "delete from idempotency_keys")  # gone after two days

    assert await remove_unused_accounts(db, now=clock.now(), months=6, delete=True) == []  # too new
    with pytest.raises(ValueError, match="at least"):
        await remove_unused_accounts(db, now=now, months=1)
    everyone = await query(owner, "select * from users order by email")
    listed = await remove_unused_accounts(db, now=now, months=6)
    assert [r["email"] for r in listed] == ["idle@example.com"]
    assert await query(owner, "select * from users order by email") == everyone
    removed = await remove_unused_accounts(db, now=now, months=6, delete=True)
    assert [r["email"] for r in removed] == ["idle@example.com"]
    left = {r["email"] for r in await query(owner, "select email from users")}
    assert left == {OWNER_EMAIL, "busy@example.com"}
