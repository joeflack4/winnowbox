"""Inbox, status and sync, in demo mode and in real mode (the fake mailbox standing in for Google)."""

from __future__ import annotations

from typing import Any

from app.api.inboxdata import MAX_ORGANIZE_READS
from app.gmail.base import GmailThread
from app.gmail.fixtures import THREAD_IDS
from tests.conftest import Wb, WbFactory, patch

T = THREAD_IDS


def section(inbox: dict[str, Any], key: str) -> dict[str, Any]:
    found: dict[str, Any] = next(s for s in inbox["sections"] if s["key"] == key)
    return found


async def test_demo_inbox_shape(wb: Wb) -> None:
    inbox = await wb.inbox()
    assert inbox["sections"][0]["key"] == "uncategorized" and inbox["sections"][0]["kind"] == "uncategorized"
    assert inbox["complete"] is True and inbox["synced_at"]
    assert T["archived"] not in inbox["threads"] and T["trashed"] not in inbox["threads"]
    assert T["news"] in section(inbox, wb.lid("news"))["thread_ids"]
    # a thread with two labels is in both sections, once in each
    assert T["two_base_labels"] in section(inbox, wb.lid("finance"))["thread_ids"]
    assert T["two_base_labels"] in section(inbox, wb.lid("receipts"))["thread_ids"]
    # a thread with only a priority label is Uncategorized, and the priority is a chip
    assert T["priority_only"] in section(inbox, "uncategorized")["thread_ids"]
    assert inbox["threads"][T["priority_only"]]["chips"] == ["priority:high"]
    assert "old-projects" not in [s["title"] for s in inbox["sections"]]
    assert {lb["name"] for lb in inbox["labels"]} >= {"news", "?news"}
    assert all(lb["name"] not in ("INBOX", "SENT") for lb in inbox["labels"])
    ai = next(lb for lb in inbox["labels"] if lb["name"] == "?news")
    assert ai["is_ai"] and ai["base_name"] == "news"


async def test_every_section_carries_its_resolved_actions(wb: Wb) -> None:
    inbox = await wb.inbox()
    actions = {a["id"]: a for a in (await wb.get("/api/actions")).json()}

    def first(sec: dict[str, Any]) -> str:
        return str(actions[sec["action_ids"][0]]["handler"])

    assert first(section(inbox, "uncategorized")) == "classify"
    assert first(section(inbox, wb.lid("?news"))) == "confirm_classification"
    assert first(section(inbox, wb.lid("job-hunt"))) == "apply_to_jobs"
    assert "apply_to_jobs" not in [actions[i]["handler"] for i in section(inbox, wb.lid("?job-hunt"))["action_ids"]]


async def test_organize_stage_and_text(wb: Wb) -> None:
    threads = (await wb.inbox())["threads"]
    assert threads[T["organized_copy"]]["organize_stage"] == "copy"
    assert threads[T["organized_copy"]]["organize_text"].startswith("- Budget")
    assert threads[T["organized_then_newer"]]["organize_stage"] == "run"
    assert "organize_text" not in threads[T["organized_then_newer"]]
    assert "organize_text" not in threads[T["news"]]


async def test_status_and_session_demo(wb: Wb) -> None:
    status = (await wb.get("/api/status")).json()
    assert status["gmail"] == {"state": "demo"}
    assert status["runner"] == {"state": "demo", "delivery": "callback"}
    assert status["sync"]["complete"] is True


async def test_not_connected_real_mode_is_empty_and_never_fake(make_wb: WbFactory) -> None:
    wb = await make_wb(gmail_mode="real")
    assert (await wb.get("/api/status")).json()["gmail"] == {"state": "not_connected"}
    inbox = await wb.inbox()
    assert inbox == {
        "synced_at": None,
        "complete": False,
        "labels": [],
        "sections": [],
        "threads": {},
        "active_runs": [],
    }
    r = await wb.post("/api/sync")
    assert (r.status_code, r.json()["error"]["code"]) == (502, "gmail_unavailable")
    assert (await wb.get("/api/labels")).status_code == 502
    assert (await wb.get(f"/api/threads/{T['news']}")).status_code == 502
    assert (await wb.post("/api/threads/archive", {"thread_ids": [T["news"]]})).status_code == 502
    assert (await wb.get("/api/session")).json()["mode"] == {"gmail": "real", "runner": "disabled"}


async def test_real_mode_sync_then_inbox_from_the_cache(make_wb: WbFactory) -> None:
    wb = await make_wb(gmail_mode="real", real_fake_gmail=True)
    gmail = wb.app.state.gmail
    before = await wb.inbox()  # never synced: no threads, but connected
    assert before["synced_at"] is None and before["complete"] is False and before["threads"] == {}
    r = await wb.post("/api/sync", {"full": True})
    assert r.status_code == 200, r.text
    synced = r.json()
    assert synced["complete"] and T["news"] in synced["threads"]
    assert (await wb.get("/api/status")).json()["gmail"] == {"state": "connected"}
    gmail.add_message("t_new", from_owner=False, text="hello", subject="Brand new")
    assert "t_new" not in (await wb.inbox())["threads"]  # reads the cache only
    r = await wb.post("/api/sync")
    assert r.status_code == 200 and "t_new" in r.json()["threads"]
    assert "t_new" in (await wb.inbox())["threads"]


async def test_sync_repeat_with_the_same_key_syncs_once(make_wb: WbFactory) -> None:
    wb = await make_wb(gmail_mode="real", real_fake_gmail=True)
    calls: list[str] = []
    original = wb.app.state.gmail.list_inbox_thread_ids

    async def counting(limit: int) -> list[str]:
        calls.append("list")
        result: list[str] = await original(limit)
        return result

    patch(wb.app.state.gmail, "list_inbox_thread_ids", counting)
    first = await wb.post("/api/sync", {"full": True}, key="11111111-1111-4111-8111-111111111111")
    again = await wb.post("/api/sync", {"full": True}, key="11111111-1111-4111-8111-111111111111")
    assert first.status_code == again.status_code == 200
    assert len(calls) == 1
    assert "organize_text" not in again.text  # the stored answer never holds message text
    assert first.json()["threads"][T["organized_copy"]]["organize_text"].startswith("- Budget")


async def test_disconnected_gmail_shows_no_inbox(make_wb: WbFactory) -> None:
    wb = await make_wb(gmail_mode="real", real_fake_gmail=True)
    await wb.post("/api/sync", {"full": True})
    wb.app.state.gmail.fail_next("profile", "auth")
    r = await wb.post("/api/sync", {"full": True})
    assert (r.status_code, r.json()["error"]["code"]) == (502, "gmail_unavailable")
    assert (await wb.get("/api/status")).json()["gmail"] == {"state": "disconnected"}
    assert (await wb.inbox())["sections"] == []
    r = await wb.post("/api/sync")
    assert r.status_code == 502 and "disconnected" in r.json()["error"]["message"]


async def test_copy_stage_reads_are_bounded(make_wb: WbFactory) -> None:
    wb = await make_wb(gmail_mode="real", real_fake_gmail=True)
    gmail = wb.app.state.gmail
    for n in range(MAX_ORGANIZE_READS + 8):
        gmail.add_message(f"org{n}", from_owner=True, text="Organized hierarchy:\n\n- Topic", subject=f"Org {n}")
    assert (await wb.post("/api/sync", {"full": True})).status_code == 200
    full_reads: list[str] = []
    original = gmail.get_thread

    async def counting(thread_id: str, *, full: bool) -> GmailThread:
        if full:
            full_reads.append(thread_id)
        thread: GmailThread = await original(thread_id, full=full)
        return thread

    patch(gmail, "get_thread", counting)
    threads = (await wb.inbox())["threads"]
    copies = [t for t in threads.values() if t["organize_stage"] == "copy"]
    assert len(full_reads) <= MAX_ORGANIZE_READS
    assert len(copies) >= MAX_ORGANIZE_READS + 8  # beyond the bound they are still copy stage...
    assert len([t for t in copies if t.get("organize_text")]) <= MAX_ORGANIZE_READS  # ...without the text


async def test_active_runs_listed_in_the_inbox(wb: Wb) -> None:
    sec = "uncategorized"
    classify = await wb.action_id("classify-emails")
    r = await wb.post(f"/api/actions/{classify}/run", {"thread_ids": [T["uncategorized_plain"]], "section_key": sec})
    assert r.status_code == 202, r.text
    active = (await wb.inbox())["active_runs"]
    assert [a["thread_ids"] for a in active] == [[T["uncategorized_plain"]]]
