"""Classify on the AI the person chose: who is asked, what a wrong answer leaves alone, and that nothing stands in.

All keys and mail are made up, and a stand-in answers for every provider."""

from __future__ import annotations

import json
from typing import Any

import httpx
import pytest

from app.api.classify_ai import CHOOSE_FIRST, CLICKS_ONLY, NO_AI_ON_CONNECTED
from tests.api import test_gmail_connection
from tests.api.runhelpers import install_recorder, names_of
from tests.api.test_ai_accounts import add_key, choose, rows, stand_in
from tests.api.test_gmail_connection import ENV, ROBIN, Google, connect, synced
from tests.api.test_isolation import sign_up
from tests.api.test_skill_model import INJECTION, real_owner
from tests.api.test_together import mail
from tests.conftest import Wb, WbFactory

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
