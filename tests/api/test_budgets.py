"""Every route that loops over threads fits Cloud Run's 60-second limit: caps, time budgets, ``remaining``."""

from __future__ import annotations

from typing import Any

from app.api import gmailops, runflow
from app.gmail.base import INBOX, GmailMessage, GmailThread
from app.gmail.fixtures import THREAD_IDS
from tests.api.runhelpers import install_recorder, run_action
from tests.conftest import Wb, WbFactory, patch

T = THREAD_IDS


def add_many(wb: Wb, n: int, prefix: str = "bulk") -> list[str]:
    assert wb.gmail is not None
    for i in range(n):
        wb.gmail.add_message(f"{prefix}{i}", from_owner=False, text=f"message {i}", subject=f"Subject {i}")
    return [f"{prefix}{i}" for i in range(n)]


def spy_reads(wb: Wb) -> dict[str, list[str]]:
    """Record which Gmail reads happen: ``messages`` (by ID) and ``full`` (whole threads)."""
    assert wb.gmail is not None
    seen: dict[str, list[str]] = {"messages": [], "full": []}
    get_message, get_thread = wb.gmail.get_message, wb.gmail.get_thread

    async def message(message_id: str) -> GmailMessage:
        seen["messages"].append(message_id)
        return await get_message(message_id)

    async def thread(thread_id: str, *, full: bool) -> GmailThread:
        if full:
            seen["full"].append(thread_id)
        return await get_thread(thread_id, full=full)

    patch(wb.gmail, "get_message", message)
    patch(wb.gmail, "get_thread", thread)
    return seen


async def test_classify_all_reads_only_last_messages_and_repeats_until_done(wb: Wb) -> None:
    add_many(wb, 270)  # the inbox holds at most 300 threads
    rec = install_recorder(wb)
    reads = spy_reads(wb)
    sent: list[str] = []
    archived: set[str] = set()
    remaining_seen: list[int] = []
    for _ in range(10):
        r = await wb.post("/api/classify-all")
        assert r.status_code == 202, r.text
        body = r.json()
        remaining_seen.append(body["remaining"])
        archived |= {a["thread_id"] for a in body["archived"] if a["status"] == "ok"}
        if body["remaining"] == 0:
            break
    assert remaining_seen[0] > 0 and remaining_seen[-1] == 0 and remaining_seen == sorted(remaining_seen, reverse=True)
    sent = [t.id for job in rec.jobs for t in job.threads]
    assert len(sent) == len(set(sent)), "a thread was classified twice"
    assert {f"bulk{i}" for i in range(270)} <= set(sent)
    assert archived == {T["done"], T["done_uppercase_quoted"]}
    assert all(len(job.threads) <= 50 for job in rec.jobs)
    assert max(len(set(reads["messages"])), 1) <= len(sent) + len(archived) + 5
    assert not [t for t in reads["full"] if t.startswith("bulk")]  # never a whole-thread read for classify
    assert len(reads["messages"]) > 270  # one 20-unit read per thread


async def test_one_request_reads_at_most_the_thread_cap(wb: Wb) -> None:
    add_many(wb, runflow.CLASSIFY_THREAD_CAP + 40)
    install_recorder(wb)
    reads = spy_reads(wb)
    r = await wb.post("/api/classify-all")
    body = r.json()
    assert len(reads["messages"]) == runflow.CLASSIFY_THREAD_CAP
    assert body["remaining"] > 0 and sum(len(run["thread_ids"]) for run in body["runs"]) <= runflow.CLASSIFY_THREAD_CAP


async def test_time_budget_stops_reading_and_reports_the_rest(wb: Wb) -> None:
    add_many(wb, 60)
    install_recorder(wb)
    ticks = iter(range(0, 1000, 10))  # every clock read is 10 seconds later: the 25 second budget ends fast
    patch(runflow, "monotonic", lambda: float(next(ticks)))
    r = await wb.post("/api/classify-all")
    body = r.json()
    assert r.status_code == 202 and 0 < body["remaining"] < 70
    assert sum(len(run["thread_ids"]) for run in body["runs"]) > 0  # progress: a batch is always read


async def test_repeat_skips_threads_in_an_active_run_and_row_classify_returns_the_run(wb: Wb) -> None:
    ids = add_many(wb, 6)
    install_recorder(wb)
    first = (await run_action(wb, "classify-emails", ids, "uncategorized")).json()
    again = (await run_action(wb, "classify-emails", ids, "uncategorized")).json()
    assert again["remaining"] == 0
    assert [r["id"] for r in again["runs"]] == [r["id"] for r in first["runs"]]  # the existing run, not a new one
    assert len(wb.app.state.runner.jobs) == 1


async def test_a_done_thread_with_a_newer_reply_is_not_archived(wb: Wb) -> None:
    assert wb.gmail is not None
    gmail = wb.gmail
    original = gmail.get_message

    async def then_a_reply_arrives(message_id: str) -> GmailMessage:
        message = await original(message_id)
        if message.thread_id == T["done"] and not any(
            m.id != message_id and m.thread_id == T["done"] and m.date > message.date for m in gmail._threads[T["done"]]
        ):
            gmail.add_message(T["done"], from_owner=False, text="Actually, one more thing.")
        return message

    patch(gmail, "get_message", then_a_reply_arrives)
    rec = install_recorder(wb)
    r = await run_action(wb, "classify-emails", [T["done"], T["uncategorized_plain"]], "uncategorized")
    body = r.json()
    assert INBOX in {x for m in gmail._threads[T["done"]] for x in m.label_ids}
    assert {"thread_id": T["done"], "status": "not_applicable"} == {
        k: v
        for a in body["archived"]
        for k, v in a.items()
        if a["thread_id"] == T["done"] and k in ("thread_id", "status")
    }
    assert T["done"] not in [t.id for job in rec.jobs for t in job.threads]


async def test_fire_cap_is_checked_before_any_mail_is_read(make_wb: WbFactory) -> None:
    wb = await make_wb(
        runner_mode="routine",
        env={
            "WINNOWBOX_CLAUDE": '{"fire_url": "https://routine.example.com/fire", "fire_token": "t"}',
            "RUNNER_MAX_FIRES_PER_HOUR": "1",
        },
    )
    install_recorder(wb, name="routine", state="connected")
    assert (await wb.post("/api/classify-all")).status_code == 202
    reads = spy_reads(wb)
    add_many(wb, 3, "late")
    r = await wb.post("/api/classify-all")
    assert (r.status_code, r.json()["error"]["code"]) == (429, "fire_limit") and int(r.headers["retry-after"]) > 0
    assert "hourly" in r.json()["error"]["message"] and reads["messages"] == []


async def test_bulk_writes_stop_at_the_time_budget_and_say_what_was_not_done(wb: Wb) -> None:
    ids = add_many(wb, 12)
    calls = {"n": 0}

    def clock() -> float:
        calls["n"] += 1
        return 0.0 if calls["n"] <= 4 else 1000.0

    patch(gmailops, "monotonic", clock)
    r = await wb.post("/api/threads/archive", {"thread_ids": ids})
    results = r.json()["results"]
    assert [x["status"] for x in results].count("ok") == 3  # calls 2 to 4 were inside the budget
    late = [x for x in results if x["status"] == "failed"]
    assert len(late) == 9 and all("Not done" in x["error"] for x in late)
    assert wb.gmail is not None
    for x in results:  # truthful: only the ok ones left the inbox
        in_inbox = INBOX in {lb for m in wb.gmail._threads[x["thread_id"]] for lb in m.label_ids}
        assert in_inbox == (x["status"] == "failed")


async def test_every_bulk_route_reports_unreached_threads_as_failed(wb: Wb) -> None:
    ids = add_many(wb, 8)
    patch(gmailops, "monotonic", iter_clock())
    bodies = {
        "/api/threads/labels": {"thread_ids": ids, "add": [wb.lid("news")], "remove": []},
        "/api/threads/move": {"thread_ids": ids, "label_id": wb.lid("news")},
        "/api/threads/trash": {"thread_ids": ids},
    }
    for path, body in bodies.items():
        patch(gmailops, "monotonic", iter_clock())
        r = await wb.post(path, body)
        statuses = [x["status"] for x in r.json()["results"]]
        assert len(statuses) == len(ids) and "failed" in statuses and "ok" in statuses, path
    patch(gmailops, "monotonic", iter_clock())
    pairs = [{"thread_id": t, "ai_label_id": wb.lid("?news")} for t in ids]
    wb.gmail.add_message("x", from_owner=False, text="x", label_names=["?news"]) if wb.gmail else None
    r = await wb.post("/api/threads/confirm", {"items": pairs})
    assert len(r.json()["results"]) == len(ids)


def iter_clock() -> Any:
    calls = {"n": 0}

    def clock() -> float:
        calls["n"] += 1
        return 0.0 if calls["n"] <= 4 else 1000.0

    return clock


async def test_skill_text_reads_are_capped_and_the_rest_get_no_text(wb: Wb) -> None:
    ids = add_many(wb, 30)
    rec = install_recorder(wb)
    reads = spy_reads(wb)
    r = await run_action(wb, "list-job-postings", ids[:1], "uncategorized")  # not allowed outside job sections
    assert r.status_code == 422
    action = await wb.post(
        "/api/actions",
        {
            "label": "Full",
            "icon": "star",
            "skill": "full-skill",
            "extra_prompt": "",
            "input_mode": "full_thread",
            "visibility": {"type": "all"},
            "draft": False,
        },
    )
    r = await wb.post(f"/api/actions/{action.json()['id']}/run", {"thread_ids": ids, "section_key": "uncategorized"})
    assert r.status_code == 202, r.text
    with_text = [t for t in rec.jobs[-1].threads if t.text]
    assert len(with_text) == runflow.FULL_THREAD_TEXT_CAP and len(reads["full"]) == runflow.FULL_THREAD_TEXT_CAP
    assert len(rec.jobs[-1].threads) == 30


async def test_bulk_organize_is_capped_at_the_hourly_fire_limit(wb: Wb) -> None:
    ids = add_many(wb, runflow.MAX_ORGANIZE_THREADS + 1)
    r = await run_action(wb, "organize-hierarchy", ids, "uncategorized")
    assert (r.status_code, r.json()["error"]["code"]) == (422, "action_not_allowed_here")
