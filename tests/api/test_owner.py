"""The owner's Accounts page, switching accounts off and on, the alerts to the owner and the sign-up bot check."""

from __future__ import annotations

import json
import logging
from datetime import timedelta
from typing import Any
from urllib.parse import parse_qs
from uuid import uuid4

import httpx
import psycopg
import pytest
import respx

from app.core import alerts, clock
from app.core.db import OWNER_ID, UserConnection
from app.core.turnstile import VERIFY_URL
from tests.api.test_isolation import sign_up
from tests.conftest import ORIGIN, OWNER_EMAIL, Wb, WbFactory
from tests.pgfixtures import system_connect

OPEN = {"SIGNUPS_OPEN": "1"}
BEA = "bea@example.com"
BEA_PASSWORD = "bea's own password"
SWITCHED_OFF = "This account is switched off."
SECRET_KEY = "secret-key-for-tests"
BOT_CHECK = {
    **OPEN,
    "WINNOWBOX_TURNSTILE": json.dumps({"site_key": "site-key-for-tests", "secret_key": SECRET_KEY}),
}


def browser(wb: Wb) -> httpx.AsyncClient:
    transport = httpx.ASGITransport(app=wb.app, raise_app_exceptions=False)
    return httpx.AsyncClient(transport=transport, base_url=ORIGIN)


async def log_in(wb: Wb, email: str = BEA, password: str = BEA_PASSWORD) -> httpx.Response:
    return await browser(wb).post("/api/login", json={"email": email, "password": password}, headers={"Origin": ORIGIN})


async def account(wb: Wb, email: str) -> dict[str, Any]:
    r = await wb.get("/api/owner/accounts")
    assert r.status_code == 200, r.text
    found: dict[str, Any] = next(a for a in r.json()["items"] if a["email"] == email)
    return found


async def switch(wb: Wb, account_id: str, enabled: bool) -> httpx.Response:
    return await wb.send("PATCH", f"/api/owner/accounts/{account_id}", {"enabled": enabled})


async def query(dsn: str, sql: str, *args: Any) -> list[dict[str, Any]]:
    async with await system_connect(dsn) as conn:
        return list(await (await conn.execute(sql, args)).fetchall())


async def test_only_the_owner_can_see_or_use_the_owner_api(make_wb: WbFactory) -> None:
    wb = await make_wb(env=OPEN)
    bea = await sign_up(wb)
    owner_id = str(OWNER_ID)
    bea_id = (await account(wb, BEA))["id"]
    stranger = Wb(app=wb.app, client=browser(wb), gmail=None, dsn=wb.dsn)
    for who in (bea, stranger):
        for response in (
            await who.get("/api/owner/accounts"),
            await switch(who, bea_id, False),
            await switch(who, owner_id, False),
            await who.send("PATCH", f"/api/owner/accounts/{bea_id}", {"enabled": "junk"}),
        ):
            assert response.status_code == 404, response.text
            assert response.json()["error"]["code"] == "not_found"
    assert (await account(wb, BEA))["enabled"]
    # The owner still needs the CSRF token and the app's own origin to change anything.
    for bad in ({"X-CSRF-Token": ""}, {"Origin": "https://evil.example.com"}):
        r = await wb.send("PATCH", f"/api/owner/accounts/{bea_id}", {"enabled": False}, headers=bad)
        assert r.status_code == 403, r.text
    assert (await account(wb, BEA))["enabled"]


async def test_switching_off_ends_sessions_and_sign_in_and_switching_on_restores(make_wb: WbFactory) -> None:
    wb = await make_wb(env=OPEN)
    bea = await sign_up(wb)
    assert (await bea.get("/api/inbox")).status_code == 200  # her session is in the cache now
    before = await query(wb.dsn, "select count(*) as n from actions where user_id <> %s", OWNER_ID)
    bea_id = (await account(wb, BEA))["id"]

    r = await switch(wb, bea_id, False)
    assert r.status_code == 200 and r.json() == {"id": bea_id, "enabled": False}, r.text
    kept = await query(wb.dsn, "select response::text as r from idempotency_keys where route like '%%/owner/%%'")
    assert len(kept) == 1 and BEA not in kept[0]["r"]
    for path in ("/api/session", "/api/inbox", "/api/fresh-start"):
        assert (await bea.get(path)).status_code == 401, path
    assert (await bea.post("/api/sync")).status_code == 401
    assert await query(wb.dsn, "select 1 from sessions where user_id = %s", bea_id) == []
    r = await log_in(wb)
    assert r.status_code == 403 and r.json()["error"] == {"code": "account_disabled", "message": SWITCHED_OFF}
    assert "set-cookie" not in r.headers
    # A wrong password learns nothing about the account.
    r = await log_in(wb, password="not her password")
    assert r.status_code == 401 and r.json()["error"]["code"] == "invalid_credentials"
    assert await query(wb.dsn, "select 1 from sessions where user_id = %s", bea_id) == []
    # Even a session row that somehow exists is never read for a switched-off account.
    await switch(wb, bea_id, True)
    again = await log_in(wb)
    assert again.status_code == 204
    async with await system_connect(wb.dsn) as conn:
        await conn.execute("update users set disabled_at = now() where id = %s", (bea_id,))
    cookie = again.cookies["winnowbox_session"]
    r = await browser(wb).get("/api/session", headers={"Cookie": f"winnowbox_session={cookie}"})
    assert r.status_code == 401
    async with await system_connect(wb.dsn) as conn:
        await conn.execute("update users set disabled_at = null where id = %s", (bea_id,))

    assert (await log_in(wb)).status_code == 204
    assert (await query(wb.dsn, "select count(*) as n from actions where user_id <> %s", OWNER_ID)) == before
    switches = await query(wb.dsn, "select account_id, by_account_id, enabled from account_switches order by id")
    assert [(str(s["account_id"]), s["by_account_id"], s["enabled"]) for s in switches] == [
        (bea_id, OWNER_ID, False),
        (bea_id, OWNER_ID, True),
    ]


async def test_the_owner_cannot_be_switched_off(make_wb: WbFactory) -> None:
    wb = await make_wb()
    r = await switch(wb, str(OWNER_ID), False)
    assert r.status_code == 422, r.text
    assert (await wb.get("/api/session")).status_code == 200
    assert (await switch(wb, str(uuid4()), False)).status_code == 404
    async with await system_connect(wb.dsn) as conn:  # the database refuses it too
        with pytest.raises(psycopg.errors.CheckViolation):
            await conn.execute("update users set disabled_at = now() where is_owner")


async def test_the_list_shows_use_and_no_secrets_and_the_app_role_cannot_reach_it(make_wb: WbFactory) -> None:
    wb = await make_wb(env=OPEN)
    bea = await sign_up(wb, features=["fresh_start"])
    async with await system_connect(wb.dsn) as conn:
        bea_id = (await (await conn.execute("select id from users where email = %s", (BEA,))).fetchone())["id"]  # type: ignore[index]
        await conn.execute("insert into fresh_start_usage (user_id, emails) values (%s, 7)", (bea_id,))
        await conn.execute("update users set google_sub = 'google-sub-for-tests' where id = %s", (bea_id,))
    r = await wb.get("/api/owner/accounts")
    assert r.headers["cache-control"] == "no-store"
    assert r.json()["total"] == 2
    assert [a["email"] for a in r.json()["items"]] == [OWNER_EMAIL, BEA]
    row = r.json()["items"][1]
    assert set(row) == {"id", "email", "is_owner", "features", "created_at", "last_sign_in_at", "enabled",
                        "fresh_start_used", "fresh_start_limit"}  # fmt: skip
    assert (row["features"], row["fresh_start_used"], row["fresh_start_limit"]) == (["fresh_start"], 7, 100)
    assert row["last_sign_in_at"] and row["enabled"]
    for secret in ("scrypt$", "google-sub-for-tests", bea.client.cookies["winnowbox_session"], "token", "password"):
        assert secret not in r.text

    conn = await UserConnection.open_for(wb.dsn, bea_id)
    try:
        for table in ("users", "account_switches", "owner_alerts"):
            with pytest.raises(psycopg.errors.InsufficientPrivilege):
                await conn.execute(f"select * from {table}")
            await conn.rollback()
    finally:
        await conn.close()
    protected = await query(
        wb.dsn, "select relname from pg_class where relname in ('account_switches', 'owner_alerts') and relrowsecurity"
    )
    assert len(protected) == 2


def sent(caplog: pytest.LogCaptureFixture) -> list[str]:
    records = [json.loads(r.getMessage()) for r in caplog.records if r.name == "winnowbox.errors.report"]
    assert all(r["severity"] == "ERROR" and "@example.com" not in r["message"] for r in records)
    return [r["message"] for r in records if "owner alert" in r["message"]]


async def test_a_jump_in_sign_ups_alerts_once_an_hour(make_wb: WbFactory, caplog: pytest.LogCaptureFixture) -> None:
    caplog.set_level(logging.ERROR, "winnowbox.errors.report")
    wb = await make_wb(env={**OPEN, "SIGNUP_ALERT_PER_HOUR": "2"})
    now = clock.now()
    for n in range(2):
        await sign_up(wb, f"p{n}@example.com")
    assert sent(caplog) == []  # "more than 2"
    await sign_up(wb, "p2@example.com")
    await sign_up(wb, "p3@example.com")
    assert len(sent(caplog)) == 1 and "3 new accounts" in sent(caplog)[0]
    clock.set_now(now + timedelta(hours=1, minutes=5))
    for n in range(4, 7):
        await sign_up(wb, f"p{n}@example.com")
    assert len(sent(caplog)) == 2


async def test_the_daily_ai_limit_alerts_once_a_day(make_wb: WbFactory, caplog: pytest.LogCaptureFixture) -> None:
    caplog.set_level(logging.ERROR, "winnowbox.errors.report")
    wb = await make_wb(env={"FRESH_START_DAILY_LIMIT": "3", "SIGNUPS_OPEN": "1"})
    db, now = wb.app.state.pool, clock.now()
    await alerts.daily_limit(db, cap=3, now=now, refused=False)
    assert sent(caplog) == []
    wb = await sign_up(wb, "bea@example.com", ["fresh_start"])  # the owner has no limit
    r = await wb.post("/api/fresh-start/runs", {"limit": 30, "scope": "all_mail", "depth": "headers",
                                                "presets": ["work"]})  # fmt: skip
    assert r.status_code == 201, r.text
    for _ in range(4):
        r = await wb.post(f"/api/fresh-start/runs/{r.json()['id']}/step")
        assert r.status_code == 200, r.text
    assert r.json()["pause_reason"] == "daily_limit"
    assert len(sent(caplog)) == 1 and "daily AI limit" in sent(caplog)[0]
    await alerts.daily_limit(db, cap=3, now=now + timedelta(days=1), refused=True)
    assert len(sent(caplog)) == 2


async def try_sign_up(wb: Wb, email: str, **extra: str) -> httpx.Response:
    body = {"email": email, "password": "a long enough password", "features": ["inbox"], **extra}
    return await browser(wb).post("/api/signup", json=body, headers={"Origin": ORIGIN})


async def test_without_the_turnstile_secret_nothing_changes(make_wb: WbFactory) -> None:
    wb = await make_wb(env=OPEN)
    assert (await wb.get("/api/public-config")).json()["turnstile_site_key"] is None
    csp = (await wb.get("/api/public-config")).headers["content-security-policy"]
    assert "cloudflare" not in csp and "frame-src" not in csp
    with respx.mock(assert_all_called=False) as mock:
        cloudflare = mock.post(VERIFY_URL)
        assert (await try_sign_up(wb, BEA)).status_code == 204
        assert not cloudflare.called


async def test_with_the_turnstile_secret_a_sign_up_needs_a_passed_check(
    make_wb: WbFactory, caplog: pytest.LogCaptureFixture
) -> None:
    caplog.set_level(logging.ERROR, "winnowbox.errors.report")
    wb = await make_wb(env=BOT_CHECK)
    public = await wb.get("/api/public-config")
    assert public.json()["turnstile_site_key"] == "site-key-for-tests" and SECRET_KEY not in public.text
    csp = public.headers["content-security-policy"]
    assert "script-src 'self' https://challenges.cloudflare.com;" in csp
    assert "frame-src https://challenges.cloudflare.com" in csp
    with respx.mock() as mock:

        def answer(request: httpx.Request) -> httpx.Response:
            form = {k: v[0] for k, v in parse_qs(request.content.decode()).items()}
            assert form["secret"] == SECRET_KEY
            if form["response"] == "boom":
                raise httpx.ConnectError("down")
            if form["response"] == "broken":
                return httpx.Response(500, text="no")
            if form["response"] == "bad-secret":
                return httpx.Response(400, json={"success": False, "error-codes": ["invalid-input-secret"]})
            action = "login" if form["response"] == "elsewhere" else "signup"
            return httpx.Response(200, json={"success": form["response"] != "bad", "action": action})

        mock.post(VERIFY_URL).mock(side_effect=answer)
        for n, extra in enumerate(({}, {"turnstile_token": "bad"}, {"turnstile_token": "boom"},
                                   {"turnstile_token": "broken"}, {"turnstile_token": "elsewhere"})):  # fmt: skip
            r = await try_sign_up(wb, f"bot{n}@example.com", **extra)
            assert r.status_code == 403 and r.json()["error"]["code"] == "bot_check_failed", r.text
            assert "set-cookie" not in r.headers
        assert await query(wb.dsn, "select 1 from users where not is_owner") == []
        assert sent(caplog) == []
        clock.set_now(clock.now() + timedelta(hours=2))  # past the limit on tries from one address
        assert (await try_sign_up(wb, "bot9@example.com", turnstile_token="bad-secret")).status_code == 403
        assert len(sent(caplog)) == 1 and "refused our secret key" in sent(caplog)[0]
        assert SECRET_KEY not in caplog.text
        assert (await try_sign_up(wb, BEA, turnstile_token="good")).status_code == 204
