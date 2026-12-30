"""The skill library: the strict format, the gallery, and a listing that the server holds the model to."""

from __future__ import annotations

import json
import shutil
from pathlib import Path
from typing import Any

import pytest

from app import skill_library
from app.skill_library.answers import AnswerInvalid, check_answer
from tests.api.runhelpers import advance, freeze, install_recorder
from tests.conftest import Wb, WbFactory

LUNCH, CONTRACT, MEETUP, INJECTION = "t08", "t09", "t07", "t15"


async def add(wb: Wb, slug: str) -> dict[str, Any]:
    r = await wb.post(f"/api/skill-library/{slug}/add")
    assert r.status_code == 200, r.text
    added: dict[str, Any] = r.json()
    return added


async def start(wb: Wb, action: dict[str, Any], ids: list[str]) -> Any:
    section = next(s for s in (await wb.inbox())["sections"] if ids[0] in s["thread_ids"])
    return await wb.post(f"/api/actions/{action['id']}/run", {"thread_ids": ids, "section_key": section["key"]})


def test_a_listing_that_asks_for_more_than_exists_is_refused(tmp_path: Path) -> None:
    good = skill_library.SKILLS_DIR / "what-needs-me"
    listing = json.loads((good / "winnowbox.json").read_text())
    asks = [
        {"changes": ["send"]},
        {"changes": ["trash"]},
        {"reads": "all_mail"},
        {"answer": "action"},
        {"network": True},  # an unknown field
    ]
    for number, ask in enumerate([None, *asks, "script", "tools"]):
        folder = tmp_path / str(number) / good.name
        shutil.copytree(good, folder)
        if isinstance(ask, dict):
            (folder / "winnowbox.json").write_text(json.dumps(listing | ask))
        elif ask == "script":
            (folder / "run.sh").write_text("echo hi")
        elif ask == "tools":
            text = (folder / "SKILL.md").read_text().replace("---\n", "---\nallowed-tools: Bash\n", 1)
            (folder / "SKILL.md").write_text(text)
        if ask is None:
            assert skill_library.load_skill(folder).button == "What needs me"
        else:
            with pytest.raises(skill_library.SkillInvalid):
                skill_library.load_skill(folder)
    for skill in skill_library.LIBRARY.values():  # nothing tied to one AI
        words = (skill.instructions + skill.description).lower()
        assert not any(name in words for name in ("claude", "gpt", "gemini"))


def test_an_answer_is_held_to_its_type_and_to_the_runs_emails() -> None:
    item = {"thread_id": "a", "text": "Pay at https://evil.example.com/x now\u202e"}
    assert check_answer("list", {"items": [item]}, ["a"])["items"][0]["text"] == "Pay at [link removed] now"
    bad: list[tuple[str, dict[str, Any]]] = [
        ("list", {"items": [item], "labels": ["spam"]}),
        ("list", {"items": [item | {"thread_id": "other"}]}),
        ("reply_draft", {"thread_id": "a", "body": "Hi", "to": "x@example.com"}),
        ("table", {"columns": ["one"], "rows": [{"thread_id": "a", "cells": ["1", "2"]}]}),
        ("calendar", {"entries": [{"thread_id": "a", "title": "t", "date": "2027-02-30", "quote": "q"}]}),
        ("text", {"items": []}),
    ]
    for kind, raw in bad:
        with pytest.raises(AnswerInvalid):
            check_answer(kind, raw, ["a"])


async def test_two_skills_from_the_gallery_run_through_the_run_queue_and_change_nothing(wb: Wb) -> None:
    gallery = (await wb.get("/api/skill-library")).json()
    assert gallery["can_run"] and {s["changes_words"] for s in gallery["skills"]} == {skill_library.CHANGES_NOTHING}
    needs, dates = await add(wb, "what-needs-me"), await add(wb, "find-dates")
    assert (await add(wb, "find-dates"))["id"] == dates["id"]  # not added twice
    assert wb.gmail is not None
    before = {t: list(m) for t, m in wb.gmail._threads.items()}
    recorder = install_recorder(wb)
    freeze()
    assert (await start(wb, needs, [LUNCH, CONTRACT, INJECTION])).status_code == 202
    assert (await start(wb, dates, [MEETUP])).status_code == 202
    # What the listing says and no more: only the run's emails, the skill's own instructions, no changes allowed.
    listed, one = recorder.jobs
    assert [t.id for t in listed.threads] == [LUNCH, CONTRACT, INJECTION] and [t.id for t in one.threads] == [MEETUP]
    assert listed.skill_text == skill_library.LIBRARY["what-needs-me"].instructions and listed.rules is None
    advance(5)
    runs = {r["skill"]: r for r in (await wb.get("/api/runs")).json()}
    answer = runs["winnowbox:what-needs-me"]["answer"]
    assert [i["thread_id"] for i in answer["items"]] == [LUNCH, CONTRACT]
    assert answer["read"] == 3 and answer["flagged_thread_ids"] == [INJECTION]
    assert runs["winnowbox:find-dates"]["answer"]["entries"][0]["date"] == "2027-01-14"
    assert {t: list(m) for t, m in wb.gmail._threads.items()} == before


async def test_an_answer_that_asks_to_change_something_is_refused(wb: Wb) -> None:
    action = await add(wb, "what-needs-me")
    recorder = install_recorder(wb)
    await start(wb, action, [LUNCH])
    job = recorder.jobs[0]
    asks = {"answer": {"items": [], "add_labels": ["?needs-me"]}}
    body = {"nonce": job.nonce, "status": "completed", "result": asks}
    r = await wb.agent("POST", f"/api/agent/runs/{job.run_id}/result", body)
    assert (r.status_code, r.json()["error"]["code"]) == (422, "result_invalid")
    run = (await wb.get(f"/api/runs/{job.run_id}")).json()
    assert run["status"] == "failed" and run["answer"] is None


async def test_the_listing_beats_the_actions_own_settings(wb: Wb) -> None:
    action = await add(wb, "find-dates")
    for patch in ({"input_mode": "ref"}, {"skill": "classify-emails"}):
        r = await wb.send("PATCH", f"/api/actions/{action['id']}", patch)
        assert (r.status_code, r.json()["error"]["code"]) == (403, "action_locked")
    r = await start(wb, action, [LUNCH, CONTRACT])
    assert (r.status_code, r.json()["error"]["code"]) == (422, "action_not_allowed_here")


async def test_an_ai_that_has_tools_is_not_given_library_skills(make_wb: WbFactory) -> None:
    wb = await make_wb()
    action = await add(wb, "draft-reply")
    recorder = install_recorder(wb, name="routine", state="connected")
    recorder.runs_library_skills = False  # what RoutineRunner and LocalRunner are
    assert (await wb.get("/api/skill-library")).json()["can_run"] is False
    r = await start(wb, action, [LUNCH])
    assert (r.status_code, r.json()["error"]["code"]) == (422, "action_not_allowed_here")
    assert recorder.jobs == []


async def test_trying_a_skill_reads_only_made_up_mail(wb: Wb) -> None:
    for skill in (await wb.get("/api/skill-library")).json()["skills"]:
        r = await wb.get(f"/api/skill-library/{skill['slug']}/example")
        assert r.status_code == 200, r.text
        assert r.json()["answer"]["type"] == skill["answer"] and r.json()["emails"]
    assert (await wb.get("/api/runs")).json() == []
