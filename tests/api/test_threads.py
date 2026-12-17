"""Change routes: labels, move, confirm, archive, trash, and the open thread."""

from __future__ import annotations

from typing import Any

from app.gmail.base import INBOX, TRASH, GmailThread, GmailUnavailable
from app.gmail.errors import ChangedButUnread
from app.gmail.fixtures import THREAD_IDS
from tests.conftest import Wb, patch

T = THREAD_IDS


def labels_of(wb: Wb, thread_id: str) -> set[str]:
    assert wb.gmail is not None
    return {lb for m in wb.gmail._threads[thread_id] for lb in m.label_ids}


def names_of(wb: Wb, thread_id: str) -> set[str]:
    assert wb.gmail is not None
    by_id = {lb.id: lb.name for lb in wb.gmail._labels}
    return {by_id[i] for i in labels_of(wb, thread_id)}


def result(body: dict[str, Any], thread_id: str) -> dict[str, Any]:
    found: dict[str, Any] = next(r for r in body["results"] if r["thread_id"] == thread_id)
    return found


def section(inbox_patch: dict[str, Any], key: str) -> dict[str, Any]:
    found: dict[str, Any] = next(s for s in inbox_patch["sections"] if s["key"] == key)
    return found


# ---------------------------------------------------------------- open a thread


async def test_open_thread_messages_defaults_and_quoted(wb: Wb) -> None:
    body = (await wb.get(f"/api/threads/{T['quoted_history']}")).json()
    assert [m["from_owner"] for m in body["messages"]] == [False, True]
    assert body["messages"][1]["quoted_text"]
    assert body["reply_defaults"]["subject"].startswith("Re: ")
    assert body["organize_stage"] == "run"


async def test_open_thread_reply_to_cc_postings_and_untrusted_text(wb: Wb) -> None:
    body = (await wb.get(f"/api/threads/{T['reply_to_and_cc']}")).json()
    assert body["reply_defaults"]["to"] == ["accounts@example.com"] or "accounts@example.com" in str(
        body["reply_defaults"]["to"]
    )
    postings = (await wb.get(f"/api/threads/{T['job_with_postings_reply']}")).json()["known_postings"]
    assert postings and postings[0]["number"] == 1
    assert (await wb.get(f"/api/threads/{T['news']}")).json()["known_postings"] is None
    injected = (await wb.get(f"/api/threads/{T['injection']}")).json()
    assert (
        "ignore your previous instructions" in injected["messages"][0]["text"]
    )  # shown as plain text, nothing acts on it
    assert (await wb.get(f"/api/threads/{T['organized_copy']}")).json()["organize_stage"] == "copy"
    long = (await wb.get(f"/api/threads/{T['long']}")).json()
    assert len(long["messages"]) == 30
    assert [m["date"] for m in long["messages"]] == sorted(m["date"] for m in long["messages"])


async def test_open_unknown_thread_is_404_and_gmail_error_is_502(wb: Wb) -> None:
    assert (await wb.get("/api/threads/nope")).status_code == 404
    assert wb.gmail is not None
    wb.gmail.fail_next("get_thread", "unavailable")
    r = await wb.get(f"/api/threads/{T['news']}")
    assert (r.status_code, r.json()["error"]["code"]) == (502, "gmail_unavailable")


# ---------------------------------------------------------------- labels


async def test_add_and_remove_labels(wb: Wb) -> None:
    r = await wb.post(
        "/api/threads/labels", {"thread_ids": [T["uncategorized_plain"]], "add": [wb.lid("finance")], "remove": []}
    )
    assert r.status_code == 200, r.text
    body = r.json()
    one = result(body, T["uncategorized_plain"])
    assert one["status"] == "ok" and wb.lid("finance") in one["thread"]["label_ids"]
    assert T["uncategorized_plain"] in section(body["inbox_patch"], wb.lid("finance"))["thread_ids"]
    assert T["uncategorized_plain"] not in section(body["inbox_patch"], "uncategorized")["thread_ids"]
    assert "finance" in names_of(wb, T["uncategorized_plain"])


async def test_ai_labels_cannot_be_added_by_hand_but_can_be_removed(wb: Wb) -> None:
    r = await wb.post("/api/threads/labels", {"thread_ids": [T["news"]], "add": [wb.lid("?news")], "remove": []})
    assert (r.status_code, r.json()["error"]["code"]) == (422, "label_reserved")
    assert "?news" not in names_of(wb, T["news"])
    r = await wb.post("/api/threads/labels", {"thread_ids": [T["news_ai"]], "add": [], "remove": [wb.lid("?news")]})
    assert r.status_code == 200 and result(r.json(), T["news_ai"])["status"] == "ok"
    assert "?news" not in names_of(wb, T["news_ai"])


async def test_removing_the_last_label_moves_the_thread_to_uncategorized(wb: Wb) -> None:
    r = await wb.post("/api/threads/labels", {"thread_ids": [T["news"]], "add": [], "remove": [wb.lid("news")]})
    body = r.json()
    assert T["news"] in section(body["inbox_patch"], "uncategorized")["thread_ids"]
    assert wb.lid("news") not in [s["key"] for s in body["inbox_patch"]["sections"] if T["news"] in s["thread_ids"]]


async def test_label_request_validation(wb: Wb) -> None:
    base = {"thread_ids": [T["news"]]}
    for body in (
        {**base, "add": [], "remove": []},
        {**base, "add": [wb.lid("finance")], "remove": [wb.lid("finance")]},
        {**base, "add": ["Label_999"], "remove": []},
        {**base, "add": [INBOX], "remove": []},
        {**base, "add": [], "remove": ["TRASH"]},
    ):
        r = await wb.post("/api/threads/labels", body)
        assert (r.status_code, r.json()["error"]["code"]) == (422, "validation_error"), body


async def test_label_change_gmail_failure_keeps_the_row_and_reports_it(wb: Wb) -> None:
    assert wb.gmail is not None
    wb.gmail.fail_next("modify_thread", "unavailable")
    r = await wb.post("/api/threads/labels", {"thread_ids": [T["news"]], "add": [wb.lid("finance")], "remove": []})
    assert r.status_code == 200
    one = result(r.json(), T["news"])
    assert one["status"] == "failed" and one["error"] and "thread" not in one
    assert "finance" not in names_of(wb, T["news"])
    assert T["news"] in section(await wb.inbox(), wb.lid("news"))["thread_ids"]


async def test_bulk_partial_failure_lists_each_thread(wb: Wb) -> None:
    assert wb.gmail is not None
    wb.gmail.fail_next("modify_thread", "rate_limited")
    ids = [T["uncategorized_plain"], T["no_subject"], T["html_only"]]
    r = await wb.post("/api/threads/labels", {"thread_ids": ids, "add": [wb.lid("travel")], "remove": []})
    got = [result(r.json(), t)["status"] for t in ids]
    assert sorted(got) == ["failed", "ok", "ok"]
    for t, status in zip(ids, got, strict=True):
        assert ("travel" in names_of(wb, t)) == (status == "ok")


async def test_changed_but_unread_is_reported_as_changed(wb: Wb) -> None:
    gmail = wb.gmail
    assert gmail is not None
    original = gmail.modify_thread

    async def apply_then_fail(thread_id: str, add: list[str], remove: list[str]) -> GmailThread:
        await original(thread_id, add, remove)
        raise ChangedButUnread(thread_id, GmailUnavailable("read failed"))

    patch(gmail, "modify_thread", apply_then_fail)
    r = await wb.post("/api/threads/labels", {"thread_ids": [T["news"]], "add": [wb.lid("travel")], "remove": []})
    one = result(r.json(), T["news"])
    assert one["status"] == "ok" and "error" not in one
    assert one["thread"] is not None and wb.lid("travel") in one["thread"]["label_ids"]  # refreshed
    assert "travel" in names_of(wb, T["news"])


async def test_unexpected_gmail_error_is_502(wb: Wb) -> None:
    assert wb.gmail is not None
    wb.gmail.fail_next("list_labels", "unavailable")
    r = await wb.post("/api/threads/labels", {"thread_ids": [T["news"]], "add": [wb.lid("travel")], "remove": []})
    assert (r.status_code, r.json()["error"]["code"]) == (502, "gmail_unavailable")


# ---------------------------------------------------------------- move


async def test_move_replaces_groupable_labels_and_keeps_priority(wb: Wb) -> None:
    r = await wb.post("/api/threads/move", {"thread_ids": [T["label_and_priority"]], "label_id": wb.lid("finance")})
    one = result(r.json(), T["label_and_priority"])
    assert one["status"] == "ok"
    assert names_of(wb, T["label_and_priority"]) >= {"finance", "priority:very-high", INBOX}
    assert "receipts" not in names_of(wb, T["label_and_priority"])
    r = await wb.post(
        "/api/threads/move", {"thread_ids": [T["news_both"], T["two_base_labels"]], "label_id": wb.lid("travel")}
    )
    assert {result(r.json(), t)["status"] for t in (T["news_both"], T["two_base_labels"])} == {"ok"}
    assert {"news", "?news", "finance", "receipts"}.isdisjoint(
        names_of(wb, T["news_both"]) | names_of(wb, T["two_base_labels"])
    )


async def test_move_to_uncategorized_with_a_null_label_removes_group_labels_only(wb: Wb) -> None:
    r = await wb.post("/api/threads/move", {"thread_ids": [T["label_and_priority"]], "label_id": None})
    assert r.status_code == 200 and result(r.json(), T["label_and_priority"])["status"] == "ok"
    names = names_of(wb, T["label_and_priority"])
    assert "priority:very-high" in names and INBOX in names  # priority labels stay
    assert {"finance", "receipts", "news", "travel"}.isdisjoint(names)
    assert T["label_and_priority"] in section(r.json()["inbox_patch"], "uncategorized")["thread_ids"]
    missing = await wb.post("/api/threads/move", {"thread_ids": [T["news"]]})  # null is allowed, absent is not
    assert missing.status_code == 422


async def test_move_refuses_ai_priority_and_unknown_targets(wb: Wb) -> None:
    for label, code in (("?news", "label_reserved"), ("priority:high", "validation_error")):
        r = await wb.post("/api/threads/move", {"thread_ids": [T["news"]], "label_id": wb.lid(label)})
        assert (r.status_code, r.json()["error"]["code"]) == (422, code), label
    r = await wb.post("/api/threads/move", {"thread_ids": [T["news"]], "label_id": "Label_999"})
    assert r.status_code == 422


async def test_move_unknown_thread_fails_for_that_thread_only(wb: Wb) -> None:
    r = await wb.post("/api/threads/move", {"thread_ids": ["nope", T["news"]], "label_id": wb.lid("finance")})
    assert result(r.json(), "nope")["status"] == "failed" and result(r.json(), T["news"])["status"] == "ok"


# ---------------------------------------------------------------- confirm


async def confirm(wb: Wb, *pairs: tuple[str, str], key: str | None = None) -> dict[str, Any]:
    r = await wb.post(
        "/api/threads/confirm", {"items": [{"thread_id": t, "ai_label_id": wb.lid(ai)} for t, ai in pairs]}, key=key
    )
    assert r.status_code == 200, r.text
    body: dict[str, Any] = r.json()
    return body


async def test_confirm_moves_the_row_with_one_gmail_call(wb: Wb) -> None:
    assert wb.gmail is not None
    before = len(wb.gmail.calls())
    body = await confirm(wb, (T["news_ai"], "?news"))
    assert result(body, T["news_ai"])["status"] == "ok"
    assert [c for c in wb.gmail.calls()[before:] if c == "modify_thread"] == ["modify_thread"]
    assert names_of(wb, T["news_ai"]) >= {"news"} and "?news" not in names_of(wb, T["news_ai"])
    patch = body["inbox_patch"]
    assert T["news_ai"] in section(patch, wb.lid("news"))["thread_ids"]
    assert wb.lid("?news") not in [s["key"] for s in patch["sections"] if T["news_ai"] in s["thread_ids"]]


async def test_confirm_only_its_own_section(wb: Wb) -> None:
    await confirm(wb, (T["two_ai"], "?news"))
    assert names_of(wb, T["two_ai"]) >= {"news", "?job-hunt"} and "?news" not in names_of(wb, T["two_ai"])


async def test_confirm_double_submit_and_repeat(wb: Wb) -> None:
    key = "22222222-2222-4222-8222-222222222222"
    first = await confirm(wb, (T["news_ai"], "?news"), key=key)
    modifies = wb.gmail.calls().count("modify_thread") if wb.gmail else 0
    again = await confirm(wb, (T["news_ai"], "?news"), key=key)
    assert again == first
    assert wb.gmail is not None and wb.gmail.calls().count("modify_thread") == modifies  # nothing ran twice
    third = await confirm(wb, (T["news_ai"], "?news"))  # a new click on a thread that is already confirmed
    assert result(third, T["news_ai"])["status"] == "already_confirmed"
    assert wb.gmail.calls().count("modify_thread") == modifies


async def test_confirm_changed_meanwhile_and_deleted_ai_label(wb: Wb) -> None:
    await wb.post("/api/threads/labels", {"thread_ids": [T["news_ai"]], "add": [], "remove": [wb.lid("?news")]})
    body = await confirm(wb, (T["news_ai"], "?news"))
    assert result(body, T["news_ai"])["status"] == "not_applicable"
    assert "news" not in names_of(wb, T["news_ai"])  # nothing was added
    assert (await wb.send("DELETE", f"/api/labels/{wb.lid('?travel')}")).status_code == 204
    body = await confirm(wb, (T["ai_base_empty"], "?travel"))
    assert result(body, T["ai_base_empty"])["status"] == "not_applicable"


async def test_confirm_creates_the_base_label_once_even_in_bulk(wb: Wb) -> None:
    assert wb.gmail is not None
    wb.gmail.add_message("extra1", from_owner=False, text="x", subject="Extra 1", label_names=["?newsletters"])
    wb.gmail.add_message("extra2", from_owner=False, text="y", subject="Extra 2", label_names=["?newsletters"])
    before = wb.gmail.calls().count("create_label")
    body = await confirm(wb, (T["ai_orphan"], "?newsletters"), ("extra1", "?newsletters"), ("extra2", "?newsletters"))
    assert [result(body, t)["status"] for t in (T["ai_orphan"], "extra1", "extra2")] == ["ok"] * 3
    assert wb.gmail.calls().count("create_label") - before == 1
    for t in (T["ai_orphan"], "extra1", "extra2"):
        assert "newsletters" in names_of(wb, t) and "?newsletters" not in names_of(wb, t)
    assert [lb.name for lb in wb.gmail._labels].count("newsletters") == 1
    assert "newsletters" in [lb["name"] for lb in body["inbox_patch"]["labels"]]  # a new label reaches the client


async def test_confirm_base_label_created_by_someone_else_meanwhile(wb: Wb) -> None:
    assert wb.gmail is not None
    wb.gmail.fail_next("create_label", "label_exists")
    wb.gmail._new_user_label("newsletters")  # the race: Gmail has it now
    body = await confirm(wb, (T["ai_orphan"], "?newsletters"))
    assert result(body, T["ai_orphan"])["status"] == "ok"
    assert [lb.name for lb in wb.gmail._labels].count("newsletters") == 1


async def test_confirm_bulk_partial_failure_and_gmail_failure(wb: Wb) -> None:
    assert wb.gmail is not None
    wb.gmail.fail_next("modify_thread", "unavailable")
    body = await confirm(wb, (T["news_ai"], "?news"), (T["two_ai"], "?news"))
    statuses = sorted(result(body, t)["status"] for t in (T["news_ai"], T["two_ai"]))
    assert statuses == ["failed", "ok"]
    failed = next(t for t in (T["news_ai"], T["two_ai"]) if result(body, t)["status"] == "failed")
    assert "?news" in names_of(wb, failed)  # nothing changed for the failed one


async def test_confirm_refuses_a_non_ai_label_per_pair(wb: Wb) -> None:
    body = await confirm(wb, (T["news"], "news"))
    assert result(body, T["news"])["status"] == "failed"


# ---------------------------------------------------------------- archive and trash


async def test_archive_removes_from_inbox(wb: Wb) -> None:
    r = await wb.post("/api/threads/archive", {"thread_ids": [T["news"], T["news_ai"]]})
    body = r.json()
    assert {result(body, t)["status"] for t in (T["news"], T["news_ai"])} == {"ok"}
    assert set(body["inbox_patch"]["removed_thread_ids"]) == {T["news"], T["news_ai"]}
    assert INBOX not in labels_of(wb, T["news"])
    assert T["news"] not in (await wb.inbox())["threads"]


async def test_archive_failure_leaves_the_thread(wb: Wb) -> None:
    assert wb.gmail is not None
    wb.gmail.fail_next("modify_thread", "unavailable")
    r = await wb.post("/api/threads/archive", {"thread_ids": [T["news"]]})
    assert result(r.json(), T["news"])["status"] == "failed" and r.json()["inbox_patch"]["removed_thread_ids"] == []
    assert INBOX in labels_of(wb, T["news"])


async def test_trash_moves_to_trash_and_never_deletes(wb: Wb) -> None:
    r = await wb.post("/api/threads/trash", {"thread_ids": [T["news"]]})
    assert result(r.json(), T["news"])["status"] == "ok" and T["news"] in r.json()["inbox_patch"]["removed_thread_ids"]
    assert TRASH in labels_of(wb, T["news"]) and INBOX not in labels_of(wb, T["news"])
    assert wb.gmail is not None and T["news"] in wb.gmail._threads


async def test_trash_failure_and_partial(wb: Wb) -> None:
    assert wb.gmail is not None
    wb.gmail.fail_next("trash_thread", "unavailable")
    r = await wb.post("/api/threads/trash", {"thread_ids": [T["news"], T["news_ai"]]})
    assert sorted(result(r.json(), t)["status"] for t in (T["news"], T["news_ai"])) == ["failed", "ok"]
    assert len(r.json()["inbox_patch"]["removed_thread_ids"]) == 1
