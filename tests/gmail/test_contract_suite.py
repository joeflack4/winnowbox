"""The shared Gmail contract suite (guide 14.1, 16.3).

Every test runs twice: against ``FakeGmail`` and against ``RealGmail`` talking HTTP to a
respx-served Gmail built on the same mailbox (``tests/gmail/gmail_server.py``).
"""

from __future__ import annotations

from email.message import EmailMessage

import pytest

from app.gmail.base import (
    INBOX,
    SENT,
    TRASH,
    GmailNotFound,
    HistoryExpired,
    LabelExists,
)
from app.gmail.fixtures import OWNER_ADDRESS, THREAD_IDS, label_id
from tests.gmail.conftest import World


def raw(
    *,
    to: str = "friend@example.com",
    subject: str = "Hello",
    body: str = "Hi there.",
    in_reply_to: str | None = None,
    references: str | None = None,
    cc: str | None = None,
) -> bytes:
    msg = EmailMessage()
    msg["From"] = f"Demo Owner <{OWNER_ADDRESS}>"
    msg["To"] = to
    if cc:
        msg["Cc"] = cc
    msg["Subject"] = subject
    msg["Message-ID"] = "<sent-1@mail.example.com>"
    if in_reply_to:
        msg["In-Reply-To"] = in_reply_to
    if references:
        msg["References"] = references
    msg.set_content(body)
    return msg.as_bytes()


# ---------------------------------------------------------------- profile and labels


async def test_profile(world: World) -> None:
    p = await world.client.profile()
    assert p.address == OWNER_ADDRESS
    assert p.history_id.isdigit()


async def test_list_labels_has_system_and_user_labels_with_distinct_ids(world: World) -> None:
    labels = await world.client.list_labels()
    by_id = {x.id: x for x in labels}
    assert by_id[INBOX].type == "system" and by_id[INBOX].name == INBOX
    news = by_id[label_id("news")]
    assert news.type == "user" and news.name == "news" and news.id != news.name


async def test_create_rename_delete_label(world: World) -> None:
    c = world.client
    made = await c.create_label("Projects/Beta")
    assert made.type == "user" and made.id != made.name
    assert made in await c.list_labels()
    renamed = await c.rename_label(made.id, "Projects/Gamma")
    assert (renamed.id, renamed.name) == (made.id, "Projects/Gamma")
    await c.delete_label(made.id)
    assert made.id not in {x.id for x in await c.list_labels()}


async def test_create_label_duplicate_ignores_case(world: World) -> None:
    with pytest.raises(LabelExists):
        await world.client.create_label("NEWS")


async def test_rename_to_a_taken_name_raises(world: World) -> None:
    with pytest.raises(LabelExists):
        await world.client.rename_label(label_id("receipts"), "Travel")


async def test_unknown_label_is_not_found(world: World) -> None:
    with pytest.raises(GmailNotFound):
        await world.client.delete_label("Label_999")
    with pytest.raises(GmailNotFound):
        await world.client.rename_label("Label_999", "x")


async def test_deleting_a_label_removes_it_from_threads(world: World) -> None:
    c = world.client
    before = await c.get_thread(THREAD_IDS["news"], full=False)
    assert label_id("news") in before.label_ids
    await c.delete_label(label_id("news"))
    assert label_id("news") not in (await c.get_thread(THREAD_IDS["news"], full=False)).label_ids


# ---------------------------------------------------------------- listing and reading


async def test_unlabelled_ids_have_no_user_label_and_leave_out_sent_and_trash(world: World) -> None:
    c = world.client
    users = {x.id for x in await c.list_labels() if x.type == "user"}
    inbox, everything = (
        await c.list_unlabelled_thread_ids("inbox", 3000),
        await c.list_unlabelled_thread_ids("all_mail", 3000),
    )
    assert inbox and set(inbox) <= set(everything) and THREAD_IDS["trashed"] not in everything
    for tid in inbox:
        thread = await c.get_thread(tid, full=False)
        assert INBOX in thread.label_ids and any(not users & set(m.label_ids) for m in thread.messages)
    assert THREAD_IDS["news"] not in everything
    assert await c.list_unlabelled_thread_ids("inbox", 2) == inbox[:2]


async def test_inbox_ids_newest_first_without_archived_or_trashed(world: World) -> None:
    ids = await world.client.list_inbox_thread_ids(300)
    assert len(ids) == len(set(ids)) >= 20
    assert THREAD_IDS["archived"] not in ids and THREAD_IDS["trashed"] not in ids
    dates = [(await world.client.get_thread(t, full=False)).last_message.date for t in ids]
    assert dates == sorted(dates, reverse=True)


async def test_inbox_limit_and_paging(world: World) -> None:
    c = world.client
    everything = await c.list_inbox_thread_ids(1000)
    assert await c.list_inbox_thread_ids(3) == everything[:3]
    assert await c.list_inbox_thread_ids(0) == []
    for i in range(30):  # more than one page of the test server
        world.mailbox.add_message(f"extra{i:02d}", from_owner=False, text="x")
    assert len(await c.list_inbox_thread_ids(1000)) == len(everything) + 30
    assert len(await c.list_inbox_thread_ids(25)) == 25


async def test_get_thread_headers_only(world: World) -> None:
    t = await world.client.get_thread(THREAD_IDS["done"], full=False)
    assert t.id == THREAD_IDS["done"] and t.history_id.isdigit()
    assert all(m.plain is None and m.html is None for m in t.messages)
    last = t.last_message
    assert last.sent_by_owner and SENT in t.label_ids
    assert last.date.tzinfo is not None
    assert last.rfc_message_id.startswith("<") and last.thread_id == t.id
    assert last.from_.endswith(f"<{OWNER_ADDRESS}>") or OWNER_ADDRESS in last.from_


async def test_get_thread_full_has_bodies_and_threading_headers(world: World) -> None:
    t = await world.client.get_thread(THREAD_IDS["long"], full=True)
    assert len(t.messages) == 30
    assert all(m.plain for m in t.messages)
    assert t.messages[1].references == t.messages[0].rfc_message_id
    assert [m.date for m in t.messages] == sorted(m.date for m in t.messages)


async def test_get_message_returns_one_message_with_its_body(world: World) -> None:
    thread = await world.client.get_thread(THREAD_IDS["done"], full=False)
    last = thread.last_message
    got = await world.client.get_message(last.id)
    assert got.id == last.id and got.thread_id == THREAD_IDS["done"]
    assert got.sent_by_owner and SENT in got.label_ids  # the SENT proof is on this exact message
    assert got.plain is not None and got.plain.strip() == "done"
    assert got.rfc_message_id == last.rfc_message_id and got.date == last.date


async def test_get_message_unknown_id_is_not_found(world: World) -> None:
    with pytest.raises(GmailNotFound):
        await world.client.get_message("no-such-message")


async def test_html_only_message_has_html_and_no_plain(world: World) -> None:
    last = (await world.client.get_thread(THREAD_IDS["html_only"], full=True)).last_message
    assert last.plain is None and last.html and "<p>" in last.html


async def test_thread_labels_are_the_union_of_message_labels(world: World) -> None:
    c = world.client
    world.mailbox.add_message(THREAD_IDS["news"], from_owner=False, text="more", label_names=["receipts"])
    t = await c.get_thread(THREAD_IDS["news"], full=False)
    assert {label_id("news"), label_id("receipts")} <= t.label_ids
    assert any(label_id("receipts") not in m.label_ids for m in t.messages)


async def test_unknown_thread_is_not_found(world: World) -> None:
    with pytest.raises(GmailNotFound):
        await world.client.get_thread("nope", full=False)
    with pytest.raises(GmailNotFound):
        await world.client.get_thread("nope", full=True)


async def test_no_subject_thread_reads(world: World) -> None:
    assert (await world.client.get_thread(THREAD_IDS["no_subject"], full=False)).subject == ""


# ---------------------------------------------------------------- modify and trash


async def test_modify_adds_and_removes_in_one_call(world: World) -> None:
    c = world.client
    tid = THREAD_IDS["news"]
    new = label_id("receipts")
    t = await c.modify_thread(tid, [new], [label_id("news"), INBOX])
    assert new in t.label_ids and label_id("news") not in t.label_ids and INBOX not in t.label_ids
    again = await c.get_thread(tid, full=False)
    assert again.label_ids == t.label_ids
    assert tid not in await c.list_inbox_thread_ids(1000)


async def test_modify_returns_headers_not_bodies(world: World) -> None:
    t = await world.client.modify_thread(THREAD_IDS["news"], [label_id("receipts")], [])
    assert t.messages and all(m.plain is None and m.html is None for m in t.messages)
    assert t.last_message.from_ and t.last_message.rfc_message_id and t.subject


async def test_modify_is_idempotent(world: World) -> None:
    c = world.client
    tid = THREAD_IDS["news"]
    first = await c.modify_thread(tid, [label_id("receipts")], [label_id("finance")])
    second = await c.modify_thread(tid, [label_id("receipts")], [label_id("finance")])
    assert first.label_ids == second.label_ids


async def test_modify_with_an_unknown_label_changes_nothing(world: World) -> None:
    c = world.client
    tid = THREAD_IDS["news"]
    before = (await c.get_thread(tid, full=False)).label_ids
    with pytest.raises(GmailNotFound):
        await c.modify_thread(tid, [label_id("receipts"), "Label_999"], [INBOX])
    assert (await c.get_thread(tid, full=False)).label_ids == before


async def test_modify_unknown_thread(world: World) -> None:
    with pytest.raises(GmailNotFound):
        await world.client.modify_thread("nope", [INBOX], [])


async def test_trash_leaves_inbox_and_keeps_the_thread(world: World) -> None:
    c = world.client
    tid = THREAD_IDS["news"]
    await c.trash_thread(tid)
    t = await c.get_thread(tid, full=False)
    assert TRASH in t.label_ids and INBOX not in t.label_ids
    assert tid not in await c.list_inbox_thread_ids(1000)


async def test_trash_unknown_thread(world: World) -> None:
    with pytest.raises(GmailNotFound):
        await world.client.trash_thread("nope")


# ---------------------------------------------------------------- send


async def test_send_into_a_thread_adds_a_sent_message_and_keeps_the_rest(world: World) -> None:
    c = world.client
    tid = THREAD_IDS["news"]
    before = await c.get_thread(tid, full=False)
    first = before.messages[0]
    sent = await c.send(
        raw(subject=f"Re: {first.subject}", in_reply_to=first.rfc_message_id, references=first.rfc_message_id), tid
    )
    assert sent.thread_id == tid and SENT in sent.label_ids and sent.sent_by_owner
    assert sent.plain is None and sent.html is None
    after = await c.get_thread(tid, full=True)
    assert len(after.messages) == len(before.messages) + 1
    last = after.last_message
    assert last.id == sent.id and last.sent_by_owner and last.plain and "Hi there." in last.plain
    assert last.references == first.rfc_message_id
    assert INBOX in after.label_ids  # the thread stays where it was
    assert SENT in after.label_ids


async def test_send_into_an_archived_thread_does_not_bring_it_back(world: World) -> None:
    c = world.client
    tid = THREAD_IDS["archived"]
    assert tid not in await c.list_inbox_thread_ids(1000)
    await c.send(raw(subject="Re: x"), tid)
    assert tid not in await c.list_inbox_thread_ids(1000)


async def test_self_addressed_message_lands_in_the_inbox(world: World) -> None:
    c = world.client
    sent = await c.send(raw(to=f"Demo Owner <{OWNER_ADDRESS}>", subject="Note to self"), None)
    assert SENT in sent.label_ids and INBOX in sent.label_ids
    assert sent.thread_id in await c.list_inbox_thread_ids(1000)


async def test_message_to_someone_else_without_thread_makes_a_new_sent_only_thread(world: World) -> None:
    c = world.client
    sent = await c.send(raw(), None)
    assert INBOX not in sent.label_ids
    t = await c.get_thread(sent.thread_id, full=False)
    assert len(t.messages) == 1 and t.subject == "Hello"
    assert sent.thread_id not in await c.list_inbox_thread_ids(1000)


async def test_self_reply_into_a_thread_lands_in_inbox_and_has_sent(world: World) -> None:
    c = world.client
    tid = THREAD_IDS["archived"]
    sent = await c.send(raw(to=OWNER_ADDRESS, subject="Re: x"), tid)
    assert {SENT, INBOX} <= set(sent.label_ids)
    assert tid in await c.list_inbox_thread_ids(1000)


async def test_send_keeps_non_ascii_text(world: World) -> None:
    c = world.client
    sent = await c.send(raw(subject="Café: señor", body="Grüße, 你好"), None)
    t = await c.get_thread(sent.thread_id, full=True)
    assert t.subject == "Café: señor"
    assert t.last_message.plain is not None and "Grüße, 你好" in t.last_message.plain


async def test_send_with_cc_and_unknown_thread(world: World) -> None:
    c = world.client
    sent = await c.send(raw(cc="Ben <ben@example.com>, ann@example.com"), None)
    assert len(sent.cc) == 2 and sent.to
    with pytest.raises(GmailNotFound):
        await c.send(raw(), "nope")


# ---------------------------------------------------------------- history


async def test_history_since_names_changed_threads_and_ids_grow(world: World) -> None:
    c = world.client
    start = (await c.profile()).history_id
    quiet = await c.history_since(start)
    assert quiet.changed_thread_ids == () and quiet.history_id == start
    await c.modify_thread(THREAD_IDS["news"], [label_id("receipts")], [])
    world.mailbox.add_message("brand-new", from_owner=False, text="hi")
    delta = await c.history_since(start)
    assert set(delta.changed_thread_ids) == {THREAD_IDS["news"], "brand-new"}
    assert int(delta.history_id) > int(start)
    assert (await c.profile()).history_id == delta.history_id
    assert (await c.history_since(delta.history_id)).changed_thread_ids == ()


async def test_history_since_after_trash_and_send(world: World) -> None:
    c = world.client
    start = (await c.profile()).history_id
    await c.trash_thread(THREAD_IDS["news"])
    sent = await c.send(raw(), None)
    delta = await c.history_since(start)
    assert {THREAD_IDS["news"], sent.thread_id} <= set(delta.changed_thread_ids)


async def test_expired_history_raises(world: World) -> None:
    c = world.client
    start = (await c.profile()).history_id
    await c.modify_thread(THREAD_IDS["news"], [label_id("receipts")], [])
    world.mailbox.expire_history()
    with pytest.raises(HistoryExpired):
        await c.history_since(start)
    # a fresh ID still works
    assert (await c.history_since((await c.profile()).history_id)).changed_thread_ids == ()


async def test_history_id_never_goes_down(world: World) -> None:
    c = world.client
    seen = [int((await c.profile()).history_id)]
    await c.modify_thread(THREAD_IDS["news"], [label_id("receipts")], [])
    seen.append(int((await c.profile()).history_id))
    await c.trash_thread(THREAD_IDS["news"])
    seen.append(int((await c.profile()).history_id))
    await c.create_label("zzz")
    world.mailbox.reset()
    seen.append(int((await c.profile()).history_id))
    assert seen == sorted(seen) and len(set(seen)) >= 3
