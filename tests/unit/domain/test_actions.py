"""Action resolution and the action form rules (guide sections 10.5 and 16.1)."""

from __future__ import annotations

import pytest

from app.api.schemas import ActionInput, ActionPatch
from app.domain.actions import (
    FIXED_ROW_HANDLERS,
    intersect_actions,
    is_action_allowed,
    resolve_actions,
    validate_action_input,
)
from app.domain.models import ActionDef, SectionKind, Visibility
from tests.unit.domain.factories import SETTINGS, action, section, seeded_actions


def keys(actions: list[ActionDef]) -> list[str | None]:
    return [a.key for a in actions]


ACTIONS = seeded_actions()
COMMON = ["organize", "reply", "forward"]


@pytest.mark.parametrize(
    ("kind", "base", "expected"),
    [
        ("uncategorized", None, ["classify", *COMMON]),
        ("base", "Receipts", COMMON),
        ("ai", "Receipts", ["confirm", *COMMON]),
        ("base", "job-hunt", ["apply", "list-job-postings", "organize", "reply", "forward"]),
        ("base", "JOBS", ["apply", "list-job-postings", "organize", "reply", "forward"]),
        ("ai", "job-hunt", ["confirm", "list-job-postings", "organize", "reply", "forward"]),
        ("base", "jo", COMMON),
        ("base", "my-job", COMMON),
    ],
)
def test_resolve_actions(kind: SectionKind, base: str | None, expected: list[str]) -> None:
    assert keys(resolve_actions(section(kind, base), ACTIONS, SETTINGS)) == expected


def test_ai_job_section_has_no_apply_to_jobs() -> None:
    assert "apply" not in keys(resolve_actions(section("ai", "job-hunt"), ACTIONS, SETTINGS))


def test_classify_all_never_shows_on_rows() -> None:
    cases: list[tuple[SectionKind, str | None]] = [("uncategorized", None), ("base", "job"), ("ai", "x")]
    for kind, base in cases:
        assert "classify-all" not in keys(resolve_actions(section(kind, base), ACTIONS, SETTINGS))


def test_the_list_is_the_full_ordered_list_with_the_forced_action_first() -> None:
    """The server sends every action; the browser decides how many get a button (the "Buttons on each row" setting)."""
    result = resolve_actions(section("base", "job-hunt"), ACTIONS, SETTINGS)
    assert keys(result) == ["apply", "list-job-postings", "organize", "reply", "forward"]
    assert result[0].forced


def test_archive_and_delete_are_fixed_buttons_never_ordered_actions() -> None:
    """Rows from before migration 0003 (or a missed one) must not bring Archive and Delete back into the order."""
    legacy = [
        action("archive", handler="archive", position=1, locked=True),
        action("trash", handler="trash", position=2, locked=True),
    ]
    result = resolve_actions(section("base", "Receipts"), [*legacy, *ACTIONS], SETTINGS)
    assert keys(result) == COMMON
    assert {"archive", "trash"} == FIXED_ROW_HANDLERS


def test_drafts_and_deleted_are_hidden() -> None:
    extra = [action("d", draft=True), action("x", deleted=True), action("ok", position=20)]
    result = resolve_actions(section("base", "Receipts"), [*ACTIONS, *extra], SETTINGS)
    assert keys(result)[-1] == "ok" and "d" not in keys(result) and "x" not in keys(result)


def test_owner_order_follows_position_not_list_order() -> None:
    actions = [action("b", position=2), action("a", position=1), action("c", position=3)]
    assert keys(resolve_actions(section("base", "x"), actions, SETTINGS)) == ["a", "b", "c"]


def test_deleted_forced_action_is_not_shown() -> None:
    forced_gone = [a for a in ACTIONS if a.handler != "classify"]
    assert "classify" not in keys(resolve_actions(section("uncategorized"), forced_gone, SETTINGS))
    deleted = [
        a if a.handler != "classify" else action("classify", handler="classify", deleted=True, forced=True)
        for a in ACTIONS
    ]
    assert "classify" not in keys(resolve_actions(section("uncategorized"), deleted, SETTINGS))


@pytest.mark.parametrize(
    ("vis", "kind", "base", "expected"),
    [
        (Visibility(type="all"), "uncategorized", None, True),
        (Visibility(type="all"), "ai", "x", True),
        (Visibility(type="uncategorized"), "uncategorized", None, True),
        (Visibility(type="uncategorized"), "base", "x", False),
        (Visibility(type="ai"), "ai", "x", True),
        (Visibility(type="ai"), "base", "x", False),
        (Visibility(type="label_prefix", prefix="Job"), "base", "job-hunt", True),
        (Visibility(type="label_prefix", prefix="job"), "ai", "Jobs", True),
        (Visibility(type="label_prefix", prefix="job"), "uncategorized", None, False),
        (Visibility(type="label_prefix", prefix="job"), "base", "other", False),
        (Visibility(type="label_prefix", prefix=None), "base", "job", False),
        (Visibility(type="label_prefix", prefix=""), "base", "job", False),
        (Visibility(type="top_bar"), "base", "x", False),
    ],
)
def test_visibility_rules(vis: Visibility, kind: SectionKind, base: str | None, expected: bool) -> None:
    assert is_action_allowed(action("a", visibility=vis), section(kind, base), SETTINGS) is expected


def test_is_action_allowed_forced_handlers_follow_the_section() -> None:
    by_handler = {a.handler: a for a in ACTIONS if a.forced}
    assert is_action_allowed(by_handler["classify"], section("uncategorized"), SETTINGS)
    assert not is_action_allowed(by_handler["classify"], section("base", "x"), SETTINGS)
    assert is_action_allowed(by_handler["confirm_classification"], section("ai", "x"), SETTINGS)
    assert not is_action_allowed(by_handler["confirm_classification"], section("base", "x"), SETTINGS)
    assert is_action_allowed(by_handler["apply_to_jobs"], section("base", "Job"), SETTINGS)
    assert not is_action_allowed(by_handler["apply_to_jobs"], section("ai", "job"), SETTINGS)
    assert not is_action_allowed(by_handler["classify_all"], section("uncategorized"), SETTINGS)


def test_is_action_allowed_refuses_drafts_and_deleted() -> None:
    assert not is_action_allowed(action("a", draft=True), section("base", "x"), SETTINGS)
    assert not is_action_allowed(action("a", deleted=True), section("base", "x"), SETTINGS)


def test_intersection_of_rows() -> None:
    uncategorized = resolve_actions(section("uncategorized"), ACTIONS, SETTINGS)
    plain = resolve_actions(section("base", "Receipts"), ACTIONS, SETTINGS)
    ai = resolve_actions(section("ai", "Receipts"), ACTIONS, SETTINGS)
    jobs = resolve_actions(section("base", "job"), ACTIONS, SETTINGS)
    assert keys(intersect_actions([uncategorized, plain])) == COMMON
    assert keys(intersect_actions([ai, ai])) == ["confirm", *COMMON]
    assert keys(intersect_actions([jobs, plain])) == ["organize", "reply", "forward"]
    assert keys(intersect_actions([uncategorized])) == ["classify", *COMMON]
    assert keys(intersect_actions([uncategorized, uncategorized, plain])) == COMMON


def test_intersection_never_offers_apply_to_jobs_and_handles_empty() -> None:
    jobs = resolve_actions(section("base", "job"), ACTIONS, SETTINGS)
    assert "apply" not in keys(intersect_actions([jobs, jobs]))
    assert intersect_actions([]) == []
    assert intersect_actions([[], jobs]) == []


# ---------------------------------------------------------------- the form


def make_input(**over: object) -> ActionInput:
    data: dict[str, object] = {
        "label": "Ship it",
        "icon": "star",
        "skill": "my-skill",
        "extra_prompt": "",
        "input_mode": "ref",
        "visibility": {"type": "all"},
        "draft": False,
    }
    data.update(over)
    return ActionInput.model_validate(data)


@pytest.mark.parametrize(
    ("over", "errors"),
    [
        ({}, 0),
        ({"label": "   "}, 1),
        ({"skill": None}, 1),
        ({"skill": None, "draft": True}, 0),
        ({"skill": "  "}, 1),
        ({"visibility": {"type": "top_bar"}}, 1),
        ({"visibility": {"type": "ai"}}, 1),
        ({"visibility": {"type": "uncategorized"}}, 0),
        ({"visibility": {"type": "label_prefix", "prefix": "job"}}, 0),
        ({"visibility": {"type": "label_prefix", "prefix": "  "}}, 1),
    ],
)
def test_validate_new_action(over: dict[str, object], errors: int) -> None:
    assert len(validate_action_input(make_input(**over), None)) == errors


CURRENT = action("mine", skill="s", draft=True, visibility=Visibility(type="all"))


@pytest.mark.parametrize(
    ("patch", "errors"),
    [
        ({}, 0),
        ({"label": "New"}, 0),
        ({"draft": False}, 0),  # the current skill is kept
        ({"draft": False, "skill": None}, 1),
        ({"skill": None}, 0),  # still a draft
        ({"visibility": {"type": "ai"}}, 1),
        ({"visibility": {"type": "label_prefix", "prefix": "x"}}, 0),
        ({"label": " "}, 1),
    ],
)
def test_validate_patch(patch: dict[str, object], errors: int) -> None:
    assert len(validate_action_input(ActionPatch.model_validate(patch), CURRENT)) == errors


def test_patch_publishing_a_draft_without_a_skill_is_refused() -> None:
    current = action("mine", skill=None, draft=True)
    assert validate_action_input(ActionPatch.model_validate({"draft": False}), current)
    assert not validate_action_input(ActionPatch.model_validate({"draft": False, "skill": "s"}), current)
