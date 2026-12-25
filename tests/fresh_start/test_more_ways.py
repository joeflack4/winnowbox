"""Newsletters by their unsubscribe header, one label per sender, archiving, undoing an approval, and learning
from what the person turns down."""

from __future__ import annotations

import json
from typing import Any
from uuid import uuid4

import psycopg

from app.fresh_start.learn import Decided, Lesson, lessons
from app.fresh_start.llm import FakeProvider, LlmReply
from app.gmail.sample_mail import MAILING_LISTS
from tests.conftest import Wb
from tests.fresh_start.test_flow import Join, finish, join, mailbox, page, start, use_model, value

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
