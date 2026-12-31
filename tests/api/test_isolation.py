"""One person can never reach another's data, mailbox, runner or secrets (docs/plans/accounts-and-fresh-start.md)."""

from __future__ import annotations

import json
from typing import Any
from uuid import uuid4

import httpx
import psycopg
import pytest

from app.core.auth import hash_password
from app.core.config import CoreSecrets, config_for
from app.core.db import OWNER_ID, UserConnection
from app.core.isolation import IsolationError, verify_isolation
from app.gmail.fake import FakeGmail
from tests.api.test_security import BODIES, SAFE, kind, served_routes
from tests.conftest import AGENT_TOKEN, ORIGIN, OWNER_EMAIL, PASSWORD, Wb, WbFactory
from tests.pgfixtures import owner_connect, system_connect

SECRET = "OWNERS-PRIVATE-WORDS"
PERSONAL_TABLES = (
    "settings", "actions", "skills", "pipeline_steps", "classification_rules", "runs", "run_threads",
    "idempotency_keys", "sync_state", "labels_cache", "threads_cache", "fresh_start_runs", "fresh_start_emails",
    "fresh_start_batches", "fresh_start_usage", "sample_mailboxes", "fresh_start_approvals",
    "gmail_connections", "gmail_connect_states", "ai_connections", "ai_choice", "ai_oauth_states",
    "local_ai_jobs",
    "ai_agreements", "ai_spend", "ai_spend_holds",
)  # fmt: skip


async def sign_up(wb: Wb, email: str = "bea@example.com", features: list[str] | None = None) -> Wb:
    """A second browser, signed in to a new account."""
    client = httpx.AsyncClient(transport=httpx.ASGITransport(app=wb.app, raise_app_exceptions=False), base_url=ORIGIN)
    r = await client.post(
        "/api/signup",
        json={"email": email, "password": "bea's own password", "features": features or ["inbox"]},
        headers={"Origin": ORIGIN},
    )
    assert r.status_code == 204, r.text
    other = Wb(app=wb.app, client=client, gmail=None, dsn=wb.dsn)
    other.csrf = (await client.get("/api/session")).json()["csrf_token"]
    return other


async def rows(dsn: str, user_id: Any) -> dict[str, list[str]]:
    """Every row of one person, seen from above."""
    async with await system_connect(dsn) as conn:
        out = {}
        for table in PERSONAL_TABLES:
            cur = await conn.execute(f"select * from {table} where user_id = %s", (user_id,))
            out[table] = sorted(json.dumps(r, default=str, sort_keys=True) for r in await cur.fetchall())
        return out


@pytest.fixture
async def live(make_wb: WbFactory) -> Wb:
    """Like the live app: real Gmail (a fake stands in for Google) and the Claude routine, both the owner's."""
    wb = await make_wb(
        gmail_mode="real",
        runner_mode="routine",
        real_fake_gmail=True,
        env={
            "SIGNUPS_OPEN": "1",
            "WINNOWBOX_CLAUDE": json.dumps({"fire_url": f"https://example.com/{SECRET}", "fire_token": SECRET}),
        },
    )
    assert (await wb.send("PATCH", "/api/settings", {"keep_mail_on_server": True})).status_code == 200
    assert (await wb.post("/api/sync")).status_code == 200
    async with await owner_connect(wb.dsn) as conn:
        await conn.execute("update threads_cache set subject = %s || ' ' || subject", (SECRET,))
        await conn.execute("update classification_rules set general = %s", (SECRET,))
        await conn.execute(
            "insert into runs (id, action_id, kind, status, thread_ids, nonce_hash) select 'run_OWNER', id, 'skill', "
            "'running', '{t01}', 'x' from actions where seed_key = 'classify-emails'"
        )
        await conn.execute(
            "insert into run_threads (run_id, thread_id, action_id) select id, 't01', action_id from runs"
        )
    return wb


async def test_no_route_lets_a_new_person_see_or_change_the_owners_data(live: Wb) -> None:
    owner_actions = [a["id"] for a in (await live.get("/api/actions")).json()]
    before = await rows(live.dsn, OWNER_ID)
    assert live.gmail is not None
    live.gmail._calls.clear()
    bea = await sign_up(live)

    tried = 0
    for route in served_routes(live.app):
        if not route.path.startswith("/api/") or kind(route) != "session":
            continue
        for method in sorted(route.methods - {"HEAD", "OPTIONS"}):
            op = route.operation_id or ""
            if op in ("logout", "changePassword", "deleteAccount"):
                continue
            for owned in ("t01", "run_OWNER", owner_actions[0], owner_actions[-1], "Label_1"):
                body = None if method in SAFE else BODIES[op]
                r = await bea.send(method, route.path.replace("{id}", str(owned)), body)
                assert r.status_code < 500 or r.json()["error"]["code"] == "gmail_unavailable", (op, r.text)
                assert SECRET not in r.text, op
                assert r.status_code != 403 or r.json()["error"]["code"] in ("action_locked", "payments_closed"), (
                    op,
                    r.text,
                )
                tried += 1
                if "{id}" not in route.path:
                    break
    assert tried > 40
    assert await rows(live.dsn, OWNER_ID) == before
    assert live.gmail.calls() == []  # nothing reached the owner's mailbox
    assert (await live.get("/api/runs/run_OWNER")).status_code == 200
    assert (await bea.get("/api/runs/run_OWNER")).status_code == 404


async def test_a_new_person_gets_sample_mail_the_sample_runner_and_no_secrets(live: Wb) -> None:
    bea, cal = await sign_up(live), await sign_up(live, "cal@example.com", ["fresh_start"])
    session = (await bea.get("/api/session")).json()
    assert session["mode"] == {"gmail": "demo", "runner": "demo"}
    assert session["user"] == {
        "email": "bea@example.com", "is_owner": False, "features": ["inbox"], "must_change_password": False,
        "mailbox": "sample", "has_password": True,
    }  # fmt: skip
    owner = (await live.get("/api/session")).json()
    assert owner["mode"] == {"gmail": "real", "runner": "routine"} and owner["user"]["mailbox"] == "gmail"
    keys = {a["key"] for a in (await bea.get("/api/actions")).json()}
    assert not keys & {"apply-to-jobs", "list-job-postings", "update-workflowy"}
    # the same made-up emails, and still each their own mailbox
    assert (await bea.post("/api/threads/archive", {"thread_ids": ["s001"]})).status_code == 200
    assert "s001" not in (await bea.inbox())["threads"]
    assert "s001" in (await cal.inbox())["threads"]
    samples, owners = set((await cal.inbox())["threads"]), set((await live.inbox())["threads"])
    assert owners and not samples & owners

    config = live.app.state.config.model_copy(update={"core": CoreSecrets(session_key="s" * 40, database_url="x")})
    theirs = config_for(config, is_owner=False)
    assert theirs.claude_secrets is None and theirs.gmail_secrets is None and theirs.database_url == ""
    assert theirs.core == CoreSecrets()


async def test_the_same_ids_and_keys_do_not_clash(live: Wb) -> None:
    bea = await sign_up(live)
    key = str(uuid4())
    mine = await live.send("PATCH", "/api/settings", {"row_buttons": 3}, key=key)
    hers = await bea.send("PATCH", "/api/settings", {"row_buttons": 7}, key=key)
    assert (mine.json()["row_buttons"], hers.json()["row_buttons"]) == (3, 7)
    assert (await live.get("/api/settings")).json()["row_buttons"] == 3


async def test_the_agent_token_acts_for_the_owner_only(live: Wb) -> None:
    bea = await sign_up(live)
    async with await system_connect(live.dsn) as conn:
        cur = await conn.execute("select id from users where not is_owner")
        row = await cur.fetchone()
    assert row is not None
    async with await UserConnection.open_for(live.dsn, row["id"]) as conn:
        await conn.execute(
            "insert into runs (id, kind, status, nonce_hash) values ('run_BEA', 'list_skills', 'running', %s)",
            (__import__("hashlib").sha256(b"n").hexdigest(),),
        )
    r = await live.agent("POST", "/api/agent/runs/run_BEA/result", {"nonce": "n", "status": "failed"})
    assert r.status_code >= 400
    assert (await bea.get("/api/runs/run_BEA")).json()["status"] == "running"
    assert AGENT_TOKEN


async def test_the_connection_itself_keeps_people_apart(live: Wb) -> None:
    stranger = await UserConnection.open_for(live.dsn, uuid4())
    try:
        for end in (stranger.commit, stranger.rollback, stranger.commit):  # scoped again after each of them
            for table in PERSONAL_TABLES:
                cur = await stranger.execute(f"select * from {table}")
                assert await cur.fetchall() == [], table
            await end()
        for forbidden in (
            "users",
            "sessions",
            "login_failures",
            "signup_attempts",
            "known_devices",
            "schema_migrations",
        ):
            with pytest.raises(psycopg.errors.InsufficientPrivilege):
                await stranger.execute(f"select * from {forbidden}")
            await stranger.rollback()
        with pytest.raises(psycopg.errors.InsufficientPrivilege):  # writing a row for someone else
            await stranger.execute("insert into settings (user_id, key, value) values (%s, 'x', '1')", (OWNER_ID,))
        await stranger.rollback()
        with pytest.raises(NotImplementedError):
            stranger.transaction()
        stranger.user_id = None
        with pytest.raises(RuntimeError):
            await stranger.execute("select 1")
    finally:
        await stranger.close()

    async with await owner_connect(live.dsn) as conn:  # nor can a row point at someone else's
        await conn.execute("select set_config('app.user_id', '', true)")
        cur = await conn.execute("select count(*) as n from threads_cache")
        assert (await cur.fetchone())["n"] == 0  # type: ignore[index]


async def test_start_up_refuses_a_table_without_protection(live: Wb) -> None:
    db = live.app.state.pool
    await verify_isolation(db)
    async with await system_connect(live.dsn) as conn:
        await conn.execute("create table forgotten (user_id uuid, note text)")
        await conn.execute("grant select on forgotten to winnowbox_app")
    with pytest.raises(IsolationError, match="forgotten"):
        await verify_isolation(db)


async def test_a_temporary_password_opens_nothing_but_the_password_change(make_wb: WbFactory) -> None:
    wb = await make_wb(login=False)
    async with await system_connect(wb.dsn) as conn:
        await conn.execute(
            "update users set must_change_password = true, password_hash = %s", (hash_password(PASSWORD, n=2**4),)
        )
    await wb.login()
    assert (await wb.get("/api/session")).json()["user"]["must_change_password"] is True
    r = await wb.get("/api/inbox")
    assert (r.status_code, r.json()["error"]["code"]) == (403, "password_change_required")
    r = await wb.post("/api/account/password", {"current_password": PASSWORD, "new_password": "brand new words"})
    assert r.status_code == 204
    assert (await wb.get("/api/inbox")).status_code == 200


async def test_features_and_closed_sign_ups(make_wb: WbFactory) -> None:
    wb = await make_wb()
    assert (await wb.client.get("/api/public-config")).json() == {
        "signups_open": False,
        "google_sign_in": False,
        "turnstile_site_key": None,
    }
    body = {"email": "x@example.com", "password": "long enough words", "features": ["inbox"]}
    r = await wb.client.post("/api/signup", json=body, headers={"Origin": ORIGIN})
    assert (r.status_code, r.json()["error"]["code"]) == (403, "signups_closed")
    r = await wb.send("PATCH", "/api/account", {"features": ["fresh_start"]})
    assert r.json()["features"] == ["fresh_start"] and r.json()["email"] == OWNER_EMAIL
    assert (await wb.get("/api/session")).json()["user"]["features"] == ["fresh_start"]
    assert isinstance(wb.app.state.gmail, FakeGmail)


async def test_one_account_cannot_slow_or_fill_the_app(live: Wb, monkeypatch: pytest.MonkeyPatch) -> None:
    import time

    from app.core import idempotency
    from app.domain.jobs import parse_job_postings_reply

    started = time.perf_counter()
    for evil in (" " * 100_000, "a " * 1400, "a: " * 900, "a - " * 700):
        parse_job_postings_reply(f"Job postings:\n1. {evil}x")
    assert time.perf_counter() - started < 2

    bea = await sign_up(live)
    messages = (await bea.get("/api/threads/s001")).json()["messages"]
    body = {"to": ["a@example.com"], "cc": [], "text": "x" * 90_000, "in_reply_to_message_id": messages[-1]["id"]}
    codes = []
    for i in range(14):
        body["text"] = f"{i}" + "x" * 90_000
        codes.append((await bea.post("/api/threads/s001/reply", body)).status_code)
    assert set(codes) == {200}
    async with await system_connect(live.dsn) as conn:  # the text of replies is not kept, so they take little room
        cur = await conn.execute("select length(state::text) as n from sample_mailboxes")
        row = await cur.fetchone()
    assert row is not None and row["n"] < 20_000
    monkeypatch.setattr("app.gmail.sample.MAX_STATE_CHARS", 100)
    assert (await bea.post("/api/threads/s001/reply", body | {"text": "one more"})).status_code == 502

    monkeypatch.setattr(idempotency, "CHANGES_PER_HOUR", 16)
    codes = [(await bea.send("PATCH", "/api/settings", {"row_buttons": 3})).status_code for _ in range(4)]
    assert codes[-1] == 429
    assert (await live.send("PATCH", "/api/settings", {"row_buttons": 3})).status_code == 200

    big = "x" * (3 * 1024 * 1024)
    r = await live.client.post(
        "/api/login", content=big, headers={"Origin": ORIGIN, "Content-Type": "application/json"}
    )
    assert r.status_code == 413 and "x-content-type-options" in r.headers

    async def pieces() -> Any:
        for _ in range(3):
            yield b"x" * (1024 * 1024)

    r = await live.client.post("/api/login", content=pieces(), headers={"Origin": ORIGIN})
    assert r.status_code == 413
