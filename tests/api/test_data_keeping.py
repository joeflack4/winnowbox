"""What is deleted, and when (docs/PRIVACY.md): runs 30 days after they start, and what was stored from the owner's own
mailbox when it is disconnected or replaced. Each test also checks what has to stay. All people and mail are made up.
"""

from __future__ import annotations

import asyncio
import json
from collections.abc import Iterator
from contextlib import contextmanager
from datetime import timedelta
from typing import Any
from uuid import uuid4

import httpx
import pytest
import respx

from app.core import clock, retention
from app.core.db import OWNER_ID
from app.core.gmail_oauth import GOOGLE
from app.core.lifecycle import purge_now
from app.gmail import sync
from app.gmail.connections import forget_mail
from app.gmail.fake import FakeGmail
from tests.api.test_isolation import sign_up
from tests.conftest import Wb, WbFactory, patch
from tests.pgfixtures import system_connect

#: What a person set up. Nothing here may ever go.
KEPT = ("settings where key <> 'fresh_start_expired' and key not like 'gmail\\_%%'", "actions",
        "classification_rules", "users", "ai_spend")  # fmt: skip


async def sql(wb: Wb, query: str, params: tuple[Any, ...] = ()) -> list[dict[str, Any]]:
    async with await system_connect(wb.dsn) as conn:
        cur = await conn.execute(query, params)
        return list(await cur.fetchall()) if cur.description else []


async def a_run(wb: Wb, user: Any, run_id: str, days: int, status: str = "completed") -> None:
    """A run with a thread, started ``days`` ago; finished only if it is over."""
    made = clock.now() - timedelta(days=days)
    await sql(
        wb,
        "insert into runs (user_id, id, kind, status, nonce_hash, thread_ids, thread_subjects, created_at, finished_at) "
        "values (%s, %s, 'skill', %s, 'x', '{t1}', '{A made-up subject}', %s, %s)",
        (user, run_id, status, made, made if status == "completed" else None),
    )
    await sql(
        wb,
        "insert into run_threads (user_id, run_id, thread_id, action_id) "
        "select %s, %s, %s, id from actions where user_id = %s limit 1",
        (user, run_id, run_id, user),
    )


async def a_fresh_start(wb: Wb, user: Any, days: int, phase: str) -> str:
    """A Fresh Start run with an email, an approval and a batch that was never answered."""
    run = str(uuid4())
    made = clock.now() - timedelta(days=days)
    done = made if phase in ("ready", "cancelled", "failed") else None
    await sql(
        wb,
        "insert into fresh_start_runs (id, user_id, scope, depth, requested, phase, labels, created_at, finished_at) "
        "values (%s, %s, 'inbox', 'headers', 10, %s, '[]', %s, %s)",
        (run, user, phase, made, done),
    )
    await sql(
        wb,
        "insert into fresh_start_emails (user_id, run_id, position, thread_id, subject) values (%s, %s, 1, 't1', 's')",
        (user, run),
    )
    await sql(wb, "insert into fresh_start_approvals (id, user_id, run_id) values (gen_random_uuid(), %s, %s)",
              (user, run))  # fmt: skip
    await sql(
        wb,
        "insert into fresh_start_batches (user_id, run_id, emails, units, day) values (%s, %s, 3, 3, current_date)",
        (user, run),
    )
    return run


async def counted(wb: Wb, tables: tuple[str, ...]) -> list[int]:
    return [(await sql(wb, f"select count(*) as n from {t}", ()))[0]["n"] for t in tables]


@pytest.mark.parametrize("logins", ["single", "split"])
async def test_runs_go_30_days_after_they_start_and_nothing_else_does(make_wb: WbFactory, logins: str) -> None:
    wb = await make_wb(logins=logins, env={"SIGNUPS_OPEN": "1"})
    await sign_up(wb, "bea@example.com")
    bea = (await sql(wb, "select id from users where email = 'bea@example.com'"))[0]["id"]
    await a_run(wb, OWNER_ID, "old_done", 31)
    await a_run(wb, OWNER_ID, "old_open", 31, "needs_input")
    await a_run(wb, OWNER_ID, "new_done", 29)
    await a_run(wb, bea, "bea_new", 29, "needs_input")
    await a_fresh_start(wb, OWNER_ID, 31, "pass1")  # never finished: it used to stay for good
    newer = await a_fresh_start(wb, OWNER_ID, 29, "ready")
    old_beas = await a_fresh_start(wb, bea, 45, "ready")
    await sql(wb, "insert into fresh_start_usage (user_id, emails) values (%s, 10)", (bea,))
    await sql(wb, "update fresh_start_batches set state = 'reserved' where run_id = %s", (old_beas,))
    await sql(wb, "insert into ai_spend (user_id, day, micro_usd) values (%s, current_date - 60, 5)", (bea,))
    before = await counted(wb, KEPT)

    await purge_now(wb.app.state.pool)

    assert [r["id"] for r in await sql(wb, "select id from runs order by id")] == ["bea_new", "new_done"]
    assert [r["run_id"] for r in await sql(wb, "select run_id from run_threads order by run_id")] == [
        "bea_new",
        "new_done",
    ]
    for table in ("fresh_start_runs", "fresh_start_emails", "fresh_start_approvals", "fresh_start_batches"):
        column = "id" if table == "fresh_start_runs" else "run_id"
        left = await sql(wb, f"select user_id, {column} as run from {table}")
        assert [(r["user_id"], str(r["run"])) for r in left] == [(OWNER_ID, newer)], table
    assert (await sql(wb, "select emails from fresh_start_usage"))[0]["emails"] == 7  # the unanswered 3 came back
    flags = await sql(wb, "select user_id from settings where key = 'fresh_start_expired'")
    assert [r["user_id"] for r in flags] == [bea]  # the owner still has a run to look at
    assert await counted(wb, KEPT) == before


async def age(wb: Wb, days: int) -> None:
    """Every run so far was started ``days`` earlier. Expiry goes by the database's clock, so this is how time passes."""
    for table in ("runs", "fresh_start_runs"):
        await sql(wb, f"update {table} set created_at = created_at - %s", (timedelta(days=days),))


async def test_nothing_expired_is_shown_when_no_clean_up_has_run(make_wb: WbFactory) -> None:
    wb = await make_wb()
    labels = (await wb.get("/api/fresh-start")).json()
    body = {"limit": 5, "scope": "inbox", "depth": "headers", "presets": [p["key"] for p in labels["presets"]]}
    started = await wb.post("/api/fresh-start/runs", body)
    assert started.status_code == 201, started.text
    run = started.json()["id"]
    await a_run(wb, OWNER_ID, "asked", 0, "needs_input")

    async def seen() -> tuple[Any, bool, int]:
        view = (await wb.get("/api/fresh-start")).json()
        runs = (await wb.get("/api/runs")).json()
        return view["latest_run"] and view["latest_run"]["id"], view["expired_run"], len(runs)

    clock.set_now(clock.now() + timedelta(days=13))  # the app's clock doesn't decide what expires
    assert await seen() == (run, False, 1)
    await age(wb, 31)
    # The request remembers that nothing was due for 30 days, so nothing is deleted now: it is left out all the same.
    assert await seen() == (None, False, 0)
    assert (await sql(wb, "select count(*) as n from runs"))[0]["n"] == 1
    exported = (await wb.get("/api/account/export")).json()["tables"]
    for table in ("runs", "run_threads", "fresh_start_runs", "fresh_start_emails"):
        assert exported[table] == [], table
    retention._due.clear()  # as after the server has slept
    assert await seen() == (None, True, 0)
    assert (await sql(wb, "select count(*) as n from runs"))[0]["n"] == 0
    gone = await wb.post(f"/api/fresh-start/runs/{run}/step")
    assert gone.status_code == 404 and "30 days" in gone.json()["error"]["message"]
    assert (await wb.post("/api/fresh-start/runs", body)).status_code == 201
    assert (await seen())[1] is False


@pytest.mark.parametrize("trouble", ["locked", "broken"])
async def test_a_failed_clean_up_fails_no_request_and_shows_nothing(make_wb: WbFactory, trouble: str) -> None:
    wb = await make_wb()
    await a_fresh_start(wb, OWNER_ID, 40, "ready")
    await a_run(wb, OWNER_ID, "old", 40)
    retention._due.clear()
    other = await system_connect(wb.dsn)
    try:
        if trouble == "locked":
            await other.execute("select 1 from fresh_start_runs for update")
        else:

            async def boom(conn: Any) -> None:
                raise RuntimeError("made up")

            patch(retention, "delete_expired_runs", boom)
        async with asyncio.timeout(20):
            view = await wb.get("/api/fresh-start")
            runs = await wb.get("/api/runs")
        assert (view.status_code, runs.status_code) == (200, 200)
        assert view.json()["latest_run"] is None and runs.json() == []
        assert (await sql(wb, "select count(*) as n from runs"))[0]["n"] == 1  # still stored
    finally:
        await other.close()


async def test_disconnect_and_expiry_never_deadlock(make_wb: WbFactory) -> None:
    wb = await make_wb()
    await a_fresh_start(wb, OWNER_ID, 40, "ready")
    await a_run(wb, OWNER_ID, "old", 40)
    db = wb.app.state.pool

    async def disconnect() -> None:
        async with db.connection(OWNER_ID) as conn:
            await forget_mail(conn)

    async with db.connection(OWNER_ID) as clearing:  # the clearing has locked the Fresh Start runs
        await retention.see_expired(clearing)
        await clearing.execute("select 1 from fresh_start_runs for update")
        other = asyncio.create_task(disconnect())
        await asyncio.sleep(0.5)
        await retention.delete_expired_runs(clearing)  # and goes on to the runs
    await other
    assert (await sql(wb, "select count(*) as n from runs"))[0]["n"] == 0


async def test_a_repeated_click_after_a_disconnect_gets_no_old_answer(make_wb: WbFactory) -> None:
    wb = await make_wb()
    thread = next(iter((await wb.inbox())["threads"].values()))
    key = str(uuid4())
    body = {"thread_ids": [thread["id"]]}
    first = await wb.post("/api/threads/archive", body, key=key)
    assert first.status_code == 200
    async with wb.app.state.pool.connection(OWNER_ID) as conn:
        await forget_mail(conn)
    again = await wb.post("/api/threads/archive", body, key=key)
    assert again.status_code == 500 and again.json()["error"]["code"] == "internal_error"
    assert set(again.json()) == {"error"}


#: Put together here, so that no consumer address is written out in the repository (tests/test_no_private_data.py).
GMAIL, GOOGLEMAIL = "gmail" + ".com", "googlemail" + ".com"
OWN = f"own.box@{GMAIL}"


def mailbox_key(address: str = OWN, token: str = "made-up-token") -> dict[str, str]:
    secret = {"client_id": "made-up", "client_secret": "made-up", "refresh_token": token, "address": address}
    return {"WINNOWBOX_GMAIL": json.dumps(secret), "SIGNUPS_OPEN": "1"}


async def deploy(make_wb: WbFactory, env: dict[str, str]) -> Wb:
    """The app started again, as after a deploy, on the same database."""
    wb = await make_wb(gmail_mode="real", env=env)
    if wb.app.state.gmail is not None:  # the app made a client for the real mailbox: the fake stands in for it
        wb.app.state.gmail = FakeGmail(clock=clock.now)
    return wb


#: What came from a mailbox.
FROM_MAIL = ("threads_cache", "labels_cache", "runs", "run_threads", "fresh_start_runs", "fresh_start_emails",
             "fresh_start_approvals", "fresh_start_batches")  # fmt: skip


async def of(wb: Wb, user: Any) -> list[int]:
    return [(await sql(wb, f"select count(*) as n from {t} where user_id = %s", (user,)))[0]["n"] for t in FROM_MAIL]


async def fill(wb: Wb, user: Any, tag: str) -> None:
    await a_run(wb, user, f"run_{tag}", 1)
    await a_fresh_start(wb, user, 1, "ready")


async def owners_mail(make_wb: WbFactory, first: dict[str, str]) -> tuple[Wb, Any, list[int], list[int]]:
    """A deployment with data from the owner's mailbox and another person's runs."""
    wb = await deploy(make_wb, first)  # the first start: it takes note of the address and no more
    assert (await wb.send("PATCH", "/api/settings", {"keep_mail_on_server": True, "row_buttons": 7})).status_code == 200
    assert (await wb.post("/api/sync", {"full": True})).status_code == 200
    await sign_up(wb, "bea@example.com")
    bea = (await sql(wb, "select id from users where email = 'bea@example.com'"))[0]["id"]
    await fill(wb, OWNER_ID, "own")
    await fill(wb, bea, "bea")
    mine, hers = await of(wb, OWNER_ID), await of(wb, bea)
    assert all(mine)
    return wb, bea, mine, hers


async def test_no_start_or_deploy_deletes_the_owners_mail_data(make_wb: WbFactory) -> None:
    _wb, _bea, mine, _hers = await owners_mail(make_wb, mailbox_key())
    for env in (
        mailbox_key(),  # a deploy
        mailbox_key(token="another-made-up-token"),  # the same mailbox connected again
        mailbox_key(f"OwnBox+again@{GOOGLEMAIL}", "a-third-token"),  # and spelt another way
        {"SIGNUPS_OPEN": "1"},  # the secret is missing
        mailbox_key(f"renamed@{GMAIL}"),  # another address
        mailbox_key(f"renamed@{GMAIL}"),  # and again
        mailbox_key(),  # the secret put back
    ):
        again = await deploy(make_wb, env)
        assert await of(again, OWNER_ID) == mine, env
    assert again.app.state.gmail is not None  # the old address again: no question left
    again.app.state.gmail_disconnected = True  # Google refuses the token: still nothing is deleted
    assert (await again.get("/api/gmail/connection")).json()["state"] == "needs_reconnect"
    assert await of(again, OWNER_ID) == mine


@pytest.mark.parametrize("delete", [False, True])
async def test_the_owner_answers_about_another_address(make_wb: WbFactory, delete: bool) -> None:
    _, bea, mine, hers = await owners_mail(make_wb, mailbox_key())
    env = mailbox_key(f"renamed@{GMAIL}", "new-token")
    wb = await deploy(make_wb, env)
    kept = await counted(wb, KEPT)
    asked = (await wb.get("/api/gmail/connection")).json()
    assert asked["different_mailbox"] is True and asked["state"] == "not_connected"
    assert wb.app.state.gmail is None and (await wb.inbox())["threads"] == {}  # hidden while asked
    assert (await wb.post("/api/sync", {"full": True})).status_code == 502
    assert (await wb.get("/api/session")).json()["mailbox_id"] == "owner-0-asked"

    with patch_client():
        r = await wb.post("/api/gmail/connection/different-mailbox", {"delete_saved": delete})
    assert r.status_code == 200 and r.json()["state"] == "connected" and r.json()["different_mailbox"] is False
    assert await of(wb, OWNER_ID) == ([0] * len(FROM_MAIL) if delete else mine)
    assert await of(wb, bea) == hers and await counted(wb, KEPT) == kept
    assert (await wb.get("/api/session")).json()["mailbox_id"] == ("owner-1" if delete else None)
    after = await of(wb, OWNER_ID)
    late = await wb.post("/api/gmail/connection/different-mailbox", {"delete_saved": True})  # another tab
    assert late.status_code == 409 and late.json()["error"]["code"] == "already_answered"
    assert await of(wb, OWNER_ID) == after and await of(wb, bea) == hers
    again = await deploy(make_wb, env)  # answered once
    assert (await again.get("/api/gmail/connection")).json()["different_mailbox"] is False


@contextmanager
def patch_client() -> Iterator[None]:
    """The fake stands in for the client the app makes when the owner has answered."""
    with pytest.MonkeyPatch.context() as mp:
        mp.setattr(sync, "make_gmail_client", lambda config, secrets: FakeGmail(clock=clock.now))
        yield


async def test_the_owner_disconnects_their_gmail(make_wb: WbFactory) -> None:
    wb = await deploy(make_wb, mailbox_key())
    assert (await wb.send("PATCH", "/api/settings", {"keep_mail_on_server": True})).status_code == 200
    assert (await wb.post("/api/sync", {"full": True})).status_code == 200
    await sign_up(wb, "bea@example.com")
    bea = (await sql(wb, "select id from users where email = 'bea@example.com'"))[0]["id"]
    await fill(wb, OWNER_ID, "own")
    await fill(wb, bea, "bea")
    hers, kept = await of(wb, bea), await counted(wb, KEPT)
    assert (await wb.get("/api/gmail/connection")).json() == {
        "available": False, "state": "connected", "address": OWN, "connected_at": None, "owner": True,
        "different_mailbox": False
    }  # fmt: skip
    with respx.mock as google:
        revoke = google.post(GOOGLE.revoke).mock(return_value=httpx.Response(200))
        assert (await wb.send("DELETE", "/api/gmail/connection")).json() == {"revoked": True}
        assert (await wb.send("DELETE", "/api/gmail/connection")).status_code == 200  # twice is harmless
        assert revoke.call_count == 1
    for app in (wb, await deploy(make_wb, mailbox_key())):  # and it stays so after a deploy with the same key
        assert await of(app, OWNER_ID) == [0] * len(FROM_MAIL)
        assert app.app.state.gmail is None
        assert (await app.get("/api/gmail/connection")).json()["state"] == "not_connected"
        assert (await app.get("/api/status")).json()["gmail"]["state"] == "not_connected"
        assert (await app.post("/api/sync", {"full": True})).status_code == 502
    assert await of(wb, bea) == hers
    assert await counted(wb, KEPT) == kept

    back = await deploy(make_wb, mailbox_key(token="a-new-token"))  # the connect script again, then a deploy
    assert (await back.get("/api/gmail/connection")).json()["state"] == "connected"
    assert (await back.post("/api/sync", {"full": True})).status_code == 200
