"""``FakeGmail`` behaviour beyond the shared contract: the test controls and edge cases."""

from __future__ import annotations

import pytest

from app.gmail.base import (
    INBOX,
    SENT,
    GmailAuthError,
    GmailFailure,
    GmailNotFound,
    GmailOp,
    GmailRateLimited,
    GmailUnavailable,
    HistoryExpired,
    LabelExists,
)
from app.gmail.fake import FakeGmail
from app.gmail.fixtures import FIXTURE_NOW, OWNER_ADDRESS, THREAD_IDS, label_id
from tests.gmail.conftest import fixed_clock


def test_implements_the_protocols() -> None:
    from app.gmail.base import FakeGmailControls, GmailClient

    fake = FakeGmail(clock=fixed_clock)
    assert isinstance(fake, GmailClient) and isinstance(fake, FakeGmailControls)


@pytest.mark.parametrize(
    ("kind", "exc"),
    [
        ("auth", GmailAuthError),
        ("rate_limited", GmailRateLimited),
        ("not_found", GmailNotFound),
        ("unavailable", GmailUnavailable),
        ("label_exists", LabelExists),
        ("history_expired", HistoryExpired),
    ],
)
async def test_fail_next_raises_once_then_recovers(kind: GmailFailure, exc: type[Exception]) -> None:
    fake = FakeGmail(clock=fixed_clock)
    fake.fail_next("profile", kind)
    with pytest.raises(exc):
        await fake.profile()
    assert (await fake.profile()).address == OWNER_ADDRESS


async def test_fail_next_targets_one_operation() -> None:
    fake = FakeGmail(clock=fixed_clock)
    ops: list[GmailOp] = ["list_labels", "get_thread"]
    fake.fail_next("get_thread", "unavailable")
    assert await fake.list_labels()
    assert ops[0] == "list_labels"
    with pytest.raises(GmailUnavailable):
        await fake.get_thread(THREAD_IDS["news"], full=False)


async def test_reset_restores_fixtures_clears_failures_but_history_keeps_growing() -> None:
    fake = FakeGmail(clock=fixed_clock)
    before = (await fake.profile()).history_id
    await fake.trash_thread(THREAD_IDS["news"])
    fake.fail_next("profile", "auth")
    fake.reset()
    after = (await fake.profile()).history_id  # no failure left
    assert int(after) > int(before)
    assert INBOX in (await fake.get_thread(THREAD_IDS["news"], full=False)).label_ids
    with pytest.raises(HistoryExpired):  # an ID from before the reset is too old
        await fake.history_since(before)


async def test_add_message_creates_a_thread_in_the_inbox_with_label_names() -> None:
    fake = FakeGmail(clock=fixed_clock)
    msg = fake.add_message("t-new", from_owner=False, text="hello", subject="Brand new", label_names=["news", "fresh"])
    assert msg.plain is None
    t = await fake.get_thread("t-new", full=True)
    assert t.subject == "Brand new" and INBOX in t.label_ids
    labels = {x.name: x.id for x in await fake.list_labels()}
    assert {labels["news"], labels["fresh"]} <= t.label_ids  # unknown names became user labels
    assert t.last_message.plain == "hello" and t.last_message.date == fixed_clock()


async def test_add_message_to_an_existing_thread() -> None:
    fake = FakeGmail(clock=fixed_clock)
    tid = THREAD_IDS["archived"]
    fake.add_message(tid, from_owner=False, text="again")
    t = await fake.get_thread(tid, full=False)
    assert INBOX in t.label_ids  # new mail brings an archived thread back
    fake.add_message(tid, from_owner=True, text="my reply")
    t = await fake.get_thread(tid, full=False)
    assert t.last_message.sent_by_owner and SENT in t.label_ids
    assert t.last_message.references


async def test_drop_thread_vanishes_and_history_reports_it() -> None:
    fake = FakeGmail(clock=fixed_clock)
    start = (await fake.profile()).history_id
    fake.drop_thread(THREAD_IDS["news"])
    with pytest.raises(GmailNotFound):
        await fake.get_thread(THREAD_IDS["news"], full=False)
    assert (await fake.history_since(start)).deleted_thread_ids == (THREAD_IDS["news"],)
    with pytest.raises(GmailNotFound):
        fake.drop_thread(THREAD_IDS["news"])


async def test_system_labels_cannot_be_renamed_or_deleted() -> None:
    from app.gmail.base import GmailError

    fake = FakeGmail(clock=fixed_clock)
    with pytest.raises(GmailError):
        await fake.delete_label(INBOX)
    with pytest.raises(GmailError):
        await fake.rename_label(INBOX, "x")


async def test_dates_come_from_the_injected_clock_and_fixtures_use_fixed_dates() -> None:
    fake = FakeGmail(clock=fixed_clock)
    sent = await fake.send(b"From: a@example.com\r\nTo: b@example.com\r\nSubject: s\r\n\r\nbody\r\n", None)
    assert sent.date == fixed_clock()
    assert (await fake.get_thread(THREAD_IDS["news"], full=False)).last_message.date < FIXTURE_NOW


async def test_label_ids_in_fixture_are_stable() -> None:
    fake = FakeGmail(clock=fixed_clock)
    assert label_id("news") in {x.id for x in await fake.list_labels()}


async def test_snippet_is_whitespace_collapsed_and_about_200_characters() -> None:
    fake = FakeGmail(clock=fixed_clock)
    fake.add_message("t-long", from_owner=False, text="Hello\n\n   there " + "word " * 100)
    for full in (False, True):
        last = (await fake.get_thread("t-long", full=full)).last_message
        assert last.snippet.startswith("Hello there word") and len(last.snippet) == 200 and "\n" not in last.snippet
    html_only = (await fake.get_thread(THREAD_IDS["html_only"], full=False)).last_message
    assert "<" not in html_only.snippet and html_only.snippet
    assert "snippet" not in repr(html_only)
