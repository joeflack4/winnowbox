"""Reply and forward: threading, duplicate guard, double submit, lost answers, real concurrency."""

from __future__ import annotations

import asyncio
from email import message_from_bytes, policy
from typing import Any

from app.gmail.base import GmailMessage, GmailUnavailable
from app.gmail.errors import SendOutcomeUnknown
from app.gmail.fixtures import OWNER_ADDRESS, THREAD_IDS
from tests.conftest import Wb, patch

T = THREAD_IDS
TID = T["reply_to_and_cc"]


def capture_sends(wb: Wb) -> list[bytes]:
    """Record the raw messages handed to Gmail (the fake keeps only parsed fields)."""
    assert wb.gmail is not None
    raws: list[bytes] = []
    original = wb.gmail.send

    async def spy(raw: bytes, thread_id: str | None) -> GmailMessage:
        raws.append(raw)
        return await original(raw, thread_id)

    patch(wb.gmail, "send", spy)
    return raws


def reply_body(wb: Wb, text: str = "Thanks, sending it to accounts.") -> dict[str, Any]:
    """Always replies to the thread's first (fixture) message, so repeated bodies are identical."""
    assert wb.gmail is not None
    return {
        "to": ["accounts@example.com"],
        "cc": [],
        "text": text,
        "in_reply_to_message_id": wb.gmail._threads[TID][0].id,
    }


def sent_in(wb: Wb, thread_id: str) -> list[GmailMessage]:
    assert wb.gmail is not None
    return [m for m in wb.gmail._threads[thread_id] if m.sent_by_owner]


async def test_reply_threads_correctly_and_is_stored_in_the_thread(wb: Wb) -> None:
    raws = capture_sends(wb)
    assert wb.gmail is not None
    original = wb.gmail._threads[TID][0]
    r = await wb.post(f"/api/threads/{TID}/reply", reply_body(wb))
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["status"] == "sent" and body["message_id"] and body["thread"]["id"] == TID
    assert "Thanks" not in r.text  # no message text in the answer
    parsed = message_from_bytes(raws[0], policy=policy.default)
    assert parsed["In-Reply-To"] == original.rfc_message_id
    assert original.rfc_message_id in parsed["References"]
    assert parsed["Subject"] == "Re: " + original.subject.removeprefix("Re: ")
    assert parsed["To"] == "accounts@example.com" and parsed.get_content_type() == "text/plain"
    stored = wb.gmail._threads[TID][-1]
    assert stored.thread_id == TID and stored.sent_by_owner and stored.id == body["message_id"]
    assert original.rfc_message_id in stored.references and stored.plain and "Thanks" in stored.plain


async def test_reply_validation(wb: Wb) -> None:
    for change, code in (
        ({"to": ["not an address"]}, "validation_error"),
        ({"to": ["a@example.com\nBcc: x@example.com"]}, "validation_error"),
        ({"to": ["a@example.com"] * 25}, "validation_error"),
        ({"in_reply_to_message_id": "not-in-thread"}, "validation_error"),
        ({"text": ""}, "validation_error"),
    ):
        r = await wb.post(f"/api/threads/{TID}/reply", {**reply_body(wb), **change})
        assert (r.status_code, r.json()["error"]["code"]) == (422, code), change
    assert sent_in(wb, TID) == []


async def test_reply_to_unknown_thread_is_404(wb: Wb) -> None:
    r = await wb.post("/api/threads/nope/reply", reply_body(wb))
    assert r.status_code == 404


async def test_double_submit_with_one_key_sends_once(wb: Wb) -> None:
    key = "33333333-3333-4333-8333-333333333333"
    first = await wb.post(f"/api/threads/{TID}/reply", reply_body(wb), key=key)
    again = await wb.post(f"/api/threads/{TID}/reply", reply_body(wb), key=key)
    assert first.status_code == again.status_code == 200 and again.json() == first.json()
    assert len(sent_in(wb, TID)) == 1
    other = await wb.post(f"/api/threads/{TID}/reply", reply_body(wb, "different text"), key=key)
    assert (other.status_code, other.json()["error"]["code"]) == (422, "idempotency_key_reused")


async def test_same_message_with_a_new_key_within_a_minute_is_refused(wb: Wb) -> None:
    assert (await wb.post(f"/api/threads/{TID}/reply", reply_body(wb))).status_code == 200
    r = await wb.post(f"/api/threads/{TID}/reply", reply_body(wb))
    assert (r.status_code, r.json()["error"]["code"]) == (409, "duplicate_send")
    assert len(sent_in(wb, TID)) == 1
    # a different text, or after 60 seconds, goes through
    assert (await wb.post(f"/api/threads/{TID}/reply", reply_body(wb, "another"))).status_code == 200
    from datetime import timedelta

    from app.core import clock

    clock.set_now(clock.now() + timedelta(seconds=61))
    assert (await wb.post(f"/api/threads/{TID}/reply", reply_body(wb))).status_code == 200


async def test_failed_send_can_be_retried_at_once(wb: Wb) -> None:
    assert wb.gmail is not None
    wb.gmail.fail_next("send", "unavailable")
    r = await wb.post(f"/api/threads/{TID}/reply", reply_body(wb))
    assert (r.status_code, r.json()["error"]["code"]) == (502, "gmail_unavailable")
    assert sent_in(wb, TID) == []
    assert (await wb.post(f"/api/threads/{TID}/reply", reply_body(wb))).status_code == 200  # not a duplicate
    assert len(sent_in(wb, TID)) == 1


async def test_lost_answer_finds_the_sent_message(wb: Wb) -> None:
    assert wb.gmail is not None
    original = wb.gmail.send

    async def sent_but_lost(raw: bytes, thread_id: str | None) -> GmailMessage:
        await original(raw, thread_id)
        raise SendOutcomeUnknown("timed out")

    patch(wb.gmail, "send", sent_but_lost)
    r = await wb.post(f"/api/threads/{TID}/reply", reply_body(wb))
    assert r.status_code == 200 and r.json()["status"] == "sent" and r.json()["message_id"]
    assert len(sent_in(wb, TID)) == 1


async def test_lost_answer_not_found_says_unknown_and_never_resends(wb: Wb) -> None:
    assert wb.gmail is not None
    calls: list[int] = []

    async def lost(raw: bytes, thread_id: str | None) -> GmailMessage:
        calls.append(1)
        raise SendOutcomeUnknown("timed out")

    patch(wb.gmail, "send", lost)
    key = "44444444-4444-4444-8444-444444444444"
    r = await wb.post(f"/api/threads/{TID}/reply", reply_body(wb), key=key)
    assert r.status_code == 200 and r.json() == {"status": "unknown", "message_id": None, "thread": None}
    again = await wb.post(f"/api/threads/{TID}/reply", reply_body(wb), key=key)
    assert again.json()["status"] == "unknown"
    twin = await wb.post(f"/api/threads/{TID}/reply", reply_body(wb))  # a new click: still guarded, not resent
    assert (twin.status_code, twin.json()["error"]["code"]) == (409, "duplicate_send")
    assert calls == [1]


async def test_unexpected_gmail_error_while_sending_is_502_and_nothing_is_sent(wb: Wb) -> None:
    assert wb.gmail is not None

    async def boom(raw: bytes, thread_id: str | None) -> GmailMessage:
        raise GmailUnavailable("down")

    patch(wb.gmail, "send", boom)
    r = await wb.post(f"/api/threads/{TID}/reply", reply_body(wb))
    assert (r.status_code, r.json()["error"]["code"]) == (502, "gmail_unavailable")


async def test_two_identical_requests_at_once_send_one_message(wb: Wb) -> None:
    """Real database connections, one per request: the claim in the database decides."""
    raws = capture_sends(wb)
    key = "55555555-5555-4555-8555-555555555555"
    same_key = await asyncio.gather(*(wb.post(f"/api/threads/{TID}/reply", reply_body(wb), key=key) for _ in range(2)))
    assert sorted(r.status_code for r in same_key) in ([200, 200], [200, 409])
    assert len(raws) == 1
    # two clicks that carry different keys: the 60-second guard
    body = reply_body(wb, "second message")
    twins = await asyncio.gather(*(wb.post(f"/api/threads/{TID}/reply", body) for _ in range(4)))
    assert sorted(r.status_code for r in twins) == [200, 409, 409, 409]
    assert {r.json()["error"]["code"] for r in twins if r.status_code == 409} == {"duplicate_send"}
    assert len(raws) == 2 and len(sent_in(wb, TID)) == 2


async def test_forward_sends_a_new_message_with_the_original_text(wb: Wb) -> None:
    raws = capture_sends(wb)
    assert wb.gmail is not None
    msg = wb.gmail._threads[T["quoted_history"]][0]
    r = await wb.post(
        f"/api/threads/{T['quoted_history']}/forward",
        {"to": ["friend@example.com"], "cc": ["boss@example.com"], "text": "FYI", "message_id": msg.id},
    )
    assert r.status_code == 200 and r.json()["status"] == "sent"
    parsed = message_from_bytes(raws[0], policy=policy.default)
    assert parsed["Subject"].startswith("Fwd: ") and "Forwarded message" in parsed.get_content()
    assert parsed["Cc"] == "boss@example.com"
    assert "In-Reply-To" not in parsed
    r = await wb.post(
        f"/api/threads/{T['quoted_history']}/forward",
        {"to": ["friend@example.com"], "cc": [], "text": "FYI", "message_id": "nope"},
    )
    assert r.status_code == 422


async def test_reply_to_the_owner_lands_in_the_inbox_thread(wb: Wb) -> None:
    r = await wb.post(f"/api/threads/{TID}/reply", {**reply_body(wb), "to": [OWNER_ADDRESS]})
    assert r.status_code == 200
