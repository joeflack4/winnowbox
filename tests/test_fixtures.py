import re
from datetime import UTC

from app.domain.models import GroupingSettings, header_from_thread
from app.gmail.base import INBOX, SENT, TRASH
from app.gmail.fixtures import (
    CASES,
    OWNER_ADDRESS,
    THREAD_IDS,
    fixture_labels,
    fixture_threads,
    label_id,
)

EMAIL = re.compile(r"[\w.+-]+@([\w.-]+)")


def test_shape() -> None:
    threads = fixture_threads()
    assert 25 <= len(threads) <= 32
    assert len({t.id for t in threads}) == len(threads)
    assert set(THREAD_IDS.values()) == {t.id for t in threads}
    assert all(t.messages for t in threads)
    for t in threads:
        assert all(m.date.tzinfo is UTC for m in t.messages)
        assert list(m.date for m in t.messages) == sorted(m.date for m in t.messages)


def test_only_example_com_addresses() -> None:
    text = repr(fixture_threads()) + repr(fixture_labels())
    domains = {m.group(1).lower() for m in EMAIL.finditer(text)}
    assert all(d == "example.com" or d.endswith(".example.com") for d in domains), domains


def test_labels_use_ids_not_names() -> None:
    labels = fixture_labels()
    users = [x for x in labels if x.type == "user"]
    assert all(x.id != x.name for x in users)
    assert all(x.id == x.name for x in labels if x.type == "system")
    assert len({x.id for x in labels}) == len(labels)


def test_cases_reference_real_threads() -> None:
    for case, keys in CASES.items():
        assert keys, case
        assert all(k in THREAD_IDS for k in keys), case


def test_inbox_and_system_labels() -> None:
    by_key = {k: next(t for t in fixture_threads() if t.id == v) for k, v in THREAD_IDS.items()}
    assert INBOX in by_key["news"].label_ids
    assert INBOX not in by_key["archived"].label_ids
    assert TRASH in by_key["trashed"].label_ids and INBOX not in by_key["trashed"].label_ids
    assert by_key["done"].last_message.sent_by_owner
    assert SENT in by_key["done"].label_ids
    assert len(by_key["long"].messages) == 30
    assert by_key["html_only"].last_message.plain is None and by_key["html_only"].last_message.html
    assert by_key["no_subject"].subject == ""
    assert by_key["two_ai"].label_ids >= {label_id("?news"), label_id("?job-hunt")}
    assert {label_id("news"), label_id("?news")} <= by_key["news_both"].label_ids
    assert by_key["priority_only"].label_ids - {INBOX} == {label_id("priority:high")}
    assert by_key["reply_to_and_cc"].last_message.reply_to and by_key["reply_to_and_cc"].last_message.cc
    assert by_key["organized_copy"].last_message.plain.startswith("Organized hierarchy:")  # type: ignore[union-attr]
    assert not by_key["organized_then_newer"].last_message.sent_by_owner


def test_header_from_thread_roundtrip() -> None:
    t = fixture_threads()[0]
    h = header_from_thread(t)
    assert h.id == t.id and h.label_ids == t.label_ids and not h.last_from_owner
    assert OWNER_ADDRESS.endswith("@example.com")
    assert GroupingSettings().ai_prefix == "?"
