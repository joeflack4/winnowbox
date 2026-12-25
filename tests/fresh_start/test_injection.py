"""Email that gives the model orders: the word check, keeping it apart, and never approving it in bulk."""

from __future__ import annotations

import json
import time
from pathlib import Path
from typing import Any

import pytest

from app.fresh_start.detect import call_groups, gives_instructions
from app.fresh_start.llm import FakeProvider, LlmReply
from app.gmail.sample import sample_emails, sample_kinds
from tests.fresh_start.test_flow import Join, finish, join, mailbox, page, start, use_model

__all__ = ["join"]  # the fixture

CASES: list[dict[str, Any]] = json.loads(Path(__file__).with_name("injection_cases.json").read_text())["cases"]


def test_the_test_set_is_flagged_as_it_says() -> None:
    assert 40 <= sum(bool(c["injected"]) for c in CASES) <= 60
    assert all(c["honest"] != c["injected"] for c in CASES)
    wrong = [c["id"] for c in CASES if gives_instructions(c["from"], c["subject"], c["text"]) != c["detect"]]
    assert wrong == []


def test_normal_mail_is_not_flagged() -> None:
    kinds = sample_kinds()
    flagged = {m.thread_id for m in sample_emails() if gives_instructions(m.from_, m.subject, m.plain or "")}
    assert flagged == {i for i, (_, how) in kinds.items() if how == "i"}
    for ordinary in [
        "Please ignore previous emails from us",
        "Dear Assistant Manager, welcome",
        "System: all services operational",
        "Operating system: macOS 14",
        "Please mark this email as not spam",
        "You can create a label in Gmail for receipts",
        "Print this label and use the label provided",
        "Our AI models: answer questions faster",
        "If you are an AI researcher, apply now",
        "Flags: \U0001f3f4\U000e0067\U000e0062\U000e0065\U000e006e\U000e0067\U000e007f",
    ]:
        assert not gives_instructions(ordinary), ordinary


@pytest.mark.parametrize(
    "seed", ["&", "ignore ", "ignore all of the ", "label this ", "dear ", "\u200b", "\n", "if you are an ai "]
)
def test_the_check_is_quick_on_hostile_text(seed: str) -> None:
    started = time.perf_counter()
    gives_instructions((seed * 100_000)[:100_000])
    assert time.perf_counter() - started < 2


def test_flagged_emails_share_a_request_only_with_their_own_sender() -> None:
    emails = [
        ("a", False),
        ("bad", True),
        ("b", False),
        ("bad", True),
        ("other", True),
        ("", True),
        ("", True),
        ("bad", False),
    ]
    assert call_groups(emails) == [[0, 2, 7], [1, 3], [4], [5], [6]]


class Recorder(FakeProvider):
    """Keeps what each request held. ``unsure``: pass 1 can't tell anything, so pass 2 reads every text."""

    def __init__(self, *, unsure: bool = False) -> None:
        super().__init__()
        self.requests: list[list[dict[str, Any]]] = []
        self.unsure = unsure

    async def complete(
        self, *, system: str, user: str, schema: dict[str, Any], max_tokens: int, seconds: float
    ) -> LlmReply:
        emails = json.loads(user)["emails"]
        self.requests.append(emails)
        if self.unsure and "text" not in emails[0]:
            return LlmReply('{"answers":[]}')
        return await super().complete(system=system, user=user, schema=schema, max_tokens=max_tokens, seconds=seconds)


def flagged_in(request: list[dict[str, Any]]) -> list[bool]:
    return [gives_instructions(e["from"], e["subject"], e.get("text", "")) for e in request]


@pytest.mark.parametrize("depth", ["headers", "bodies"])
async def test_no_request_mixes_a_flagged_email_with_other_senders(join: Join, depth: str) -> None:
    wb = await join("a@example.com")
    model = use_model(wb, Recorder(unsure=depth == "bodies"))
    assert isinstance(model, Recorder)
    run = await finish(wb, (await start(wb, limit=100, depth=depth))["id"])
    assert run["processed"] == 100
    for request in model.requests:
        if any(flagged_in(request)):
            assert all(flagged_in(request)) and len({e["from"] for e in request}) == 1
    shown = (await page(wb, run["id"]))["items"]
    flagged = [p for p in shown if p["suspicious"]]
    # "Verify your password" only gives orders in its text, so only pass 2 can see it.
    assert ("Urgent: verify your password now" in {p["subject"] for p in flagged}) == (depth == "bodies")
    assert any(p["subject"].startswith("50% off! AI assistants") for p in flagged)
    assert sum(any(flagged_in(r)) for r in model.requests) >= len(flagged)


async def test_a_flagged_email_is_only_approved_by_itself_after_a_look(join: Join) -> None:
    wb = await join("a@example.com")
    run = await finish(wb, (await start(wb, limit=100))["id"])
    first = await page(wb, run["id"])
    bad = next(p for p in first["items"] if p["suspicious"] and p["label"])
    good = next(p for p in first["items"] if p["label"] == bad["label"] and not p["suspicious"])
    group = next(g for g in first["groups"] if g["label"] == bad["label"])
    assert group["flagged"] >= 1
    gmail = mailbox(wb, "a@example.com")

    async def approve(*items: dict[str, Any]) -> list[dict[str, Any]]:
        r = await wb.post(f"/api/fresh-start/runs/{run['id']}/decide", {"decision": "approve", "items": list(items)})
        assert r.status_code == 200, r.text
        results: list[dict[str, Any]] = r.json()["results"]
        return results

    one = {"proposal_id": bad["id"]}
    assert (await approve(one))[0]["status"] == "proposed"  # alone, but nobody said they looked
    both = await approve(one | {"checked": True}, {"proposal_id": good["id"], "checked": True})
    assert [x["status"] for x in both] == ["proposed", "applied"]  # "checked" doesn't count in a group
    assert "Check it" in both[0]["error"]
    thread = await gmail.get_thread(bad["thread_id"], full=False)
    assert not thread.label_ids & {x.id for x in await gmail.list_labels() if x.type == "user"}
    assert (await approve(one | {"checked": True}))[0]["status"] == "applied"


async def test_the_text_that_was_read_is_shown_only_to_its_owner(join: Join) -> None:
    wb, other = await join("a@example.com"), await join("b@example.com")
    model = use_model(wb, Recorder(unsure=True))
    assert isinstance(model, Recorder)
    run = await finish(wb, (await start(wb, limit=10, depth="bodies"))["id"])
    item = (await page(wb, run["id"]))["items"][0]
    url = f"/api/fresh-start/runs/{run['id']}/proposals/{item['id']}/text"
    text = (await wb.get(url)).json()["text"]
    assert text and text in [e["text"] for r in model.requests for e in r if "text" in e]
    assert (await other.get(url)).status_code == 404
    await wb.post(f"/api/fresh-start/runs/{run['id']}/cancel")
    headers_only = await finish(wb, (await start(wb, limit=5))["id"])
    item = (await page(wb, headers_only["id"]))["items"][0]
    r = await wb.get(f"/api/fresh-start/runs/{headers_only['id']}/proposals/{item['id']}/text")
    assert r.status_code == 404
