"""Nothing logged holds mail content or secrets, and a failed commit is never answered as a success."""

from __future__ import annotations

import logging
from typing import Any

import pytest
from psycopg import AsyncConnection

from app.core.db import Database
from app.gmail.fixtures import OWNER_ADDRESS, THREAD_IDS
from tests.api.runhelpers import install_recorder
from tests.conftest import AGENT_TOKEN, ORIGIN, OWNER_EMAIL, PASSWORD, Wb, WbFactory, patch

T = THREAD_IDS
SECRET_TEXT = "ZEBRA-SECRET-BODY-4417"
SECRET_SUBJECT = "QUOKKA-PRIVATE-SUBJECT-9921"
SECRET_ADDRESS = "wombat.private@example.net"


async def test_nothing_sensitive_is_logged_through_a_whole_scenario(
    make_wb: WbFactory, caplog: pytest.LogCaptureFixture
) -> None:
    caplog.set_level(logging.DEBUG)
    wb = await make_wb(test_hooks=True)
    assert wb.gmail is not None
    wb.gmail.add_message("secret1", from_owner=False, text=SECRET_TEXT, subject=SECRET_SUBJECT)
    rec = install_recorder(wb)
    # sign-in failure and success, reading, writing, sending, running, the agent callback, failures
    await wb.client.post(
        "/api/login", json={"email": OWNER_EMAIL, "password": "not-" + PASSWORD}, headers={"Origin": ORIGIN}
    )
    await wb.get("/api/inbox")
    await wb.get("/api/threads/secret1")
    await wb.post("/api/threads/archive", {"thread_ids": ["secret1"]})
    wb.gmail.add_message("secret2", from_owner=False, text=SECRET_TEXT, subject=SECRET_SUBJECT)
    first = wb.gmail._threads["secret2"][0]
    await wb.post(
        "/api/threads/secret2/reply",
        {"to": [SECRET_ADDRESS], "cc": [], "text": SECRET_TEXT, "in_reply_to_message_id": first.id},
    )
    wb.gmail.fail_next("modify_thread", "unavailable")
    await wb.post("/api/threads/labels", {"thread_ids": ["secret2"], "add": [wb.lid("news")], "remove": []})
    wb.gmail.fail_next("list_labels", "auth")
    await wb.post("/api/threads/labels", {"thread_ids": ["secret2"], "add": [wb.lid("news")], "remove": []})
    await wb.post("/api/classify-all")
    nonce = rec.jobs[-1].nonce if rec.jobs else "n"
    for run in (await wb.get("/api/runs")).json():
        await wb.agent(
            "POST",
            f"/api/agent/runs/{run['id']}/result",
            {
                "nonce": nonce,
                "status": "completed",
                "result": {"items": [{"thread_id": "secret2", "label": SECRET_SUBJECT, "reason": SECRET_TEXT}]},
            },
        )
    await wb.client.post("/api/test/gmail/fail-next", json={"op": "get_thread", "error": "unavailable"})
    await wb.get("/api/threads/secret2")

    # an unhandled exception whose message holds mail content
    async def explode(*_: Any, **__: Any) -> Any:
        raise RuntimeError(f"{SECRET_SUBJECT} {SECRET_TEXT} {SECRET_ADDRESS} {AGENT_TOKEN}")

    patch(wb.gmail, "list_labels", explode)
    r = await wb.get("/api/labels")
    assert r.status_code == 500 and r.json()["error"]["code"] == "internal_error"
    assert SECRET_TEXT not in r.text and SECRET_SUBJECT not in r.text
    r = await wb.post("/api/labels", {"name": "boom"})
    assert r.status_code == 500

    everything = "\n".join(
        [rec.getMessage() + " " + (rec.exc_text or "") + str(rec.exc_info) + str(rec.args) for rec in caplog.records]
    )
    assert everything, "the scenario should have logged something"
    for secret in (SECRET_TEXT, SECRET_SUBJECT, SECRET_ADDRESS, AGENT_TOKEN, PASSWORD, OWNER_ADDRESS, "example.com"):
        assert secret not in everything, secret
    assert any("RuntimeError" in rec.getMessage() for rec in caplog.records)  # the type is logged, nothing else


async def test_a_failed_commit_is_never_answered_as_a_success(
    make_wb: WbFactory, monkeypatch: pytest.MonkeyPatch
) -> None:
    """``Depends(get_conn, scope="function")``: the commit happens before the response is sent."""
    wb = await make_wb()
    original = Database.connection
    from contextlib import asynccontextmanager

    @asynccontextmanager
    async def failing_commit(self: Database, user_id: Any) -> Any:
        async with original(self, user_id) as conn:
            real_commit = conn.commit
            count = 0

            async def commit() -> None:
                nonlocal count
                count += 1
                if count > 1:  # the first commit is the idempotency claim; the one that keeps the work fails
                    raise RuntimeError("commit failed")
                await real_commit()

            conn.commit = commit  # type: ignore[method-assign]
            yield conn

    monkeypatch.setattr(Database, "connection", failing_commit)
    r = await wb.send("PATCH", "/api/settings", {"label_order": ["zzz"]})
    assert r.status_code == 500 and r.json()["error"]["code"] == "internal_error"
    monkeypatch.undo()
    assert (await wb.get("/api/settings")).json()["label_order"] == []  # nothing was kept


async def test_gmail_error_handlers_cover_every_family(wb: Wb) -> None:
    assert wb.gmail is not None
    for failure, status, code in (
        ("unavailable", 502, "gmail_unavailable"),
        ("auth", 502, "gmail_unavailable"),
        ("rate_limited", 429, "rate_limited"),
        ("not_found", 404, "not_found"),
    ):
        wb.gmail.fail_next("list_labels", failure)  # type: ignore[arg-type]
        r = await wb.get("/api/labels")
        assert (r.status_code, r.json()["error"]["code"]) == (status, code), failure
        if failure == "rate_limited":
            assert int(r.headers["retry-after"]) >= 1
    # an unexpected Gmail error deep inside a read also answers cleanly
    wb.gmail.fail_next("list_inbox_thread_ids", "unavailable")
    assert (await wb.get("/api/inbox")).status_code == 502


async def test_stored_idempotency_answers_hold_no_message_text(wb: Wb) -> None:
    assert wb.gmail is not None
    wb.gmail.add_message("sec", from_owner=False, text=SECRET_TEXT, subject="plain subject")
    first = wb.gmail._threads["sec"][0]
    await wb.post(
        "/api/threads/sec/reply",
        {"to": ["a@example.com"], "cc": [], "text": SECRET_TEXT, "in_reply_to_message_id": first.id},
    )
    await wb.post("/api/sync")
    conn: AsyncConnection[Any] = await AsyncConnection.connect(wb.dsn)
    try:
        cur = await conn.execute("select response::text from idempotency_keys")
        stored = " ".join(str(row[0]) for row in await cur.fetchall())
        cur = await conn.execute("select args::text || coalesce(result::text, '') from runs")
        stored += " ".join(str(row[0]) for row in await cur.fetchall())
    finally:
        await conn.close()
    assert SECRET_TEXT not in stored and "Organized" not in stored and "organize_text" not in stored
