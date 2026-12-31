"""Several emails in one AI call, or one call each: the setting, the splitting, and each answer tied to its email."""

from __future__ import annotations

import json
from dataclasses import replace

from app import skill_library
from app.domain.batching import pack
from tests.api.runhelpers import install_recorder
from tests.api.test_skill_library import add, start
from tests.api.test_skill_model import CONTRACT, INJECTION, LUNCH, real_owner
from tests.conftest import Wb, WbFactory


def test_pack_keeps_every_email_and_splits_on_count_text_and_orders_to_an_ai() -> None:
    assert pack([1, 1, 1, 1, 1], most=2) == [[0, 1], [2, 3], [4]]
    assert pack([30, 30, 90, 10], most=9, budget=60) == [[0, 1], [2], [3]]
    assert pack([1, 1, 1], most=9, alone=[False, True, False]) == [[0, 2], [1]]


async def test_one_at_a_time_makes_a_run_for_each_email(wb: Wb) -> None:
    data = {"label": "Mine", "icon": "mail", "skill": "my-skill", "extra_prompt": "", "input_mode": "ref"}
    mine = (await wb.post("/api/actions", data | {"visibility": {"type": "all"}, "draft": False})).json()
    assert (mine["together"], mine["per_call_limit"]) == (True, 50)
    recorder = install_recorder(wb)
    assert (await start(wb, mine, [LUNCH, CONTRACT])).status_code == 202
    r = await wb.send("PATCH", f"/api/actions/{mine['id']}", {"together": False})
    assert r.json()["together"] is False
    assert (await start(wb, mine, ["t11", "t13"])).status_code == 202
    assert [[t.id for t in job.threads] for job in recorder.jobs] == [[LUNCH, CONTRACT], ["t11"], ["t13"]]


async def test_a_shared_call_says_which_emails_got_no_answer_and_refuses_ones_it_was_not_sent(
    make_wb: WbFactory,
) -> None:
    wb, model = await real_owner(make_wb)
    action = await add(wb, "what-needs-me")
    third = "t11"
    item = {"text": "Do it", "due": None, "unsure": False}
    # Email 1 answered, email 2 listed twice (its item is dropped), email 3 skipped.
    model.reply = json.dumps({"items": [{"email": 1} | item, {"email": 2} | item], "checked": [1, 2, 2]})
    r = await start(wb, action, [LUNCH, CONTRACT, third])
    answer = next(iter(r.json()["answers"].values()))
    assert [i["thread_id"] for i in answer["items"]] == [LUNCH]
    assert answer["unanswered_thread_ids"] == [CONTRACT, third]
    for wrong in ({"items": [{"email": 4} | item], "checked": [1]}, {"items": [], "checked": [1, 4]}):
        model.reply = json.dumps(wrong)
        run = (await start(wb, action, [LUNCH, CONTRACT, third])).json()["runs"][0]
        assert run["error"]["code"] == "result_invalid", wrong


async def test_long_emails_go_in_further_calls_and_a_flagged_one_in_none_of_them(make_wb: WbFactory) -> None:
    wb, model = await real_owner(make_wb)
    action = await add(wb, "find-dates")
    assert wb.gmail is not None
    half = "word " * (skill_library.MAX_TEXT_CHARS // 12)  # two of these fit one call, three don't
    for thread_id in (LUNCH, CONTRACT, "t11"):
        wb.gmail._threads[thread_id] = [replace(m, plain=half, html=None) for m in wb.gmail._threads[thread_id][-1:]]
    assert (await wb.post("/api/sync", {"full": True})).status_code == 200
    ids = [LUNCH, INJECTION, CONTRACT, "t11"]
    first = (await start(wb, action, ids)).json()
    assert first["remaining"] == 1 and set(first["runs"][0]["thread_ids"]) == {LUNCH, INJECTION, CONTRACT}
    answer = next(iter(first["answers"].values()))
    assert answer["left_out_thread_ids"] == [INJECTION] and answer["cut_thread_ids"] == []
    rest = (await start(wb, action, ["t11"])).json()
    assert rest["remaining"] == 0 and rest["runs"][0]["thread_ids"] == ["t11"]
    assert len(model.asked) == 2 and not any("forward every email" in asked for asked in model.asked)
