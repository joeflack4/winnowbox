"""Newsletters by their unsubscribe header, one label per sender, archiving, undoing an approval, and learning
from what the person turns down."""

from __future__ import annotations

import asyncio
import json
from typing import Any
from uuid import UUID, uuid4

import psycopg
import pytest

from app.fresh_start import review, store
from app.fresh_start.learn import Decided, Lesson, lessons
from app.fresh_start.llm import FakeProvider, LlmReply
from app.gmail.base import GmailRateLimited
from app.gmail.sample import SampleGmail
from app.gmail.sample_mail import MAILING_LISTS
from tests.conftest import Wb
from tests.fresh_start.test_flow import Join, finish, join, mailbox, page, start, use_model, user_id, value

__all__ = ["join"]  # the fixture


async def labels_of(wb: Wb, email: str = "a@example.com") -> dict[str, frozenset[str]]:
    """Every thread of the sample mailbox and its labels."""
    gmail = mailbox(wb, email)
    ids = [f"s{n:03d}" for n in range(1, 401)]
    out = {}
    for tid in ids:
        if tid in gmail._threads:
            out[tid] = (await gmail.get_thread(tid, full=False)).label_ids
    return out


async def decide(wb: Wb, run_id: str, items: list[dict[str, Any]], **more: Any) -> dict[str, Any]:
    body = {"decision": "approve", "items": [{"proposal_id": p["id"]} for p in items]} | more
    r = await wb.post(f"/api/fresh-start/runs/{run_id}/decide", body)
    assert r.status_code == 200, r.text
    result: dict[str, Any] = r.json()
    return result


async def test_mailing_lists_are_suggested_without_the_model_and_cost_nothing(join: Join) -> None:
    wb = await join("a@example.com")
    model = use_model(wb, Recorder())
    assert isinstance(model, Recorder)
    run = await finish(wb, (await start(wb, limit=60, newsletters_by_header=True))["id"])
    assert run["status"] == "ready" and run["processed"] == run["pass1_done"] == 60
    items = (await page(wb, run["id"]))["items"]
    listed = [p for p in items if p["by_header"]]
    assert listed and {p["sender_key"] for p in items if p["sender_key"] in MAILING_LISTS} == {
        p["sender_key"] for p in listed
    }
    assert {(p["label"], p["confidence"], p["status"]) for p in listed} == {("Newsletters", "medium", "proposed")}
    asked = [e["subject"] for r in model.requests for e in r]
    assert len(asked) == 60 - len(listed) and not {p["subject"] for p in listed} & set(asked)
    assert value(wb, "select emails from fresh_start_usage") == 60 - len(listed)
    assert value(wb, "select units from fresh_start_daily") == 60 - len(listed)
    assert "modify_thread" not in mailbox(wb, "a@example.com").calls()  # still only a suggestion


class Recorder(FakeProvider):
    def __init__(self) -> None:
        super().__init__()
        self.requests: list[list[dict[str, Any]]] = []
        self.systems: list[str] = []

    async def complete(self, *, system: str, user: str, **kw: Any) -> LlmReply:
        self.requests.append(json.loads(user)["emails"])
        self.systems.append(system)
        return await super().complete(system=system, user=user, **kw)


async def test_archive_is_only_on_request_and_undo_puts_back_exactly_what_was_there(join: Join) -> None:
    wb = await join("a@example.com")
    run = await finish(wb, (await start(wb, limit=40))["id"])
    path = f"/api/fresh-start/runs/{run['id']}"
    items = [p for p in (await page(wb, run["id"]))["items"] if p["label"] and not p["suspicious"]]
    gmail = mailbox(wb, "a@example.com")

    kept = items[0]  # approved without archiving, in an approval of its own
    await decide(wb, run["id"], [kept])
    assert "INBOX" in (await gmail.get_thread(kept["thread_id"], full=False)).label_ids
    before = await labels_of(wb)

    approval = str(uuid4())
    await decide(wb, run["id"], items[1:4], archive=True, approval_id=approval)
    await decide(wb, run["id"], items[4:6], archive=True, approval_id=approval)  # the same click, in two requests
    for p in items[1:6]:
        ids = (await gmail.get_thread(p["thread_id"], full=False)).label_ids
        assert "INBOX" not in ids and "TRASH" not in ids and len(ids) == 1
    assert "trash_thread" not in gmail.calls()
    listed = (await wb.get(f"{path}/approvals")).json()["items"]
    assert [(a["emails"], a["archived"]) for a in listed] == [(5, 5), (1, 0)] and listed[0]["id"] == approval

    # What the person did since stays: a label of theirs on one of the approved emails.
    await gmail.modify_thread(items[1]["thread_id"], ["Label_3"], [])
    r = await wb.post(f"{path}/approvals/{approval}/undo")
    assert r.status_code == 200 and r.json()["remaining"] == 0, r.text
    assert [x["status"] for x in r.json()["results"]] == ["proposed"] * 5
    expected = dict(before)
    expected[items[1]["thread_id"]] = before[items[1]["thread_id"]] | {"Label_3"}
    assert await labels_of(wb) == expected
    now = {p["id"]: p["status"] for p in (await page(wb, run["id"]))["items"]}
    assert now[kept["id"]] == "applied" and {now[p["id"]] for p in items[1:6]} == {"proposed"}
    assert [a["emails"] for a in (await wb.get(f"{path}/approvals")).json()["items"]] == [1]
    # Twice changes nothing.
    writes = gmail.calls().count("modify_thread")
    assert (await wb.post(f"{path}/approvals/{approval}/undo")).json() == {"results": [], "remaining": 0}
    assert gmail.calls().count("modify_thread") == writes


async def test_a_failed_undo_stays_approved_and_can_be_tried_again(join: Join) -> None:
    wb = await join("a@example.com")
    run = await finish(wb, (await start(wb, limit=10))["id"])
    item = next(p for p in (await page(wb, run["id"]))["items"] if p["label"] and not p["suspicious"])
    before = await labels_of(wb)
    approval = str(uuid4())
    gmail = mailbox(wb, "a@example.com")
    gmail.fail_next("modify_thread", "unavailable")  # nobody knows whether it was done: what to undo is kept
    assert (await decide(wb, run["id"], [item], archive=True, approval_id=approval))["results"][0]["status"] == "failed"
    await decide(wb, run["id"], [item], archive=True, approval_id=approval)
    url = f"/api/fresh-start/runs/{run['id']}/approvals/{approval}/undo"
    gmail.fail_next("modify_thread", "unavailable")
    assert (await wb.post(url)).json()["results"][0]["status"] == "applied"
    assert (await wb.post(url)).json()["results"][0]["status"] == "proposed"
    assert await labels_of(wb) == before


async def test_one_label_for_a_sender_leaves_flagged_emails_out(join: Join) -> None:
    wb = await join("a@example.com")
    run = await finish(wb, (await start(wb, limit=100))["id"])
    items = (await page(wb, run["id"]))["items"]
    by_sender: dict[str, list[dict[str, Any]]] = {}
    for p in items:
        by_sender.setdefault(p["sender_key"], []).append(p)
    mine = max(by_sender.values(), key=len)
    assert len(mine) > 1
    flagged = mine[0]["id"]
    with psycopg.connect(wb.dsn) as conn:  # as if the word check had caught it
        conn.execute("update fresh_start_emails set suspicious = true where id = %s", (flagged,))
    url = f"/api/fresh-start/runs/{run['id']}/sender"
    body = {"proposal_id": mine[1]["id"], "label": "Trips", "archive": False}
    assert (await wb.post(url, body | {"checked": True})).status_code == 422  # no way to vouch for them here
    before = await labels_of(wb)
    result = (await wb.post(url, body)).json()
    assert result["left_out"] == 1 and result["remaining"] == 0
    assert [r["status"] for r in result["results"]] == ["applied"] * (len(mine) - 1)
    changed = {tid for tid, ids in (await labels_of(wb)).items() if ids != before[tid]}
    assert changed == {p["thread_id"] for p in mine[1:]}


async def test_nobody_reaches_another_persons_approvals_or_senders(join: Join) -> None:
    a, b = await join("a@example.com"), await join("b@example.com")
    run = await finish(a, (await start(a, limit=10))["id"])
    item = next(p for p in (await page(a, run["id"]))["items"] if p["label"] and not p["suspicious"])
    approval = str(uuid4())
    await decide(a, run["id"], [item], approval_id=approval)
    before = await labels_of(a)
    own = await finish(b, (await start(b, limit=10))["id"])
    theirs, mine = f"/api/fresh-start/runs/{run['id']}", f"/api/fresh-start/runs/{own['id']}"
    sender = {"proposal_id": item["id"], "label": "Mine"}
    answers = [
        await b.get(f"{theirs}/approvals"),
        await b.post(f"{theirs}/approvals/{approval}/undo"),
        await b.post(f"{theirs}/sender", sender),
        await b.post(f"{mine}/approvals/{approval}/undo"),
        await b.post(f"{mine}/sender", sender),
    ]
    assert [r.status_code for r in answers] == [404] * 5
    # The same approval id in B's own run is B's, and says nothing about A's.
    await decide(b, own["id"], (await page(b, own["id"]))["items"][:1], approval_id=approval)
    assert (await b.post(f"{mine}/approvals/{approval}/undo")).status_code == 200
    assert await labels_of(a) == before
    assert [x["emails"] for x in (await a.get(f"{theirs}/approvals")).json()["items"]] == [1]
    # Nor can one of a person's approvals take in another run of theirs.
    await a.post(f"{theirs}/cancel")
    second = await finish(a, (await start(a, limit=5))["id"])
    other = (await page(a, second["id"]))["items"][0]["id"]
    body = {"decision": "approve", "approval_id": approval, "items": [{"proposal_id": other, "label": "Trips"}]}
    assert (await a.post(f"/api/fresh-start/runs/{second['id']}/decide", body)).status_code == 422
    assert await labels_of(a) == before


async def test_a_turned_down_label_is_not_suggested_again_for_that_sender(join: Join) -> None:
    wb = await join("a@example.com")
    run = await finish(wb, (await start(wb, limit=100))["id"])
    items = (await page(wb, run["id"]))["items"]
    senders: dict[str, list[dict[str, Any]]] = {}
    for p in items:
        if p["label"] and not p["suspicious"]:
            senders.setdefault(f"{p['sender_key']} {p['label']}", []).append(p)
    group = max(senders.values(), key=len)
    assert len(group) >= 3 and len({p["label"] for p in group}) == 1
    label = group[0]["label"]
    later = group[-1]
    with psycopg.connect(wb.dsn) as conn:  # one of them as if it had not been judged yet
        conn.execute(
            "update fresh_start_emails set status = 'read', label = null, pass1_done = false where id = %s",
            (later["id"],),
        )
        conn.execute("update fresh_start_runs set phase = 'pass1', finished_at = null")
        conn.execute("update fresh_start_usage set emails = 0")
    reject = {"decision": "reject", "items": [{"proposal_id": group[0]["id"]}]}
    result = (await wb.post(f"/api/fresh-start/runs/{run['id']}/decide", reject)).json()
    assert result["reproposed"] == len(group) - 2
    now = {p["id"]: p for p in (await page(wb, run["id"]))["items"]}
    assert {(now[p["id"]]["label"], now[p["id"]]["status"]) for p in group[1:-1]} == {(None, "unclear")}

    class Stubborn(Recorder):
        """Answers the turned-down label whatever it is told."""

        async def complete(self, *, system: str, user: str, **kw: Any) -> LlmReply:
            self.requests.append(json.loads(user)["emails"])
            self.systems.append(system)
            names = [x["name"] for x in json.loads(user)["labels"]]
            answer = {"email": 1, "label": names.index(label) + 1, "sure": "high"}
            return LlmReply(json.dumps({"answers": [answer]}))

    model = use_model(wb, Stubborn())
    assert isinstance(model, Stubborn)
    await finish(wb, run["id"])
    (told,) = model.requests[0]
    assert set(told) == {"n", "from", "subject", "no"} and all(isinstance(n, int) for n in told["no"])
    assert '"no"' in model.systems[0] and label not in model.systems[0]
    after = next(p for p in (await page(wb, run["id"]))["items"] if p["id"] == later["id"])
    assert (after["label"], after["status"]) == (None, "unclear")

    # Picking a label for one of them suggests it for the others that still carry a turned-down one.
    with psycopg.connect(wb.dsn) as conn:
        conn.execute(
            "update fresh_start_emails set status = 'proposed', label = %s where id = any(%s)",
            (label, [p["id"] for p in group[2:]]),
        )
    body = {"decision": "approve", "items": [{"proposal_id": group[1]["id"], "label": "Trips"}]}
    assert (await wb.post(f"/api/fresh-start/runs/{run['id']}/decide", body)).json()["reproposed"] == len(group) - 2
    now = {p["id"]: p for p in (await page(wb, run["id"]))["items"]}
    assert {(now[p["id"]]["label"], now[p["id"]]["confidence"], now[p["id"]]["learned"]) for p in group[2:]} == {
        ("Trips", "medium", True)
    }


def test_later_decisions_win() -> None:
    said = [
        Decided("a", True, "News"),
        Decided("a", False, "Work", picked=True, turned_down="News"),
        Decided("a", False, "News"),  # approved after all
        Decided("", True, "News"),
    ]
    assert lessons(said) == {"a": Lesson(frozenset(), "Work")}


# ---------------------------------------------------------------- when things go wrong half way


async def records(wb: Wb) -> dict[str, tuple[str, str | None, bool]]:
    """``{thread id: (status, label added, archived)}``."""
    with psycopg.connect(wb.dsn) as conn:
        found = conn.execute("select thread_id, status, added_label_id, archived from fresh_start_emails").fetchall()
    return {t: (s, a, b) for t, s, a, b in found}


async def ready(join: Join, many: int = 6) -> tuple[Wb, str, list[dict[str, Any]], SampleGmail]:
    wb = await join("a@example.com")
    run = await finish(wb, (await start(wb, limit=20))["id"])
    items = [p for p in (await page(wb, run["id"]))["items"] if p["label"] and not p["suspicious"]]
    return wb, run["id"], items[:many], mailbox(wb, "a@example.com")


async def undo(wb: Wb, run_id: str, approval: str) -> list[dict[str, Any]]:
    r = await wb.post(f"/api/fresh-start/runs/{run_id}/approvals/{approval}/undo")
    assert r.status_code == 200, r.text
    results: list[dict[str, Any]] = r.json()["results"]
    return results


async def test_a_database_error_in_a_bulk_approval_changes_nothing_unrecorded(
    join: Join, monkeypatch: pytest.MonkeyPatch
) -> None:
    wb, run_id, items, _ = await ready(join)
    before = await labels_of(wb)
    real, calls = store.record_change, []

    async def breaks_once(*args: Any) -> bool:
        calls.append(1)
        if len(calls) == 1:
            raise psycopg.OperationalError("gone")
        return await real(*args)

    monkeypatch.setattr(store, "record_change", breaks_once)
    approval = str(uuid4())
    results = (await decide(wb, run_id, items, archive=True, approval_id=approval))["results"]
    assert sorted(r["status"] for r in results) == ["applied"] * (len(items) - 1) + ["failed"]
    now, saved = await labels_of(wb), await records(wb)
    changed = {t for t in now if now[t] != before[t]}
    assert len(changed) == len(items) - 1
    assert all(saved[t][0] == "applied" and saved[t][1] in now[t] and saved[t][2] for t in changed)
    await undo(wb, run_id, approval)
    assert await labels_of(wb) == before


async def test_an_email_no_longer_claimed_by_the_request_is_not_touched(
    join: Join, monkeypatch: pytest.MonkeyPatch
) -> None:
    wb, run_id, items, gmail = await ready(join, 1)
    real = store.record_change

    async def taken_over(db: Any, email_id: Any, approval_id: Any, *rest: Any) -> bool:
        return await real(db, email_id, uuid4(), *rest)

    monkeypatch.setattr(store, "record_change", taken_over)
    result = (await decide(wb, run_id, items, archive=True))["results"][0]
    assert result["status"] == "failed" and "modify_thread" not in gmail.calls()


async def test_a_refusal_after_a_change_that_got_through_keeps_the_record(
    join: Join, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A try that timed out and was applied, then "too many requests": the last error alone says "refused"."""
    wb, run_id, items, gmail = await ready(join, 2)
    before = await labels_of(wb)
    real = gmail.modify_thread

    async def applied_then_refused(thread_id: str, add: list[str], remove: list[str]) -> Any:
        await real(thread_id, add, remove)
        raise GmailRateLimited

    monkeypatch.setattr(gmail, "modify_thread", applied_then_refused)
    approval = str(uuid4())
    first = (await decide(wb, run_id, items[:1], archive=True, approval_id=approval))["results"][0]
    assert first["status"] == "applied"  # read again: it is there

    reads = gmail.get_thread

    async def refused_and_unreadable(thread_id: str, add: list[str], remove: list[str]) -> Any:
        await real(thread_id, add, remove)
        monkeypatch.setattr(gmail, "get_thread", cannot_read)
        raise GmailRateLimited

    async def cannot_read(thread_id: str, *, full: bool) -> Any:
        raise GmailRateLimited

    monkeypatch.setattr(gmail, "modify_thread", refused_and_unreadable)
    second = (await decide(wb, run_id, items[1:2], archive=True, approval_id=approval))["results"][0]
    assert second["status"] == "failed"
    monkeypatch.setattr(gmail, "get_thread", reads)
    monkeypatch.setattr(gmail, "modify_thread", real)
    # Rejected since: still undoable, and it stays rejected.
    reject = {"decision": "reject", "items": [{"proposal_id": items[1]["id"]}]}
    await wb.post(f"/api/fresh-start/runs/{run_id}/decide", reject)
    assert sorted(r["status"] for r in await undo(wb, run_id, approval)) == ["proposed", "rejected"]
    assert await labels_of(wb) == before


async def test_a_change_that_did_not_happen_is_forgotten_and_later_hand_changes_stay(join: Join) -> None:
    wb, run_id, items, gmail = await ready(join, 1)
    thread_id = items[0]["thread_id"]
    approval = str(uuid4())
    gmail.fail_next("modify_thread", "rate_limited")
    assert (await decide(wb, run_id, items, archive=True, approval_id=approval))["results"][0]["status"] == "failed"
    assert (await records(wb))[thread_id] == ("failed", None, False)
    gmail.fail_next("modify_thread", "unavailable")  # outcome unknown, but reading again shows nothing happened
    await decide(wb, run_id, items, archive=True, approval_id=approval)
    assert (await records(wb))[thread_id] == ("failed", None, False)
    # The person does it themselves, then tries again: nothing of it is this run's to undo.
    names = {x.name: x.id for x in await gmail.list_labels()}
    label = names.get(items[0]["label"]) or (await gmail.create_label(items[0]["label"])).id
    await gmail.modify_thread(thread_id, [label], ["INBOX"])
    assert (await decide(wb, run_id, items, archive=True, approval_id=approval))["results"][0]["status"] == "applied"
    assert await undo(wb, run_id, approval) == []
    assert (await gmail.get_thread(thread_id, full=False)).label_ids == {label}


async def test_a_refused_archive_is_not_remembered_when_the_label_was_already_there(join: Join) -> None:
    wb, run_id, items, gmail = await ready(join, 1)
    label = (await gmail.create_label("Garden")).id
    await gmail.modify_thread(items[0]["thread_id"], [label], [])
    body = {"decision": "approve", "archive": True, "items": [{"proposal_id": items[0]["id"], "label": "Garden"}]}
    gmail.fail_next("modify_thread", "rate_limited")
    r = await wb.post(f"/api/fresh-start/runs/{run_id}/decide", body)
    assert r.json()["results"][0]["status"] == "failed"
    assert (await records(wb))[items[0]["thread_id"]][1:] == (None, False)


async def test_a_conversation_with_a_newer_message_is_labelled_but_not_archived(join: Join) -> None:
    wb, run_id, items, gmail = await ready(join, 1)
    thread_id = items[0]["thread_id"]
    await gmail.send(b"To: someone@example.com\r\nSubject: Re\r\n\r\nhello", thread_id)
    result = (await decide(wb, run_id, items, archive=True))["results"][0]
    assert result["status"] == "applied" and "left in your inbox" in result["note"]
    ids = (await gmail.get_thread(thread_id, full=False)).label_ids
    assert "INBOX" in ids and (await records(wb))[thread_id][2] is False


@pytest.mark.parametrize("then", [None, GmailRateLimited])
async def test_a_reply_that_arrives_during_the_change_does_not_erase_the_record(
    join: Join, monkeypatch: pytest.MonkeyPatch, then: type[Exception] | None
) -> None:
    wb, run_id, items, gmail = await ready(join, 1)
    thread_id = items[0]["thread_id"]
    old = [m.id for m in (await gmail.get_thread(thread_id, full=False)).messages]
    real = gmail.modify_thread

    async def and_a_reply_arrives(tid: str, add: list[str], remove: list[str]) -> Any:
        await real(tid, add, remove)
        monkeypatch.setattr(gmail, "modify_thread", real)
        async with gmail._change():
            gmail.add_message(tid, from_owner=False, text="hello")
        if then:
            raise then
        return await gmail.get_thread(tid, full=False)

    monkeypatch.setattr(gmail, "modify_thread", and_a_reply_arrives)
    approval = str(uuid4())
    result = (await decide(wb, run_id, items, archive=True, approval_id=approval))["results"][0]
    assert result["status"] == "applied"
    status, label, archived = (await records(wb))[thread_id]
    assert status == "applied" and label and archived
    assert [r["status"] for r in await undo(wb, run_id, approval)] == ["proposed"]
    now = await gmail.get_thread(thread_id, full=False)
    assert all("INBOX" in m.label_ids and label not in m.label_ids for m in now.messages if m.id in old)


async def test_a_slow_first_request_cannot_overwrite_the_one_that_took_over(join: Join) -> None:
    wb, run_id, items, _ = await ready(join, 1)
    uid = user_id(wb, "a@example.com")
    db = lambda: wb.app.state.pool.connection(uid)  # noqa: E731
    first, second, email_id = uuid4(), uuid4(), UUID(items[0]["id"])
    wanted = {email_id: (str(items[0]["label"]), False)}
    for approval in (first, second):
        assert await store.start_approval(db, UUID(run_id), approval)
        assert await store.claim(db, UUID(run_id), wanted, approval) == {email_id}
        with psycopg.connect(wb.dsn) as conn:  # as if two minutes had passed
            conn.execute("update fresh_start_emails set claimed_at = now() - interval '1 hour'")
    await store.save_decisions(db, first, [(email_id, "failed", "Trips")])
    assert (await records(wb))[items[0]["thread_id"]][0] == "applying"
    # Writing down a change renews the claim, so nobody takes the email over while Gmail is asked.
    assert await store.record_change(db, email_id, second, "Label_1", ["INBOX"], True)
    assert not await store.claim(db, UUID(run_id), wanted, first)


async def test_a_change_that_hangs_is_given_up_long_before_anyone_may_take_over(
    join: Join, monkeypatch: pytest.MonkeyPatch
) -> None:
    assert review.CHANGE_SECONDS * 2 < store.CLAIM_SECONDS
    wb, run_id, items, gmail = await ready(join, 1)
    monkeypatch.setattr(review, "CHANGE_SECONDS", 0.05)

    async def hangs(tid: str, add: list[str], remove: list[str]) -> Any:
        await asyncio.sleep(30)

    monkeypatch.setattr(gmail, "modify_thread", hangs)
    assert (await decide(wb, run_id, items, archive=True))["results"][0]["status"] == "failed"
    assert (await records(wb))[items[0]["thread_id"]] == ("failed", None, False)
