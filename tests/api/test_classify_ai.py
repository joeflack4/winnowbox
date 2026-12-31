"""Classify on the AI the person chose: who is asked, what a wrong answer leaves alone, and that nothing stands in.

All keys and mail are made up, and a stand-in answers for every provider."""

from __future__ import annotations

import asyncio
import json
from typing import Any

import httpx
import pytest

from app.ai import hosted as hosting
from app.ai.adapters import HttpProvider, _error_of
from app.ai.base import LlmNotConfigured, LlmRefused, LlmReply
from app.api.classify_ai import (
    AFTER_ANSWER_SECONDS,
    CHOOSE_FIRST,
    CLICKS_ONLY,
    HOSTED_NAME,
    NO_AI_ON_CONNECTED,
    TOO_BIG,
    _in_turn,
    _Tried,
)
from app.gmail.base import GmailThread
from app.runner.model import DEADLINE_SECONDS
from tests.api import test_gmail_connection
from tests.api.runhelpers import advance, freeze, install_recorder, names_of
from tests.api.test_ai_accounts import add_key, choose, rows
from tests.api.test_gmail_connection import ENV, ROBIN, Google, connect, synced
from tests.api.test_hosted_ai import Spy, holds, person, spent, switch, user_id
from tests.api.test_isolation import sign_up
from tests.api.test_skill_model import INJECTION, real_owner
from tests.api.test_together import mail
from tests.conftest import Wb, WbFactory, patch

google = test_gmail_connection.google  # the fixture: a stand-in for Google


class Sorter:
    """Stands in for the person's provider. ``answers``: what to say, by the emails sent; an int is a status."""

    def __init__(self) -> None:
        self.asked: list[list[dict[str, Any]]] = []
        self.replies: list[Any] = []

    async def handle(self, request: httpx.Request) -> httpx.Response:
        if request.method == "GET":
            return httpx.Response(200, json={"data": []})
        body = json.loads(request.content)
        emails = json.loads(body["messages"][1]["content"])["emails"]
        self.asked.append(emails)
        reply = self.replies.pop(0) if self.replies else None
        if isinstance(reply, int):
            return httpx.Response(reply, json={})
        if reply is None:
            reply = [{"email": e["n"], "label": 1, "sure": "high"} for e in emails]
        text = reply if isinstance(reply, str) else json.dumps({"answers": reply})
        return httpx.Response(200, json={"choices": [{"message": {"content": text}}]})


def sorter(wb: Wb) -> Sorter:
    fake = Sorter()
    wb.app.state.ai.transport = httpx.MockTransport(fake.handle)
    return fake


async def own(wb: Wb, person: Wb) -> Sorter:
    fake = sorter(wb)
    assert (await add_key(person)).status_code == 200
    assert (await choose(person, "openai")).status_code == 200
    return fake


async def uncategorized(person: Wb) -> list[str]:
    sections = (await person.inbox())["sections"]
    return list(next(s["thread_ids"] for s in sections if s["kind"] == "uncategorized"))


async def classify_all(person: Wb, **body: Any) -> httpx.Response:
    return await person.post("/api/classify-all", body)


async def classify(person: Wb, thread_ids: list[str], **extra: Any) -> httpx.Response:
    action = await person.action_id("classify-emails")
    body = {"thread_ids": thread_ids, "section_key": "uncategorized", **extra}
    return await person.post(f"/api/actions/{action}/run", body)


@pytest.fixture
async def live(make_wb: WbFactory) -> Wb:
    return await make_wb(env={**ENV, "GMAIL_CONNECT": "0"})


async def test_classify_asks_the_persons_ai_and_leaves_what_it_gets_wrong(live: Wb) -> None:
    bea = await sign_up(live, features=["inbox"])
    ai = await own(live, bea)
    assert (await bea.send("PUT", "/api/ai/classify", {"chosen": True})).status_code == 422  # the owner's switch
    before = await uncategorized(bea)
    # Email 1 is right, 2 has a label that doesn't exist, 3 is answered twice, 4 and 5 are left out.
    ai.replies = [
        [
            {"email": 1, "label": 1, "sure": "high"},
            {"email": 2, "label": 999, "sure": "high"},
            {"email": 3, "label": 1, "sure": "low"},
            {"email": 3, "label": 1, "sure": "low"},
        ]
    ]
    r = await classify_all(bea)
    assert r.status_code == 202, r.text
    first = r.json()
    [run] = first["runs"]
    assert first["ai"] == "own:OpenAI" and run["status"] == "completed" and len(ai.asked[0]) == 5
    assert len(run["thread_ids"]) == 5 and len(first["unsorted_thread_ids"]) == 4
    assert run["outcome"] == {"applied": 1, "failed": 0, "skipped": 4} and first["remaining"] == len(before) - 5
    [labelled] = set(run["thread_ids"]) - set(first["unsorted_thread_ids"])
    after = await uncategorized(bea)
    assert set(before) - set(after) == {labelled}  # a "?label" suggestion, which the person confirms
    assert any(labelled in s["thread_ids"] and s["kind"] == "ai" for s in (await bea.inbox())["sections"])
    # The rest of the click goes to the same AI or nowhere.
    await choose(bea, None)
    r = await classify_all(bea, skip_thread_ids=run["thread_ids"], ai=first["ai"])
    assert (r.status_code, r.json()["error"]["code"]) == (422, "action_not_allowed_here") and len(ai.asked) == 1


async def test_nothing_stands_in_and_an_error_half_way_keeps_what_was_done(live: Wb) -> None:
    bea = await sign_up(live, features=["inbox"])
    ai = await own(live, bea)
    ai.replies = [None, 402]
    first = (await classify_all(bea)).json()
    assert first["runs"][0]["outcome"]["applied"] == 5
    second = (await classify_all(bea, skip_thread_ids=first["runs"][0]["thread_ids"], ai=first["ai"])).json()
    [failed] = second["runs"]
    assert (failed["status"], failed["error"]["code"]) == ("failed", "ai_out_of_credit") and len(ai.asked) == 2
    left = await uncategorized(bea)
    assert not set(first["runs"][0]["thread_ids"]) & set(left) and set(failed["thread_ids"]) <= set(left)
    ai.replies = ["I would rather not."]
    bad = (await classify(bea, left[:2])).json()["runs"][0]
    assert bad["error"]["code"] == "result_invalid" and await uncategorized(bea) == left


async def test_email_that_gives_orders_goes_apart_and_only_so_often(make_wb: WbFactory) -> None:
    wb, deployed = await real_owner(make_wb, WINNOWBOX_GMAIL_CONNECT=ENV["WINNOWBOX_GMAIL_CONNECT"])
    flood = await mail(wb, [f"Spam <spam{n}@b.example>" for n in range(7)], "f")
    ai = await own(wb, wb)
    assert (await wb.send("PUT", "/api/ai/classify", {"chosen": True})).status_code == 200
    held: list[str] = []
    done: list[str] = []
    skip: list[str] = []
    for _ in range(20):
        data = (await classify_all(wb, skip_thread_ids=skip)).json()
        held += data["held_thread_ids"]
        done += [t for r in data["runs"] for t in r["thread_ids"]]
        skip = done + held + [x["thread_id"] for x in data["archived"]]
        if not data["remaining"]:
            break
    odd = {*flood, INJECTION}
    calls = [[e["subject"] for e in asked] for asked in ai.asked]
    apart = [c for c in calls if any(s.startswith("S f") for s in c)]
    assert len(apart) == 5 and all(len(c) == 1 for c in apart)  # one sender a call, and five calls at most
    assert set(held) and set(held) <= odd and set(held) | (set(done) & odd) == odd and deployed.asked == []


async def test_the_owner_stays_on_claude_until_they_say_otherwise(make_wb: WbFactory) -> None:
    wb, deployed = await real_owner(make_wb, WINNOWBOX_GMAIL_CONNECT=ENV["WINNOWBOX_GMAIL_CONNECT"])
    claude = install_recorder(wb, name="routine", state="connected")
    ai = await own(wb, wb)
    assert (await wb.get("/api/ai")).json()["classify_with_chosen"] is False
    assert (await wb.get("/api/status")).json()["classify"]["by"] == "default"
    ids = await uncategorized(wb)
    assert (await classify(wb, ids[:1])).json()["ai"] == "default"
    assert len(claude.jobs) == 1 and ai.asked == []

    assert (await wb.send("PUT", "/api/ai/classify", {"chosen": True})).json()["classify_with_chosen"] is True
    assert (await wb.get("/api/status")).json()["classify"]["name"] == "OpenAI"
    data = (await classify(wb, ids[1:2])).json()
    assert data["ai"] == "own:OpenAI" and len(ai.asked) == 1 and len(claude.jobs) == 1 and deployed.asked == []
    assert any(n.startswith("?") for n in names_of(wb, ids[1]))
    # Stopping using the AI takes the switch back with it.
    await choose(wb, None)
    assert (await choose(wb, "openai")).json()["classify_with_chosen"] is False
    assert await rows(wb, "select 1 from ai_choice where classify") == []


@pytest.mark.parametrize("gate", ["off", "clicks", "all"])
async def test_connected_mail_is_classified_only_as_far_as_the_deployment_allows(
    make_wb: WbFactory, google: Google, gate: str
) -> None:
    wb = await make_wb(env={**ENV, "CONNECTED_GMAIL_AI": gate})
    ann = await sign_up(wb, "ann@example.com")
    await connect(ann, google, ROBIN)
    await synced(ann)
    ids = await uncategorized(ann)
    if not ids:
        pytest.fail("the stand-in mailbox has nothing to classify")
    none_yet = await classify(ann, ids[:1])
    assert none_yet.json()["error"]["message"] == (NO_AI_ON_CONNECTED if gate == "off" else CHOOSE_FIRST)

    assert (await ann.post("/api/labels", {"name": "Work"})).status_code in (200, 201)
    ai = await own(wb, ann)
    one = await classify(ann, ids[:1])
    every = await classify_all(ann)
    if gate == "off":
        assert one.json()["error"]["message"] == every.json()["error"]["message"] == NO_AI_ON_CONNECTED
    else:
        assert one.status_code == 202 and one.json()["runs"], one.text
    if gate == "clicks":
        assert every.json()["error"]["message"] == CLICKS_ONLY
    if gate == "all":
        assert every.status_code == 202, every.text
    assert len(ai.asked) == {"off": 0, "clicks": 1, "all": 1 + bool(ids[1:])}[gate]


async def click(person: Wb) -> tuple[list[dict[str, Any]], list[str]]:
    """Classify all as the browser repeats it: every answer, and what was dealt with."""
    answers: list[dict[str, Any]] = []
    done: list[str] = []
    for _ in range(100):
        data = (await classify_all(person, skip_thread_ids=done)).json()
        answers.append(data)
        again = set(data["retry_thread_ids"])
        done += [t for r in data["runs"] for t in r["thread_ids"] if t not in again]
        done += [x["thread_id"] for x in data["archived"]] + data["held_thread_ids"]
        if not data["remaining"]:
            break
    return answers, done


class Refuser(Sorter):
    """Refuses, as a content filter does, any call that holds the subject ``bad``."""

    bad = ""

    async def handle(self, request: httpx.Request) -> httpx.Response:
        if request.method == "POST":
            emails = json.loads(json.loads(request.content)["messages"][1]["content"])["emails"]
            if any(e["subject"] == self.bad for e in emails):
                self.asked.append(emails)
                return httpx.Response(400, json={"error": {"code": "content_filter"}})
        return await super().handle(request)


async def test_one_email_the_model_refuses_costs_no_other_and_goes_last(live: Wb) -> None:
    bea = await sign_up(live, features=["inbox"])
    await own(live, bea)
    ai = Refuser()
    live.app.state.ai.transport = httpx.MockTransport(ai.handle)
    before = await uncategorized(bea)
    bad = before[2]
    ai.bad = (await bea.inbox())["threads"][bad]["subject"]
    answers, done = await click(bea)
    assert set(done) == set(before) and await uncategorized(bea) == [bad]
    # The call of five is refused. The others go first, then each of the five once by itself.
    sizes = [len(c) for c in ai.asked]
    assert sizes[:2] == [5, 5] and sizes[-5:] == [1, 1, 1, 1, 1]  # (a call of one in between: email that gives orders)
    failed = [r for a in answers for r in a["runs"] if r["status"] == "failed"]
    assert [(r["error"]["code"], len(r["thread_ids"])) for r in failed] == [("ai_refused", 5), ("ai_refused", 1)]
    assert all(not r["thread_subjects"] or set(r["thread_subjects"]) == {None} for a in answers for r in a["runs"])
    assert await rows(live, "select 1 from runs where thread_subjects <> '{}'") == []

    ai.asked.clear()
    assert (await classify_all(bea)).json()["remaining"] == 0 and [len(c) for c in ai.asked] == [1]


async def test_flagged_email_is_tried_least_first_and_one_that_changed_is_left_alone(make_wb: WbFactory) -> None:
    wb, _ = await real_owner(make_wb, WINNOWBOX_GMAIL_CONNECT=ENV["WINNOWBOX_GMAIL_CONNECT"])
    await mail(wb, [f"Spam <spam{n}@b.example>" for n in range(8)], "f")
    ai = await own(wb, wb)
    await wb.send("PUT", "/api/ai/classify", {"chosen": True})
    ai.replies = [[]] * 20  # no label for anything
    freeze()
    await click(wb)
    first = {e["subject"] for c in ai.asked for e in c if e["subject"].startswith("S f")}
    advance(11 * 60)
    ai.asked.clear()
    ai.replies = [[]] * 20
    await click(wb)
    second = [e["subject"] for c in ai.asked for e in c if e["subject"].startswith("S f")]
    assert len(first) == 5 and {f"S f{n:03}" for n in range(8)} - first <= set(second[:3])

    # Archived while the model was asked: it gets no label.
    advance(11 * 60)
    ids = await uncategorized(wb)
    assert wb.gmail is not None

    async def archive_meanwhile(request: httpx.Request) -> httpx.Response:
        if request.method == "POST":
            await wb.gmail.modify_thread(ids[0], [], ["INBOX"])  # type: ignore[union-attr]
        return await ai.handle(request)

    wb.app.state.ai.transport = httpx.MockTransport(archive_meanwhile)
    ai.replies = []
    data = (await classify(wb, ids[:1])).json()
    assert data["runs"][0]["outcome"] == {"applied": 0, "failed": 0, "skipped": 1}
    assert data["unsorted_thread_ids"] == [] and not any(n.startswith("?") for n in names_of(wb, ids[0]))


async def test_the_switch_holds_for_one_account_and_the_page_that_says_claude_sends_nowhere_else(
    make_wb: WbFactory,
) -> None:
    wb, _ = await real_owner(make_wb, WINNOWBOX_GMAIL_CONNECT=ENV["WINNOWBOX_GMAIL_CONNECT"])
    install_recorder(wb, name="routine", state="connected")
    ai = await own(wb, wb)
    assert (await add_key(wb, "groq")).status_code == 200

    async def switch_on() -> None:
        r = await wb.send("PUT", "/api/ai/classify", {"chosen": True})
        assert r.json()["classify_with_chosen"] is True

    said = (await wb.get("/api/status")).json()["classify"]["ai"]
    await switch_on()
    r = await classify(wb, (await uncategorized(wb))[:1], ai=said)
    assert (said, r.status_code, ai.asked) == ("default", 422, [])
    assert (await choose(wb, "groq")).json()["classify_with_chosen"] is False  # another provider
    await switch_on()
    assert (await add_key(wb, "groq", "sk-another-made-up-key-ABCD")).status_code == 200  # another key
    assert (await wb.get("/api/ai")).json()["classify_with_chosen"] is False


def test_a_filtered_input_is_not_a_bad_key() -> None:
    body = {"error": {"code": 403, "metadata": {"flagged_input": "..."}}}
    assert isinstance(_error_of(403, body), LlmRefused) and isinstance(_error_of(403, {}), LlmNotConfigured)


async def test_classify_on_the_hosted_ai_counts_each_call_and_the_limit_leaves_no_run(make_wb: WbFactory) -> None:
    wb = await make_wb(env={"SIGNUPS_OPEN": "1", "HOSTED_AI_DAILY_USD": "0.001"})
    spy = wb.app.state.hosted_llm = Spy()
    bea = await person(wb)
    await switch(bea)
    status = (await bea.get("/api/status")).json()["classify"]
    assert (status["by"], status["name"], status["ai"].startswith("hosted:")) == ("ai", HOSTED_NAME, True)
    first = (await classify_all(bea)).json()
    assert first["runs"][0]["status"] == "completed" and first["ai"] == status["ai"]
    bea_id = await user_id(wb)
    one = await spent(wb, bea_id)
    assert one > 0 and await holds(wb) == 0
    done = first["runs"][0]["thread_ids"]
    for _ in range(40):
        r = await classify_all(bea, skip_thread_ids=done, ai=first["ai"])
        if r.status_code != 202:
            break
        done += [t for run in r.json()["runs"] for t in run["thread_ids"]]
    assert (r.status_code, r.json()["error"]["code"]) == (429, "rate_limited")
    assert "limit for Winnowbox's hosted AI is used up" in r.json()["error"]["message"]
    assert await rows(wb, "select 1 from runs where status <> 'completed'") == [] and await holds(wb) == 0
    calls = len(spy.asked)
    assert calls == len(await rows(wb, "select 1 from runs")) and await spent(wb, bea_id) <= 1000
    await switch(bea, on=False)
    assert (await classify_all(bea, ai=first["ai"])).status_code == 422 and len(spy.asked) == calls


def test_ordinary_email_goes_before_what_the_ai_refused() -> None:
    history = {"a": _Tried(True, True, 0.0), "b": _Tried(True, False, 0.0), "c": _Tried(True, True, 0.0)}
    assert _in_turn(["b", "a", "new", "c", "newer"], history) == ["new", "newer", "a", "c", "b"]


async def test_the_model_gets_less_than_the_whole_request_and_changed_mail_is_read_side_by_side(live: Wb) -> None:
    bea = await sign_up(live, features=["inbox"])
    await own(live, bea)
    given: list[float] = []
    asked = HttpProvider.complete

    async def complete(self: HttpProvider, **kw: Any) -> LlmReply:
        given.append(kw["seconds"])
        return await asked(self, **kw)

    patch(HttpProvider, "complete", complete)
    user = (await rows(live, "select id from users where email = 'bea@example.com'"))[0]["id"]
    mailbox = live.app.state.samples.get(user)
    read, busy, most = mailbox.get_thread, 0, 0

    async def get_thread(thread_id: str, **kw: Any) -> GmailThread:
        nonlocal busy, most
        if given and most < 5:  # only what is read after the model answered
            busy, most = busy + 1, max(most, busy + 1)
            await asyncio.sleep(0.05)
            busy -= 1
        thread: GmailThread = await read(thread_id, **kw)
        return thread

    patch(mailbox, "get_thread", get_thread)
    assert (await classify_all(bea)).json()["runs"][0]["outcome"]["applied"] == 5
    assert given[0] <= DEADLINE_SECONDS - AFTER_ANSWER_SECONDS and most == 5


async def test_label_notes_too_long_for_the_hosted_ai_are_said_so(make_wb: WbFactory) -> None:
    wb = await make_wb(env={"SIGNUPS_OPEN": "1"})
    spy = wb.app.state.hosted_llm = Spy()
    bea = await person(wb)
    await switch(bea)
    patch(hosting, "MAX_INPUT_BYTES", 100)
    r = await classify_all(bea)
    assert (r.status_code, r.json()["error"]["message"]) == (422, TOO_BIG)
    assert spy.asked == [] and await rows(wb, "select 1 from runs") == [] and await holds(wb) == 0
