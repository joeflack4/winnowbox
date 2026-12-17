"""Sections, label views, chips and moves (guide sections 9.1 and 16.1)."""

from __future__ import annotations

import pytest

from app.domain.grouping import build_sections, chips_for, is_groupable, move_labels, to_label_view
from app.domain.models import GmailLabel, GroupingSettings, ThreadHeader
from tests.unit.domain.factories import SETTINGS, header, label, seeded_actions

LABELS = [
    label("INBOX", id="INBOX", type="system"),
    label("Receipts"),
    label("Travel"),
    label("?Travel"),
    label("?Ideas"),
    label("job-hunt"),
    label("?job-hunt"),
    label("priority:high"),
    label("priority:custom"),
    label("Zebra"),
    label("apple"),
]


@pytest.mark.parametrize(
    ("name", "kind", "expected"),
    [
        ("Receipts", "user", True),
        ("?Ideas", "user", True),
        ("priority:high", "user", False),
        ("Priority:High", "user", False),
        ("priority:anything", "user", False),
        ("?priority:high", "user", False),
        ("INBOX", "system", False),
        ("Receipts", "system", False),
    ],
)
def test_is_groupable(name: str, kind: str, expected: bool) -> None:
    assert is_groupable(label(name, type=kind), SETTINGS) is expected


def test_is_groupable_uses_custom_exclusions() -> None:
    settings = GroupingSettings(non_group_prefixes=("tag/",), non_group_names=("Misc",))
    assert not is_groupable(label("tag/x"), settings)
    assert not is_groupable(label("misc"), settings)
    assert is_groupable(label("priority:high"), settings)


@pytest.mark.parametrize(
    ("name", "expected"),
    [
        ("Receipts", (False, "Receipts", True)),
        ("?Ideas", (True, "Ideas", True)),
        ("?", (False, "?", True)),
        ("priority:high", (False, "priority:high", False)),
    ],
)
def test_to_label_view(name: str, expected: tuple[bool, str, bool]) -> None:
    assert to_label_view(label(name), SETTINGS) == expected


def _keys(
    headers: list[ThreadHeader],
    labels: list[GmailLabel] = LABELS,
    settings: GroupingSettings = SETTINGS,
) -> list[tuple[str, str, list[str]]]:
    return [(s.title, s.kind, list(s.thread_ids)) for s in build_sections(headers, labels, settings, [])]


def test_uncategorized_is_first_and_present_when_empty() -> None:
    sections = build_sections([], LABELS, SETTINGS, [])
    assert [(s.key, s.kind, s.thread_ids) for s in sections] == [("uncategorized", "uncategorized", ())]


def test_empty_label_groups_are_hidden() -> None:
    result = _keys([header("t1", {"L_Receipts"})])
    assert [title for title, _, _ in result] == ["Uncategorized", "Receipts"]


def test_priority_only_thread_is_uncategorized() -> None:
    result = _keys([header("t1", {"L_priority:high", "INBOX"})])
    assert result[0] == ("Uncategorized", "uncategorized", ["t1"])
    assert len(result) == 1


def test_unknown_label_ids_do_not_group() -> None:
    assert _keys([header("t1", {"Label_999"})])[0][2] == ["t1"]


def test_base_then_ai_then_alphabetical_ignoring_case() -> None:
    headers = [
        header(f"t{i}", {lid}) for i, lid in enumerate(["L_Zebra", "L_apple", "L_?Travel", "L_Travel", "L_Receipts"])
    ]
    titles = [title for title, _, _ in _keys(headers)]
    assert titles == ["Uncategorized", "apple", "Receipts", "Travel", "?Travel", "Zebra"]


def test_saved_order_comes_first_then_the_rest_by_name() -> None:
    settings = GroupingSettings(label_order=("Zebra", "travel"))
    headers = [header(f"t{i}", {lid}) for i, lid in enumerate(["L_apple", "L_Travel", "L_Zebra", "L_?Travel"])]
    titles = [title for title, _, _ in _keys(headers, settings=settings)]
    assert titles == ["Uncategorized", "Zebra", "Travel", "?Travel", "apple"]


def test_ai_label_without_base_label_takes_its_base_place() -> None:
    labels = [label("Beta"), label("?Alpha"), label("Gamma")]
    headers = [header("a", {"L_Beta"}), header("b", {"L_?Alpha"}), header("c", {"L_Gamma"})]
    assert [t for t, _, _ in _keys(headers, labels)] == ["Uncategorized", "?Alpha", "Beta", "Gamma"]


def test_ai_section_shows_even_when_base_has_no_inbox_threads() -> None:
    result = _keys([header("t1", {"L_?Travel"})])
    assert [(t, k) for t, k, _ in result] == [("Uncategorized", "uncategorized"), ("?Travel", "ai")]


def test_ai_base_matching_ignores_case() -> None:
    labels = [label("job-hunt"), label("?Job-Hunt")]
    headers = [header("a", {"L_job-hunt"}), header("b", {"L_?Job-Hunt"})]
    assert [k for _, k, _ in _keys(headers, labels)] == ["uncategorized", "base", "ai"]


def test_thread_in_several_groups_appears_in_each() -> None:
    result = _keys([header("t1", {"L_Receipts", "L_Travel", "L_priority:high"})])
    assert result == [("Uncategorized", "uncategorized", []), ("Receipts", "base", ["t1"]), ("Travel", "base", ["t1"])]


def test_threads_are_newest_first_with_stable_ties() -> None:
    headers = [
        header("old", {"L_Receipts"}, minutes=1),
        header("new", {"L_Receipts"}, minutes=9),
        header("b", {"L_Receipts"}, minutes=5),
        header("a", {"L_Receipts"}, minutes=5),
    ]
    assert _keys(headers)[1][2] == ["new", "a", "b", "old"]


def test_section_fields() -> None:
    sections = {s.title: s for s in build_sections([header("t1", {"L_?Travel"})], LABELS, SETTINGS, [])}
    ai = sections["?Travel"]
    assert (ai.key, ai.label_id, ai.base_name, ai.kind) == ("L_?Travel", "L_?Travel", "Travel", "ai")
    assert sections["Uncategorized"].label_id is None and sections["Uncategorized"].base_name is None


def test_removing_the_last_label_moves_thread_to_uncategorized() -> None:
    before = _keys([header("t1", {"L_Receipts"})])
    after = _keys([header("t1", set())])
    assert before[0][2] == [] and after[0][2] == ["t1"]


def test_action_ids_are_filled_in() -> None:
    actions = seeded_actions()
    by_key = {a.key: a for a in actions}
    sections = {
        s.title: s for s in build_sections([header("t1", {"L_job-hunt", "L_?Ideas"})], LABELS, SETTINGS, actions)
    }
    assert sections["Uncategorized"].action_ids[0] == by_key["classify"].id
    assert sections["job-hunt"].action_ids[0] == by_key["apply"].id
    assert sections["?Ideas"].action_ids[0] == by_key["confirm"].id


def test_chips_are_non_group_user_labels() -> None:
    h = header("t1", {"L_Receipts", "L_priority:high", "L_priority:custom", "INBOX"})
    assert chips_for(h, LABELS, SETTINGS) == ["priority:custom", "priority:high"]


@pytest.mark.parametrize(
    ("have", "target", "add", "remove"),
    [
        ({"L_Receipts", "INBOX"}, "L_Travel", ["L_Travel"], ["L_Receipts"]),
        ({"L_Receipts", "L_?Travel", "L_priority:high"}, "L_Travel", ["L_Travel"], ["L_?Travel", "L_Receipts"]),
        ({"L_Travel"}, "L_Travel", ["L_Travel"], []),
        (set(), "L_Travel", ["L_Travel"], []),
    ],
)
def test_move_labels(have: set[str], target: str, add: list[str], remove: list[str]) -> None:
    assert move_labels(header("t1", have), target, LABELS, SETTINGS) == (add, remove)


def test_move_to_uncategorized_removes_every_group_label_and_keeps_priority() -> None:
    have = {"L_Receipts", "L_?Travel", "L_priority:high", "INBOX"}
    assert move_labels(header("t1", have), None, LABELS, SETTINGS) == ([], ["L_?Travel", "L_Receipts"])
    assert move_labels(header("t1", {"L_priority:high"}), None, LABELS, SETTINGS) == ([], [])
