"""By default the database holds none of the inbox: the server's memory does, and the browser's checkpoint refills it."""

from __future__ import annotations

import json
from typing import Any

import pytest

from app.gmail.fixtures import THREAD_IDS
from app.gmail.headerstore import MemoryStore, forget_memory
from tests.conftest import Wb, WbFactory
from tests.pgfixtures import owner_connect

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
