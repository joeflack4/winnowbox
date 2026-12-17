"""Labels, actions, settings and classification routes."""

from __future__ import annotations

from typing import Any

from tests.conftest import Wb

NEW_ACTION: dict[str, Any] = {
    "label": "Summarize",
    "icon": "file-text",
    "skill": "summarize-thread",
    "extra_prompt": "Three bullets.",
    "input_mode": "full_thread",
    "visibility": {"type": "all"},
    "draft": False,
}


def code(r: Any) -> tuple[int, str]:
    return r.status_code, r.json()["error"]["code"]


# ---------------------------------------------------------------- labels


async def test_label_create_rename_delete_and_list(wb: Wb) -> None:
    r = await wb.post("/api/labels", {"name": "  Projects   2027 "})
    assert r.status_code == 201 and r.json()["name"] == "Projects 2027" and r.json()["is_ai"] is False
    label_id = r.json()["id"]
    assert label_id in [lb["id"] for lb in (await wb.get("/api/labels")).json()]
    assert code(await wb.post("/api/labels", {"name": "PROJECTS 2027"})) == (409, "label_exists")
    renamed = await wb.send("PATCH", f"/api/labels/{label_id}", {"name": "Plans"})
    assert renamed.status_code == 200 and renamed.json()["name"] == "Plans"
    assert code(await wb.send("PATCH", f"/api/labels/{label_id}", {"name": "news"})) == (409, "label_exists")
    assert (await wb.send("DELETE", f"/api/labels/{label_id}")).status_code == 204
    assert code(await wb.send("DELETE", f"/api/labels/{label_id}")) == (404, "not_found")
    assert code(await wb.send("PATCH", "/api/labels/INBOX", {"name": "x"})) == (404, "not_found")
    assert "SENT" not in [lb["id"] for lb in (await wb.get("/api/labels")).json()]


async def test_ai_prefix_names_are_reserved(wb: Wb) -> None:
    assert code(await wb.post("/api/labels", {"name": "?mine"})) == (422, "label_reserved")
    assert code(await wb.send("PATCH", f"/api/labels/{wb.lid('news')}", {"name": "?news2"})) == (422, "label_reserved")
    assert code(await wb.send("PATCH", f"/api/labels/{wb.lid('?news')}", {"name": "plain"})) == (422, "label_reserved")
    assert code(await wb.post("/api/labels", {"name": "bad\nname"})) == (422, "validation_error")
    assert code(await wb.post("/api/labels", {"name": "   "})) == (422, "validation_error")
    assert code(await wb.post("/api/labels", {"name": "x" * 101})) == (422, "validation_error")


async def test_label_double_submit_creates_one(wb: Wb) -> None:
    key = "66666666-6666-4666-8666-666666666666"
    a = await wb.post("/api/labels", {"name": "once"}, key=key)
    b = await wb.post("/api/labels", {"name": "once"}, key=key)
    assert a.status_code == b.status_code == 201 and a.json() == b.json()
    assert wb.gmail is not None and [lb.name for lb in wb.gmail._labels].count("once") == 1


async def test_label_gmail_failure(wb: Wb) -> None:
    assert wb.gmail is not None
    wb.gmail.fail_next("create_label", "unavailable")
    assert code(await wb.post("/api/labels", {"name": "fails"})) == (502, "gmail_unavailable")
    assert "fails" not in [lb.name for lb in wb.gmail._labels]
    assert (await wb.post("/api/labels", {"name": "fails"})).status_code == 201


async def test_label_cache_in_real_mode_follows_changes(make_wb: Any) -> None:
    wb = await make_wb(gmail_mode="real", real_fake_gmail=True)
    await wb.post("/api/sync", {"full": True})
    created = (await wb.post("/api/labels", {"name": "fresh"})).json()
    assert created["id"] in [lb["id"] for lb in (await wb.inbox())["labels"]]


# ---------------------------------------------------------------- actions


async def test_action_list_has_forced_first_drafts_and_locked(wb: Wb) -> None:
    actions = (await wb.get("/api/actions")).json()
    assert [a["handler"] for a in actions[:4]] == [
        "confirm_classification",
        "classify",
        "apply_to_jobs",
        "classify_all",
    ]
    assert all(a["forced"] for a in actions[:4]) and not any(a["forced"] for a in actions[4:])
    assert {a["key"] for a in actions if a["draft"]} == {"update-workflowy", "propose-workflowy-update"}
    assert next(a for a in actions if a["key"] == "reply")["locked"] is True
    # Archive and Delete are fixed row buttons now: they are not actions to order
    assert not {"archive", "trash"} & {a["handler"] for a in actions}


async def test_action_create_edit_draft_delete(wb: Wb) -> None:
    created = await wb.post("/api/actions", NEW_ACTION)
    assert created.status_code == 201
    action = created.json()
    assert (
        action["locked"] is False and action["forced"] is False and action["handler"] is None and action["key"] is None
    )
    edited = await wb.send(
        "PATCH", f"/api/actions/{action['id']}", {"label": "Summarise", "extra_prompt": "", "skill": "other"}
    )
    assert edited.status_code == 200 and edited.json()["label"] == "Summarise" and edited.json()["skill"] == "other"
    shown = (await wb.inbox())["sections"][0]["action_ids"]
    assert action["id"] in shown
    drafted = await wb.send("PATCH", f"/api/actions/{action['id']}", {"draft": True})
    assert drafted.json()["draft"] is True and action["id"] not in (await wb.inbox())["sections"][0]["action_ids"]
    cleared = await wb.send("PATCH", f"/api/actions/{action['id']}", {"skill": None})
    assert cleared.json()["skill"] is None
    assert code(await wb.send("PATCH", f"/api/actions/{action['id']}", {"draft": False})) == (422, "validation_error")
    assert (await wb.send("DELETE", f"/api/actions/{action['id']}")).status_code == 204
    assert action["id"] not in [a["id"] for a in (await wb.get("/api/actions")).json()]
    assert code(await wb.send("PATCH", f"/api/actions/{action['id']}", {"label": "x"})) == (404, "not_found")


async def test_action_validation(wb: Wb) -> None:
    assert code(await wb.post("/api/actions", {**NEW_ACTION, "skill": None})) == (422, "validation_error")
    assert code(await wb.post("/api/actions", {**NEW_ACTION, "visibility": {"type": "ai"}})) == (
        422,
        "validation_error",
    )
    assert (
        code(await wb.post("/api/actions", {**NEW_ACTION, "visibility": {"type": "label_prefix", "prefix": " "}}))[0]
        == 422
    )
    assert code(await wb.post("/api/actions", {**NEW_ACTION, "icon": "Not An Icon"})) == (422, "validation_error")
    assert code(await wb.post("/api/actions", {**NEW_ACTION, "unknown": 1})) == (422, "validation_error")
    assert (await wb.post("/api/actions", {**NEW_ACTION, "skill": None, "draft": True})).status_code == 201


async def test_locked_actions_cannot_be_edited_or_deleted(wb: Wb) -> None:
    reply = await wb.action_id("reply")
    assert code(await wb.send("PATCH", f"/api/actions/{reply}", {"label": "x"})) == (403, "action_locked")
    assert code(await wb.send("DELETE", f"/api/actions/{reply}")) == (403, "action_locked")


async def test_reorder_actions_changes_rows_and_keeps_forced_first(wb: Wb) -> None:
    actions = (await wb.get("/api/actions")).json()
    ids = [a["id"] for a in actions if not a["forced"]]
    reordered = await wb.send("PUT", "/api/actions/order", {"ids": list(reversed(ids))})
    assert reordered.status_code == 200
    got = reordered.json()
    assert [a["id"] for a in got[4:]] == list(reversed(ids)) and [a["forced"] for a in got[:4]] == [True] * 4
    first = (await wb.inbox())["sections"][0]["action_ids"]
    assert first[0] == next(a["id"] for a in got if a["handler"] == "classify")
    assert code(await wb.send("PUT", "/api/actions/order", {"ids": ids[:-1]})) == (422, "validation_error")
    assert code(await wb.send("PUT", "/api/actions/order", {"ids": [*ids[:-1], ids[0]]})) == (422, "validation_error")


# ---------------------------------------------------------------- settings and classification


async def test_settings_roundtrip_and_effect_on_the_inbox(wb: Wb) -> None:
    got = (await wb.get("/api/settings")).json()
    assert got["ai_prefix"] == "?" and "priority:" in got["non_group_prefixes"]
    r = await wb.send(
        "PATCH",
        "/api/settings",
        {"label_order": ["receipts", "news"], "non_group_names": [*got["non_group_names"], "receipts"]},
    )
    assert r.status_code == 200 and r.json()["label_order"] == ["receipts", "news"]
    titles = [s["title"] for s in (await wb.inbox())["sections"]]
    assert "receipts" not in titles  # no longer a group
    assert titles.index("news") < titles.index("finance")
    assert code(await wb.send("PATCH", "/api/settings", {"label_order": [" "]})) == (422, "validation_error")
    assert code(await wb.send("PATCH", "/api/settings", {"ai_prefix": "!"})) == (422, "validation_error")


async def test_buttons_on_each_row_setting_is_seeded_saved_and_checked(wb: Wb) -> None:
    assert (await wb.get("/api/settings")).json()["row_buttons"] == 5
    for value in (1, 3, 10):
        r = await wb.send("PATCH", "/api/settings", {"row_buttons": value})
        assert r.status_code == 200 and r.json()["row_buttons"] == value
        assert (await wb.get("/api/settings")).json()["row_buttons"] == value
    other = (await wb.get("/api/settings")).json()
    assert other["label_order"] is not None and other["ai_prefix"] == "?"  # nothing else changed
    for bad in (0, 11, -1, 5.5, "5", None, True, [5]):
        r = await wb.send("PATCH", "/api/settings", {"row_buttons": bad})
        if bad is None:
            assert r.status_code == 200  # null means "leave it": the field is optional like the others
        else:
            assert code(r) == (422, "validation_error"), bad
    assert (await wb.get("/api/settings")).json()["row_buttons"] == 10  # the refused values changed nothing


async def test_runs_per_hour_setting_defaults_to_600_is_saved_and_checked(wb: Wb) -> None:
    assert (await wb.get("/api/settings")).json()["runner_max_fires_per_hour"] == 600
    for value in (1, 20, 10000):
        r = await wb.send("PATCH", "/api/settings", {"runner_max_fires_per_hour": value})
        assert r.status_code == 200 and r.json()["runner_max_fires_per_hour"] == value
        assert (await wb.get("/api/settings")).json()["runner_max_fires_per_hour"] == value
    for bad in (0, 10001, -1, 5.5, "5", True, [5]):
        r = await wb.send("PATCH", "/api/settings", {"runner_max_fires_per_hour": bad})
        assert code(r) == (422, "validation_error"), bad
    assert (await wb.get("/api/settings")).json()[
        "runner_max_fires_per_hour"
    ] == 10000  # refused values changed nothing


async def test_classification_version_preview_send_and_mark_synced(wb: Wb) -> None:
    first = (await wb.get("/api/classification")).json()
    assert first["version"] == 1 and "Categories" in first["preview"]
    body = {
        "general": "Be strict.",
        "categories": [{"label": "news", "description": "Headlines", "keywords": ["daily"], "examples": []}],
        "archive_done": True,
        "allow_new_labels": False,
    }
    saved = (await wb.send("PUT", "/api/classification", body)).json()
    assert saved["version"] == 2 and "Be strict." in saved["preview"] and "Headlines" in saved["preview"]
    assert (await wb.send("PUT", "/api/classification", body)).json()["version"] == 2  # no change, no new version
    run = await wb.post("/api/classification/send-to-claude")
    assert run.status_code == 202 and run.json()["kind"] == "propose_skill_update"
    synced = (await wb.post("/api/classification/mark-synced")).json()
    assert synced["skill_synced_version"] == synced["version"] == 2
    assert code(await wb.send("PUT", "/api/classification", {**body, "extra": 1})) == (422, "validation_error")
