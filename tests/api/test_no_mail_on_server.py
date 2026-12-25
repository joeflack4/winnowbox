"""By default the database holds none of the inbox: the server's memory does, and the browser's checkpoint refills it."""

from __future__ import annotations

import json
import shutil
from pathlib import Path
from typing import Any
from uuid import UUID

import pytest
from psycopg.types.json import Jsonb

from app.core.db import OWNER_ID
from app.core.migrate import MIGRATIONS_DIR, migrate
from app.gmail.fixtures import THREAD_IDS
from app.gmail.headerstore import MemoryStore, forget_memory
from tests.api.runhelpers import run_action
from tests.conftest import Wb, WbFactory
from tests.pgfixtures import owner_connect, system_connect

T = THREAD_IDS
LUNCH = "Lunch on Thursday?"


async def whole_database(dsn: str) -> str:
    """Every row of every table, as text."""
    async with await owner_connect(dsn) as conn:
        await conn.execute("select 1")
        await conn.execute("reset role")
        cur = await conn.execute(
            "select table_name as t from information_schema.tables where table_schema = 'public' and table_type = 'BASE TABLE'"
        )
        out = []
        for row in await cur.fetchall():
            rows = await conn.execute(f'select * from "{row["t"]}"')
            out.append(json.dumps(await rows.fetchall(), default=str))
        return "\n".join(out)


@pytest.fixture
async def real(make_wb: WbFactory) -> Wb:
    wb = await make_wb(gmail_mode="real", real_fake_gmail=True)
    forget_memory()
    return wb


async def test_after_sync_archive_and_reply_no_subject_or_sender_is_in_the_database(real: Wb) -> None:
    assert (await real.post("/api/sync", {"full": True})).status_code == 200
    key = "11111111-1111-4111-8111-111111111111"
    body = {"thread_ids": ["t09"], "add": [real.lid("finance")], "remove": []}
    first = await real.post("/api/threads/labels", body, key=key)
    assert first.json()["results"][0]["thread"]["subject"] == "Contract needs your signature"
    assert (await real.post("/api/threads/labels", body, key=key)).json() == first.json()  # a double click
    assert (await real.post("/api/threads/archive", {"thread_ids": ["t10"]})).status_code == 200
    stored = await whole_database(real.dsn)
    for mail in (LUNCH, "Contract needs", "Draft agenda", "ben@example.com", "legal@example.com"):
        assert mail not in stored


async def test_after_a_restart_changes_are_refused_untouched_until_the_checkpoint_is_back(real: Wb) -> None:
    gmail: Any = real.app.state.gmail
    checkpoint = (await real.post("/api/sync", {"full": True})).json()["checkpoint"]
    forget_memory()  # the process stopped
    gmail.add_message("t_new", from_owner=False, text="hello", subject="Brand new")
    before = gmail._threads["t08"]
    r = await real.post("/api/threads/archive", {"thread_ids": ["t08"]}, key="22222222-2222-4222-8222-222222222222")
    assert (r.status_code, r.json()["error"]["code"]) == (409, "mail_not_loaded")
    assert gmail._threads["t08"] == before
    assert (await real.post("/api/sync")).json()["error"]["code"] == "mail_not_loaded"

    listed = gmail.calls().count("list_inbox_thread_ids")
    synced = await real.post("/api/sync", {"checkpoint": checkpoint})
    assert synced.status_code == 200 and {"t08", "t_new"} <= synced.json()["threads"].keys()
    assert gmail.calls().count("list_inbox_thread_ids") == listed  # only what changed was read
    r = await real.post("/api/threads/archive", {"thread_ids": ["t08"]}, key="22222222-2222-4222-8222-222222222222")
    assert r.status_code == 200 and r.json()["inbox_patch"]["removed_thread_ids"] == ["t08"]


async def test_a_changed_or_foreign_checkpoint_is_not_used(real: Wb) -> None:
    good = (await real.post("/api/sync", {"full": True})).json()["checkpoint"]
    store = MemoryStore()
    assert store.restore(good, "k" * 40, None) is False  # made for another person
    assert store.restore(good, "x" * 40, None) is False
    assert store.restore("nonsense", "k" * 40, None) is False and store.empty
    forget_memory()
    r = await real.post("/api/sync", {"checkpoint": good[:-8] + "AAAAAAA="})
    assert r.status_code == 200 and "t08" in r.json()["threads"]  # read from Gmail instead


async def test_opting_in_keeps_the_copy_and_opting_out_removes_it(real: Wb) -> None:
    assert (await real.get("/api/settings")).json()["keep_mail_on_server"] is False
    await real.post("/api/sync", {"full": True})
    assert (await real.send("PATCH", "/api/settings", {"keep_mail_on_server": True})).status_code == 200
    assert LUNCH in await whole_database(real.dsn)
    forget_memory()
    assert "t08" in (await real.inbox())["threads"]  # a restart loses nothing
    assert (await real.post("/api/sync")).json()["checkpoint"] is None
    assert (await real.send("PATCH", "/api/settings", {"keep_mail_on_server": False})).status_code == 200
    assert LUNCH not in await whole_database(real.dsn)
    assert "t08" in (await real.inbox())["threads"]  # moved to memory, not lost


async def test_a_copy_that_another_release_left_is_removed_by_the_next_sync(real: Wb) -> None:
    await real.post("/api/sync", {"full": True})
    async with await owner_connect(real.dsn) as conn:
        await conn.execute(
            "insert into threads_cache (id, subject, sender, last_date, last_message_id, last_from_owner, label_ids, "
            "history_id) values ('t08', %s, 'x', now(), 'm', false, '{}', '1')",
            (LUNCH,),
        )
    assert LUNCH in await whole_database(real.dsn)
    assert (await real.post("/api/sync")).status_code == 200
    assert LUNCH not in await whole_database(real.dsn)


async def test_a_waiting_run_after_a_restart_has_its_labels_or_stays_queued(make_wb: WbFactory) -> None:
    wb = await make_wb(gmail_mode="real", runner_mode="local", real_fake_gmail=True)
    await wb.post("/api/sync", {"full": True})
    r = await run_action(wb, "classify-emails", ["t08"], "uncategorized")
    assert r.status_code == 202, r.text
    forget_memory()
    wb.app.state.gmail.fail_next("list_labels", "unavailable")
    assert (await wb.agent("GET", "/api/agent/jobs/next")).status_code == 204  # not claimed, so not lost
    job = (await wb.agent("GET", "/api/agent/jobs/next")).json()
    assert "- finance\n" in job["rules"]["text"] and job["threads"][0]["subject"] == LUNCH
    assert (await wb.get("/api/status")).json()["sync"]["synced_at"] is None


async def test_the_migration_keeps_the_guards_against_doing_things_twice(fresh_db: str, tmp_path: Path) -> None:
    before = tmp_path / "m"
    before.mkdir()
    for file in sorted(MIGRATIONS_DIR.glob("*.sql")):
        if file.name < "0017":
            shutil.copy(file, before)
    async with await system_connect(fresh_db) as conn:
        await migrate(conn, directory=before)
        for n, route in enumerate(("send-guard", "POST /api/threads/t08/reply", "PATCH /api/settings")):
            await conn.execute(
                "insert into idempotency_keys (user_id, key, route, request_hash, status, response_code, response) "
                "values (%s, %s, %s, 'h', 'done', 200, %s)",
                (OWNER_ID, UUID(int=n), route, None if n == 0 else Jsonb({"subject": LUNCH})),
            )
        await conn.commit()
        await migrate(conn)
        cur = await conn.execute("select route, response_code, response::text as r from idempotency_keys order by key")
        guard, reply, setting = await cur.fetchall()
        assert (guard["response_code"], reply["response_code"], setting["response_code"]) == (200, 500, 200)
        assert LUNCH not in reply["r"]
