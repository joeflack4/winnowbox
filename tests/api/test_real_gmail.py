"""The API against ``RealGmail`` itself: HTTP to a respx-served Gmail built on the fake mailbox."""

from __future__ import annotations

from collections.abc import AsyncIterator
from dataclasses import replace
from typing import Any

import pytest

from app.gmail.fake import FakeGmail
from app.gmail.fixtures import THREAD_IDS
from app.gmail.real import RealGmail
from tests.api.runhelpers import run_action
from tests.conftest import Wb, WbFactory
from tests.gmail.conftest import fixed_clock, make_real
from tests.gmail.gmail_server import GmailServer, install

T = THREAD_IDS


@pytest.fixture
async def real(make_wb: WbFactory) -> AsyncIterator[tuple[Wb, FakeGmail, GmailServer]]:
    """Real mode with a local runner (jobs are fetched by the test), Gmail spoken to over HTTP."""
    backend = FakeGmail(clock=fixed_clock)
    server = GmailServer(backend)
    router = install(server)
    wb = await make_wb(gmail_mode="real", runner_mode="local")
    client: RealGmail = make_real(server)
    wb.app.state.gmail = client
    try:
        assert (await wb.post("/api/sync", {"full": True})).status_code == 200
        yield wb, backend, server
    finally:
        await client.aclose()
        router.stop()


def labels_in_gmail(backend: FakeGmail, thread_id: str) -> set[str]:
    names = {lb.id: lb.name for lb in backend._labels}
    return {names.get(i, i) for m in backend._threads[thread_id] for i in m.label_ids}


async def job_for(wb: Wb, run_id: str) -> dict[str, Any]:
    job = await wb.agent("GET", "/api/agent/jobs/next")
    assert job.status_code == 200 and job.json()["run_id"] == run_id
    body: dict[str, Any] = job.json()
    return body


async def test_classify_reads_only_the_last_message_and_the_callback_refreshes_the_cache(
    real: tuple[Wb, FakeGmail, GmailServer],
) -> None:
    wb, backend, server = real
    seen_before = len(server.seen)
    r = await run_action(wb, "classify-emails", [T["uncategorized_plain"], T["done"]], "uncategorized")
    assert r.status_code == 202, r.text
    new_requests = [(s.method, s.path) for s in server.seen[seen_before:]]
    assert ("GET", "threads/" + T["uncategorized_plain"]) not in new_requests  # no whole-thread reads
    assert any(path.startswith("messages/") for _, path in new_requests)
    assert T["done"] not in [t for run in r.json()["runs"] for t in run["thread_ids"]]  # archived, not classified
    assert "INBOX" not in labels_in_gmail(backend, T["done"])
    (run,) = r.json()["runs"]
    job = await job_for(wb, run["id"])
    assert [t["id"] for t in job["threads"]] == [T["uncategorized_plain"]]  # the local queue never holds text
    rules_text = job["rules"]["text"]  # the real client's labels come from the cache: every one is offered
    assert "- finance\n" in rules_text and "(none defined)" not in rules_text and "?news" not in rules_text
    assert "priority:" not in rules_text
    assert rules_text == (await wb.get("/api/classification")).json()["preview"]
    posted = await wb.agent(
        "POST",
        f"/api/agent/runs/{run['id']}/result",
        {
            "nonce": job["nonce"],
            "status": "completed",
            "result": {"items": [{"thread_id": T["uncategorized_plain"], "label": "news", "reason": "r"}]},
        },
    )
    assert posted.status_code == 204
    assert "?news" in labels_in_gmail(backend, T["uncategorized_plain"])
    # the cache already shows it: no sync was made after the callback
    inbox = await wb.inbox()
    ai = next(s for s in inbox["sections"] if s["title"] == "?news")
    assert T["uncategorized_plain"] in ai["thread_ids"]
    assert (
        T["uncategorized_plain"] not in next(s for s in inbox["sections"] if s["key"] == "uncategorized")["thread_ids"]
    )
    assert T["done"] not in inbox["threads"]


async def test_organize_callback_refreshes_the_marker_so_the_stage_becomes_copy(
    real: tuple[Wb, FakeGmail, GmailServer],
) -> None:
    wb, backend, _ = real
    before = (await wb.inbox())["threads"][T["uncategorized_plain"]]
    assert before["organize_stage"] == "run"
    r = await run_action(wb, "organize-hierarchy", [T["uncategorized_plain"]], "uncategorized")
    assert r.status_code == 202, r.text
    (run,) = r.json()["runs"]
    job = await job_for(wb, run["id"])
    posted = await wb.agent(
        "POST",
        f"/api/agent/runs/{run['id']}/result",
        {"nonce": job["nonce"], "status": "completed", "result": {"output_text": "- Lunch\n  - Thursday"}},
    )
    assert posted.status_code == 204
    last = backend._threads[T["uncategorized_plain"]][-1]
    assert last.sent_by_owner and (last.plain or "").startswith("Organized hierarchy:")
    after = (await wb.inbox())["threads"][T["uncategorized_plain"]]  # cache only, then a full read for the text
    assert after["organize_stage"] == "copy" and after["organize_text"] == "- Lunch\n  - Thursday"


async def test_newer_reply_after_the_message_was_read_is_not_archived_over_http(
    real: tuple[Wb, FakeGmail, GmailServer],
) -> None:
    wb, backend, _ = real
    backend.add_message(T["done"], from_owner=False, text="One more thing.")
    r = await run_action(wb, "classify-emails", [T["done"]], "uncategorized")
    # the cache still said "done" was last; the header re-read shows the newer reply, so nothing is archived
    assert r.status_code in (202, 422)
    assert "INBOX" in labels_in_gmail(backend, T["done"])


async def test_inbox_rows_show_the_other_person_with_no_extra_gmail_calls(
    real: tuple[Wb, FakeGmail, GmailServer],
) -> None:
    wb, backend, server = real
    seen = len(server.seen)
    threads = (await wb.inbox())["threads"]
    # the inbox reads the cache; the only Gmail read is the organize text of the one copy-stage thread
    assert [(s.method, s.path) for s in server.seen[seen:]] == [("GET", "threads/" + T["organized_copy"])]
    assert threads[T["done"]]["sender_kind"] == "you_and" and "ben@example.com" in threads[T["done"]]["counterpart"]
    assert threads[T["news"]]["sender_kind"] == "other"
    # a note the owner sent only to their own address, found by the mailbox address with a +tag, in any case
    backend.add_message("note1", from_owner=True, text="remember", subject="Note")
    own = backend._threads["note1"][0]
    backend._threads["note1"][0] = replace(own, to=("Me <Demo.Owner+notes@Example.com>",))
    assert (await wb.post("/api/sync", {})).status_code == 200
    assert (await wb.inbox())["threads"]["note1"]["sender_kind"] == "you"
