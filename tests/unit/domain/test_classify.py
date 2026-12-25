"""Classification rules (guide sections 10.3 and 16.1)."""

from __future__ import annotations

import pytest

from app.domain.classify import (
    chunk_threads,
    classify_label_names,
    is_done_text,
    partition_for_classify,
    render_rules_text,
    validate_classify_result,
)
from app.domain.models import Category, ClassificationRules, ClassifyItem, ClassifyValidation, GroupingSettings
from tests.unit.domain.factories import SETTINGS, label, message, thread

QUOTE = "\n\nOn Mon, Jan 5, 2026 at 3:04 PM Ada <ada@example.com> wrote:\n> hello there"


@pytest.mark.parametrize(
    ("body", "expected"),
    [
        ("done", True),
        ("Done", True),
        ("DONE", True),
        ("dOnE", True),
        ("  done  ", True),
        ("\n\ndone\n\n", True),
        ("done" + QUOTE, True),
        ("Done\n\n-- \nJoe Example", True),
        ("done\n\nSent from my iPhone", True),
        ("done" + QUOTE + "\n> done", True),
        ("done\xa0", True),
        ("done.", False),
        ("done!", False),
        ("all done", False),
        ("Done, thanks", False),
        ("done done", False),
        ("not done", False),
        ("do ne", False),
        ("donee", False),
        ("", False),
        ("   \n  ", False),
        ("> done", False),
        ("-- \ndone", False),
        (QUOTE.strip(), False),
        ("done\nok", False),
        ("d\u200bone", True),  # zero-width characters are removed from text, so this is still "done"
        ("дone", False),  # Cyrillic look-alike
    ],
)
def test_is_done_text(body: str, expected: bool) -> None:
    assert is_done_text(body) is expected


def test_partition_archives_a_newest_done_from_anyone_when_enabled() -> None:
    threads = [
        thread(message(id="a", plain="done", owner=True), thread_id="own_done"),
        thread(message(id="b", plain="done", owner=False), thread_id="others_done"),
        thread(message(id="c", plain="done.", owner=True), thread_id="own_dot"),
        thread(message(id="d", plain="all done", owner=True), thread_id="own_all"),
        thread(
            message(id="e", plain="hello"),
            message(id="f", plain="Done\n-- \nJoe" + QUOTE, owner=True),
            thread_id="own_done_sig",
        ),
        thread(
            message(id="g", plain="done", owner=True),
            message(id="h", plain="what?", owner=False),
            thread_id="newer_reply",
        ),
        thread(message(id="i", plain=None, html="<p>DONE</p>", owner=True), thread_id="html_done"),
        thread(thread_id="empty"),
    ]
    part = partition_for_classify(threads, archive_done=True)
    assert part.to_archive == ("own_done", "others_done", "own_done_sig", "html_done")
    assert part.to_classify == ("own_dot", "own_all", "newer_reply")
    off = partition_for_classify(threads, archive_done=False)
    assert off.to_archive == () and len(off.to_classify) == 7


def test_done_from_someone_else_archives_too_but_only_when_exact() -> None:
    done = thread(message(plain="DONE", from_="Eve <eve@example.com>", owner=False))
    assert partition_for_classify([done], archive_done=True).to_archive == ("t1",)
    near = thread(message(plain="done.", from_="Eve <eve@example.com>", owner=False))
    assert partition_for_classify([near], archive_done=True).to_classify == ("t1",)


@pytest.mark.parametrize(
    ("count", "size", "sizes"),
    [(0, 50, []), (1, 50, [1]), (50, 50, [50]), (51, 50, [50, 1]), (120, 50, [50, 50, 20]), (5, 2, [2, 2, 1])],
)
def test_chunk_threads(count: int, size: int, sizes: list[int]) -> None:
    ids = [f"t{i}" for i in range(count)]
    chunks = chunk_threads(ids, size)
    assert [len(c) for c in chunks] == sizes
    assert [i for c in chunks for i in c] == ids


def test_chunk_threads_default_is_50_and_drops_repeats() -> None:
    assert [len(c) for c in chunk_threads([f"t{i}" for i in range(101)])] == [50, 50, 1]
    assert chunk_threads(["a", "b", "a"]) == [["a", "b"]]
    with pytest.raises(ValueError, match="size"):
        chunk_threads(["a"], 0)


LABELS = [
    label("INBOX", id="INBOX", type="system"),
    label("Receipts"),
    label("Travel"),
    label("?Travel"),
    label("?Ideas"),
    label("priority:high"),
]


def item(thread_id: str, name: str) -> ClassifyItem:
    return ClassifyItem(thread_id=thread_id, label=name, reason="r")


def validate(
    items: list[ClassifyItem],
    *,
    new: bool = False,
    threads: tuple[str, ...] = ("t1", "t2", "t3"),
    settings: GroupingSettings = SETTINGS,
) -> ClassifyValidation:
    return validate_classify_result(items, thread_ids=threads, labels=LABELS, settings=settings, allow_new_labels=new)


def test_valid_items_are_accepted_with_stored_spelling() -> None:
    result = validate([item("t1", "receipts"), item("t2", "  TRAVEL ")])
    assert result.accepted == (("t1", "Receipts"), ("t2", "Travel"))
    assert result.rejected == () and result.create_base == ()


@pytest.mark.parametrize(
    ("items", "reason"),
    [
        ([item("zz", "Receipts")], "unknown_thread"),
        ([item("t1", "Nope")], "unknown_label"),
        ([item("t1", "Ideas")], "unknown_label"),  # only the AI label exists
        ([item("t1", "?Travel")], "unknown_label"),
        ([item("t1", "priority:high")], "unknown_label"),
        ([item("t1", "INBOX")], "unknown_label"),
        ([item("t1", "")], "invalid_label"),
        ([item("t1", "   ")], "invalid_label"),
    ],
)
def test_rejected_items(items: list[ClassifyItem], reason: str) -> None:
    result = validate(items)
    assert result.accepted == () and result.rejected == ((items[0].thread_id, reason),)


def test_duplicate_thread_keeps_the_first_item() -> None:
    result = validate([item("t1", "Receipts"), item("t1", "Travel"), item("t2", "Travel")])
    assert result.accepted == (("t1", "Receipts"), ("t2", "Travel"))
    assert result.rejected == (("t1", "duplicate"),)


def test_a_rejected_first_item_does_not_block_a_later_valid_one() -> None:
    result = validate([item("t1", "Nope"), item("t1", "Receipts")])
    assert result.accepted == (("t1", "Receipts"),) and result.rejected == (("t1", "unknown_label"),)


def test_new_labels_only_when_allowed() -> None:
    items = [item("t1", "Taxes"), item("t2", "taxes"), item("t3", "Receipts")]
    off = validate(items)
    assert off.accepted == (("t3", "Receipts"),) and len(off.rejected) == 2 and off.create_base == ()
    on = validate(items, new=True)
    assert on.accepted == (("t1", "Taxes"), ("t2", "Taxes"), ("t3", "Receipts"))
    assert on.create_base == ("Taxes",) and on.rejected == ()


@pytest.mark.parametrize(
    "name",
    ["?Taxes", "priority:urgent", "Priority:x", "x" * 101, "bad\nname", "inbox", "Trash", "tab\there"],
)
def test_bad_new_label_names_are_refused_even_when_allowed(name: str) -> None:
    labels = [*LABELS, label("TRASH", id="TRASH", type="system")]
    result = validate_classify_result(
        [item("t1", name)], thread_ids=["t1"], labels=labels, settings=SETTINGS, allow_new_labels=True
    )
    assert result.accepted == () and result.rejected == (("t1", "invalid_label"),)


def test_validation_does_not_touch_the_input() -> None:
    items = [item("t1", "Receipts")]
    validate(items)
    assert items == [item("t1", "Receipts")]


def test_render_rules_text() -> None:
    rules = ClassificationRules(
        version=3,
        skill_synced_version=1,
        general="Be strict.",
        categories=(
            Category(
                label="Receipts", description="Order mail", keywords=("invoice", "order"), examples=("Your order",)
            ),
            Category(label="Travel"),
        ),
    )
    text = render_rules_text(rules)
    assert "Be strict." in text
    assert "- Receipts: Order mail" in text and "Keywords: invoice, order" in text and "Example: Your order" in text
    assert "- Travel\n" in text
    assert "Use only the category labels above" in text
    assert render_rules_text(rules) == text  # deterministic
    on = render_rules_text(ClassificationRules(1, 1, "", (), allow_new_labels=True))
    assert "(none defined)" in on and "suggest a new" in on and "General instructions" not in on


def test_classify_label_names_are_the_groupable_base_labels_in_the_owners_order() -> None:
    labels = [
        label("news"),
        label("?news"),  # an AI label is never offered
        label("priority:high"),  # excluded by the settings' prefixes
        label("Travel"),
        label("receipts"),
        label("INBOX", type="system"),
    ]
    settings = GroupingSettings(label_order=("receipts",), non_group_prefixes=("priority:",), non_group_names=())
    assert classify_label_names(labels, settings) == ["receipts", "news", "Travel"]
    assert classify_label_names([], settings) == []


def test_rules_text_lists_every_label_even_when_the_owner_wrote_nothing() -> None:
    empty = ClassificationRules(1, 0, "", ())
    text = render_rules_text(empty, ["news", "Travel"])
    assert "(none defined)" not in text
    assert "- news\n- Travel\n" in text
    assert "judge it by its name" in text
    assert "Use only the category labels above" in text


def test_rules_text_mixes_written_details_with_bare_labels_and_drops_labels_that_are_gone() -> None:
    rules = ClassificationRules(
        2,
        0,
        "",
        (
            Category(label="news", description="Headlines", keywords=("press",), examples=("Morning brief",)),
            Category(label="deleted-label", description="Gone"),
        ),
    )
    text = render_rules_text(rules, ["Travel", "NEWS"])  # a saved category matches ignoring case
    assert (
        "- Travel\n" in text and "Headlines" in text and "Keywords: press" in text and "Example: Morning brief" in text
    )
    assert "deleted-label" not in text
    full = render_rules_text(ClassificationRules(1, 0, "", (Category(label="a", description="x"),)), ["a"])
    assert "judge it by its name" not in full  # every label has details: no hint needed
    assert "(none defined)" in render_rules_text(ClassificationRules(1, 0, "", ()), [])


def test_hierarchified_to_archive_is_excluded_by_default_and_skipped() -> None:
    from app.domain.classify import SKIP_CLASSIFY_LABELS

    assert "hierarchified-to-archive" in SKIP_CLASSIFY_LABELS
    labels = [label("news"), label("hierarchified-to-archive")]
    assert classify_label_names(labels, GroupingSettings()) == ["news"]


def test_the_ignored_label_is_never_a_label_to_classify_into() -> None:
    from app.domain.classify import SKIP_CLASSIFY_LABELS

    assert "ignored" in SKIP_CLASSIFY_LABELS
    # Even with every saved exclusion removed, and as an AI label.
    settings = GroupingSettings(non_group_names=(), non_group_prefixes=())
    assert classify_label_names([label("news"), label("Ignored"), label("?ignored")], settings) == ["news"]
