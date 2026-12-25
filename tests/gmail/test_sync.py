"""Inbox sync, the thread cache and snapshots (guide 5.5, 12, 16.2 'Sync')."""

from __future__ import annotations

import asyncio
from collections.abc import Callable
from dataclasses import replace
from datetime import timedelta
from types import SimpleNamespace
from typing import Any

import pytest
from psycopg import AsyncConnection

from app.domain.models import SyncOutcome, header_from_thread
from app.gmail.base import INBOX, GmailAuthError, GmailThread, GmailUnavailable
from app.gmail.fake import FakeGmail
from app.gmail.fixtures import THREAD_IDS, label_id
from app.gmail.sync import (
    BATCH_SIZE,
    mailbox_address,
    make_gmail_client,
    organized_marker,
    read_snapshot,
    refresh_threads,
    sync_inbox,
    write_through,
)
from tests.gmail.conftest import NOW, Ticker, fixed_clock

pytestmark = pytest.mark.db
Conn = AsyncConnection[Any]


@pytest.fixture
def fake() -> FakeGmail:
    return FakeGmail(clock=fixed_clock)


async def inbox_ids(fake: FakeGmail) -> list[str]:
    return await fake.list_inbox_thread_ids(1000)


async def run_chunk(conn: Conn, fake: FakeGmail, *, full: bool = False, batches: float = 2.5, **kw: Any) -> SyncOutcome:
    """One sync call that has time for about ``batches`` batches of ``BATCH_SIZE`` threads."""
    return await sync_inbox(
        conn, fake, full=full, mode="real", now=NOW, budget_seconds=batches, monotonic=Ticker(), **kw
    )


async def run_to_end(conn: Conn, fake: FakeGmail, *, full: bool, batches: float = 2.5) -> list[SyncOutcome]:
    outcomes = []
    for _ in range(100):
        outcomes.append(await run_chunk(conn, fake, full=full, batches=batches))
        if outcomes[-1].complete:
            return outcomes
    raise AssertionError("sync never completed")


async def assert_cache_matches_gmail(conn: Conn, fake: FakeGmail) -> None:
    snap = await read_snapshot(conn, None, mode="real", now=NOW)
    expected = {}
    for tid in await inbox_ids(fake):
        thread = await fake.get_thread(tid, full=False)
        expected[tid] = header_from_thread(thread, marker=organized_marker(thread))
    assert {h.id: h for h in snap.headers} == expected
    assert sorted(x.id for x in snap.labels) == sorted(x.id for x in await fake.list_labels())


async def state(conn: Conn) -> dict[str, Any]:
    cur = await conn.execute("select * from sync_state")
    row = await cur.fetchone()
    await conn.commit()
    assert row is not None
    return dict(row)


# ---------------------------------------------------------------- full sync


async def test_snapshot_before_any_sync_is_empty_and_incomplete(db: Conn) -> None:
    snap = await read_snapshot(db, None, mode="real", now=NOW)
    assert snap.headers == () and snap.labels == () and snap.synced_at is None and snap.complete is False


async def test_full_sync_runs_in_chunks_with_progress_and_ends_complete(db: Conn, fake: FakeGmail) -> None:
    total = len(await inbox_ids(fake))
    assert total > 3 * BATCH_SIZE
    outcomes = await run_to_end(db, fake, full=True)
    assert len(outcomes) >= 3
    assert [o.complete for o in outcomes] == [False] * (len(outcomes) - 1) + [True]
    partial = outcomes[:-1]
    assert [o.done for o in partial] == sorted(o.done for o in partial) and partial[0].done < partial[-1].done
    assert all(o.total == total and 0 < o.done < total for o in partial)
    assert outcomes[-1].done == outcomes[-1].total == total
    await assert_cache_matches_gmail(db, fake)
    s = await state(db)
    assert s["complete"] and s["phase"] == "idle" and s["history_id"] == (await fake.profile()).history_id
    assert s["lease_until"] is None and s["pending_thread_ids"] == [] and s["synced_at"] == NOW


async def test_a_partly_finished_full_sync_is_never_shown_as_complete(db: Conn, fake: FakeGmail) -> None:
    first = await run_chunk(db, fake, full=True)
    assert not first.complete
    snap = await read_snapshot(db, None, mode="real", now=NOW)
    assert snap.complete is False and 0 < len(snap.headers) < len(await inbox_ids(fake))
    assert snap.synced_at is None  # never synced to the end yet
    await run_to_end(db, fake, full=False)
    assert (await read_snapshot(db, None, mode="real", now=NOW)).complete is True


async def test_repeating_the_full_request_continues_instead_of_restarting(db: Conn, fake: FakeGmail) -> None:
    first = await run_chunk(db, fake, full=True)
    second = await run_chunk(db, fake, full=True)
    assert second.done > first.done
    listed = [c for c in fake.calls() if c == "list_inbox_thread_ids"]
    assert len(listed) == 1


async def test_full_sync_records_the_start_history_id_before_listing(db: Conn, fake: FakeGmail) -> None:
    start = (await fake.profile()).history_id
    await run_chunk(db, fake, full=True)
    s = await state(db)
    assert s["target_history_id"] == start and s["phase"] == "full"
    assert fake.calls().index("profile") < fake.calls().index("list_inbox_thread_ids")


async def test_changes_made_during_a_long_full_sync_are_not_lost(db: Conn, fake: FakeGmail) -> None:
    await run_chunk(db, fake, full=True)
    cached = {r["id"] for r in await (await db.execute("select id from threads_cache")).fetchall()}
    pending = set((await state(db))["pending_thread_ids"])
    assert cached and pending
    done_thread, pending_thread = sorted(cached)[0], sorted(pending)[0]
    # while the sync is half way, in Gmail:
    await fake.modify_thread(done_thread, [label_id("receipts")], [INBOX])  # a fetched thread is archived and labelled
    fake.add_message(pending_thread, from_owner=False, text="new mail")  # a pending thread gets mail
    fake.add_message("arrived-meanwhile", from_owner=False, text="hi", subject="Late")  # a new thread
    await fake.trash_thread(sorted(cached)[1])
    await run_to_end(db, fake, full=False)
    await assert_cache_matches_gmail(db, fake)
    ids = {h.id for h in (await read_snapshot(db, None, mode="real", now=NOW)).headers}
    assert "arrived-meanwhile" in ids and done_thread not in ids and sorted(cached)[1] not in ids


async def test_a_thread_that_vanishes_mid_sync_is_skipped(db: Conn, fake: FakeGmail) -> None:
    await run_chunk(db, fake, full=True)
    victim = (await state(db))["pending_thread_ids"][-1]
    fake.drop_thread(victim)
    outcomes = await run_to_end(db, fake, full=False)
    assert outcomes[-1].complete
    ids = {h.id for h in (await read_snapshot(db, None, mode="real", now=NOW)).headers}
    assert victim not in ids
    await assert_cache_matches_gmail(db, fake)


async def test_a_gmail_error_keeps_progress_and_the_next_call_finishes(db: Conn, fake: FakeGmail) -> None:
    await run_chunk(db, fake, full=True)
    before = (await state(db))["done"]
    fake.fail_next("get_thread", "unavailable")
    with pytest.raises(GmailUnavailable):
        await run_chunk(db, fake, full=False)
    s = await state(db)
    assert s["done"] > before and s["lease_until"] is None and s["phase"] == "full"
    assert (await read_snapshot(db, None, mode="real", now=NOW)).complete is False
    await run_to_end(db, fake, full=False)
    await assert_cache_matches_gmail(db, fake)


async def test_auth_error_surfaces_and_leaves_the_cache_alone(db: Conn, fake: FakeGmail) -> None:
    await run_to_end(db, fake, full=True)
    rows = (await read_snapshot(db, None, mode="real", now=NOW)).headers
    fake.fail_next("profile", "auth")
    with pytest.raises(GmailAuthError):
        await run_chunk(db, fake, full=True)
    snap = await read_snapshot(db, None, mode="real", now=NOW)
    assert snap.headers == rows and (await state(db))["lease_until"] is None


async def test_full_sync_removes_cached_threads_that_left_the_inbox(db: Conn, fake: FakeGmail) -> None:
    await run_to_end(db, fake, full=True)
    gone = THREAD_IDS["news"]
    await fake.trash_thread(gone)
    await run_to_end(db, fake, full=True)
    assert gone not in {h.id for h in (await read_snapshot(db, None, mode="real", now=NOW)).headers}


# ---------------------------------------------------------------- incremental


async def test_first_sync_without_a_stored_history_id_is_full(db: Conn, fake: FakeGmail) -> None:
    await run_to_end(db, fake, full=False)
    assert "list_inbox_thread_ids" in fake.calls()
    await assert_cache_matches_gmail(db, fake)


async def test_incremental_sync_reads_only_the_changed_threads(db: Conn, fake: FakeGmail) -> None:
    await run_to_end(db, fake, full=True)
    # now an incremental sync: change two threads
    start_calls = len(fake.calls())
    await fake.modify_thread(THREAD_IDS["news"], [label_id("receipts")], [])
    fake.add_message("fresh", from_owner=False, text="x", subject="Fresh")
    outcome = await run_chunk(db, fake, batches=50)
    assert outcome.complete
    gets = [c for c in fake.calls()[start_calls:] if c == "get_thread"]
    assert len(gets) == 2  # only the two changed threads were read
    assert "list_inbox_thread_ids" not in fake.calls()[start_calls:]
    await assert_cache_matches_gmail(db, fake)


async def test_incremental_with_no_changes_makes_no_thread_reads(db: Conn, fake: FakeGmail) -> None:
    await run_to_end(db, fake, full=True)
    before = fake.calls().count("get_thread")
    outcome = await run_chunk(db, fake)
    assert outcome.complete and fake.calls().count("get_thread") == before
    assert (await state(db))["synced_at"] == NOW


async def test_incremental_drops_archived_and_deleted_threads_and_adds_new_ones(db: Conn, fake: FakeGmail) -> None:
    await run_to_end(db, fake, full=True)
    await fake.modify_thread(THREAD_IDS["news"], [], [INBOX])
    fake.drop_thread(THREAD_IDS["news_ai"])
    fake.add_message(THREAD_IDS["archived"], from_owner=False, text="back")
    await run_to_end(db, fake, full=False)
    ids = {h.id for h in (await read_snapshot(db, None, mode="real", now=NOW)).headers}
    assert THREAD_IDS["news"] not in ids and THREAD_IDS["news_ai"] not in ids and THREAD_IDS["archived"] in ids
    await assert_cache_matches_gmail(db, fake)


async def test_a_large_incremental_sync_also_runs_in_chunks_and_stays_complete_meanwhile(
    db: Conn, fake: FakeGmail
) -> None:
    await run_to_end(db, fake, full=True)
    for tid in (await inbox_ids(fake))[: 3 * BATCH_SIZE]:
        await fake.modify_thread(tid, [label_id("receipts")], [])
    first = await run_chunk(db, fake)
    assert not first.complete and 0 < first.done < first.total == 3 * BATCH_SIZE
    assert (await read_snapshot(db, None, mode="real", now=NOW)).complete is True  # cache is merely a bit stale
    await run_to_end(db, fake, full=False)
    await assert_cache_matches_gmail(db, fake)


async def test_expired_history_means_a_full_sync(db: Conn, fake: FakeGmail) -> None:
    await run_to_end(db, fake, full=True)
    await fake.modify_thread(THREAD_IDS["news"], [], [INBOX])
    fake.expire_history()
    calls_before = len(fake.calls())
    outcomes = await run_to_end(db, fake, full=False)
    assert outcomes[-1].complete
    assert "list_inbox_thread_ids" in fake.calls()[calls_before:]
    await assert_cache_matches_gmail(db, fake)
    assert THREAD_IDS["news"] not in {h.id for h in (await read_snapshot(db, None, mode="real", now=NOW)).headers}


async def test_expired_history_via_failure_injection(db: Conn, fake: FakeGmail) -> None:
    await run_to_end(db, fake, full=True)
    fake.fail_next("history_since", "history_expired")
    outcomes = await run_to_end(db, fake, full=False)
    assert outcomes[-1].complete and fake.calls().count("list_inbox_thread_ids") == 2


async def test_labels_are_refreshed_by_a_sync(db: Conn, fake: FakeGmail) -> None:
    await run_to_end(db, fake, full=True)
    made = await fake.create_label("brand-new")
    await run_to_end(db, fake, full=False)
    assert made.id in {x.id for x in (await read_snapshot(db, None, mode="real", now=NOW)).labels}


async def test_another_mailbox_never_sees_the_old_cache(db: Conn, fake: FakeGmail) -> None:
    await run_to_end(db, fake, full=True)
    other = FakeGmail(owner_address="someone.else@example.com", clock=fixed_clock)
    other.drop_thread(THREAD_IDS["news"])
    other.fail_next("profile", "unavailable")
    with pytest.raises(GmailUnavailable):
        await run_chunk(db, other)  # nothing changes when the address cannot be read
    assert THREAD_IDS["news"] in {h.id for h in (await read_snapshot(db, None, mode="real", now=NOW)).headers}
    await run_to_end(db, other, full=False)
    assert THREAD_IDS["news"] not in {h.id for h in (await read_snapshot(db, None, mode="real", now=NOW)).headers}
    await assert_cache_matches_gmail(db, other)


# ---------------------------------------------------------------- concurrency


async def test_a_sync_that_finds_the_lease_taken_changes_nothing(db: Conn, fake: FakeGmail) -> None:
    await db.execute("update sync_state set lease_until = %s", (NOW + timedelta(seconds=30),))
    await db.commit()
    outcome = await run_chunk(db, fake, full=True)
    assert outcome.complete is False and fake.calls() == []
    assert (await state(db))["phase"] == "idle"
    await db.execute("update sync_state set lease_until = %s", (NOW - timedelta(seconds=1),))  # a crashed holder
    await db.commit()
    assert (await run_chunk(db, fake, full=True)).done > 0


async def test_two_syncs_at_once_leave_a_correct_cache(db: Conn, fake: FakeGmail, connect: Callable[[], Any]) -> None:
    async with await connect() as other:
        for _ in range(60):
            a, b = await asyncio.gather(run_chunk(db, fake, full=True), run_chunk(other, fake, full=True))
            if a.complete or b.complete:
                break
        else:
            raise AssertionError("never completed")
    reads = fake.calls().count("get_thread")
    assert reads <= len(await inbox_ids(fake)) + 2 * BATCH_SIZE  # not everything twice
    await assert_cache_matches_gmail(db, fake)
    s = await state(db)
    assert s["complete"] and s["lease_until"] is None


async def test_the_lease_is_released_after_every_call(db: Conn, fake: FakeGmail) -> None:
    await run_chunk(db, fake, full=True)
    assert (await state(db))["lease_until"] is None


# ---------------------------------------------------------------- write-through and refresh


async def test_write_through_caches_the_thread_gmail_returned(db: Conn, fake: FakeGmail) -> None:
    await run_to_end(db, fake, full=True)
    tid = THREAD_IDS["news"]
    thread = await fake.modify_thread(tid, [label_id("receipts")], [])
    header = await write_through(db, thread, mode="real", now=NOW)
    assert header == header_from_thread(thread, marker=organized_marker(thread))
    row = next(h for h in (await read_snapshot(db, None, mode="real", now=NOW)).headers if h.id == tid)
    assert label_id("receipts") in row.label_ids


async def test_write_through_of_an_archived_thread_removes_it_but_still_returns_the_header(
    db: Conn, fake: FakeGmail
) -> None:
    await run_to_end(db, fake, full=True)
    tid = THREAD_IDS["news"]
    thread = await fake.modify_thread(tid, [], [INBOX])
    header = await write_through(db, thread, mode="real", now=NOW)
    assert INBOX not in header.label_ids
    assert tid not in {h.id for h in (await read_snapshot(db, None, mode="real", now=NOW)).headers}


async def test_an_older_write_never_overwrites_a_newer_cache_row(db: Conn, fake: FakeGmail) -> None:
    await run_to_end(db, fake, full=True)
    tid = THREAD_IDS["news"]
    older = await fake.modify_thread(tid, [label_id("receipts")], [])
    newer = await fake.modify_thread(tid, [label_id("finance")], [])
    await write_through(db, newer, mode="real", now=NOW)
    await write_through(db, older, mode="real", now=NOW)
    row = next(h for h in (await read_snapshot(db, None, mode="real", now=NOW)).headers if h.id == tid)
    assert label_id("finance") in row.label_ids and row.history_id == newer.history_id


async def test_refresh_threads_rereads_updates_and_drops(db: Conn, fake: FakeGmail) -> None:
    await run_to_end(db, fake, full=True)
    a, b, c = THREAD_IDS["news"], THREAD_IDS["news_ai"], THREAD_IDS["news_both"]
    await fake.modify_thread(a, [label_id("receipts")], [])
    await fake.modify_thread(b, [], [INBOX])
    fake.drop_thread(c)
    headers = await refresh_threads(db, fake, [a, b, c], mode="real", now=NOW)
    assert [h.id for h in headers] == [a]
    ids = {h.id for h in (await read_snapshot(db, None, mode="real", now=NOW)).headers}
    assert a in ids and b not in ids and c not in ids
    await assert_cache_matches_gmail(db, fake)


async def marker_of(conn: Conn, tid: str) -> str | None:
    cur = await conn.execute("select marker from threads_cache where id = %s", (tid,))
    row = await cur.fetchone()
    await conn.commit()
    assert row is not None
    return str(row["marker"]) if row["marker"] is not None else None


async def test_marker_is_set_after_a_full_sync_for_the_owners_organize_reply(db: Conn, fake: FakeGmail) -> None:
    await run_to_end(db, fake, full=True)
    assert await marker_of(db, THREAD_IDS["organized_copy"]) == "organized"
    assert await marker_of(db, THREAD_IDS["organized_then_newer"]) is None  # a newer reply follows it
    cur = await db.execute("select count(*) as n from threads_cache where marker is not null")
    assert (await cur.fetchone()) == {"n": 1}


async def test_marker_after_incremental_sync_and_cleared_by_a_newer_reply(db: Conn, fake: FakeGmail) -> None:
    await run_to_end(db, fake, full=True)
    tid = THREAD_IDS["news"]
    fake.add_message(tid, from_owner=True, text="Organized hierarchy:\n\n- A\n  - b")  # made elsewhere
    await run_to_end(db, fake, full=False)
    assert await marker_of(db, tid) == "organized"
    fake.add_message(tid, from_owner=False, text="Thanks, got it")
    await run_to_end(db, fake, full=False)
    assert await marker_of(db, tid) is None
    cur = await db.execute("select count(*) as n from threads_cache where id = %s", (THREAD_IDS["organized_copy"],))
    assert (await cur.fetchone()) == {"n": 1}


async def test_marker_is_not_set_for_someone_elses_message_with_that_text(db: Conn, fake: FakeGmail) -> None:
    tid = THREAD_IDS["news"]
    fake.add_message(tid, from_owner=False, text="Organized hierarchy:\n\n- fake")
    await run_to_end(db, fake, full=True)
    assert await marker_of(db, tid) is None


async def test_marker_only_looks_at_the_last_message(db: Conn, fake: FakeGmail) -> None:
    tid = THREAD_IDS["news"]
    fake.add_message(tid, from_owner=True, text="Organized hierarchy:\n\n- x")
    fake.add_message(tid, from_owner=True, text="Something else entirely")
    await run_to_end(db, fake, full=True)
    assert await marker_of(db, tid) is None


async def test_marker_in_refresh_write_through_and_demo(db: Conn, fake: FakeGmail) -> None:
    await run_to_end(db, fake, full=True)
    tid = THREAD_IDS["news"]
    fake.add_message(tid, from_owner=True, text="Organized hierarchy:\n\n- x")
    (header,) = await refresh_threads(db, fake, [tid], mode="real", now=NOW)
    assert header.marker == "organized" and await marker_of(db, tid) == "organized"
    thread = await fake.modify_thread(tid, [label_id("receipts")], [])
    assert (await write_through(db, thread, mode="real", now=NOW)).marker == "organized"
    snap = await read_snapshot(None, fake, mode="demo", now=NOW)  # type: ignore[arg-type]
    assert {h.id: h.marker for h in snap.headers}[tid] == "organized"
    assert [h.marker for h in await refresh_threads(None, fake, [tid], mode="demo", now=NOW)] == ["organized"]  # type: ignore[arg-type]


async def test_without_a_snippet_the_marker_is_kept_only_while_the_last_message_is_unchanged(
    db: Conn, fake: FakeGmail
) -> None:
    await run_to_end(db, fake, full=True)
    tid = THREAD_IDS["organized_copy"]
    assert await marker_of(db, tid) == "organized"
    thread = await fake.get_thread(tid, full=False)
    blind = replace(thread, messages=tuple(replace(m, snippet="") for m in thread.messages))
    assert (await write_through(db, blind, mode="real", now=NOW)).marker == "organized"  # unchanged: kept
    fake.add_message(tid, from_owner=False, text="new")
    newer = await fake.get_thread(tid, full=False)
    blind = replace(newer, messages=tuple(replace(m, snippet="") for m in newer.messages))
    assert (await write_through(db, blind, mode="real", now=NOW)).marker is None  # changed: cleared, not guessed
    assert await marker_of(db, tid) is None


async def test_the_snippet_is_never_stored(db: Conn, fake: FakeGmail) -> None:
    tid = THREAD_IDS["news"]
    fake.add_message(tid, from_owner=True, text="Organized hierarchy:\n\n- UniqueSnippetWord")
    await run_to_end(db, fake, full=True)
    await refresh_threads(db, fake, [tid], mode="real", now=NOW)
    await write_through(db, await fake.get_thread(tid, full=False), mode="real", now=NOW)
    for table in ("threads_cache", "labels_cache", "sync_state"):
        cur = await db.execute(f"select row_to_json(t)::text as j from {table} t")
        dump = " ".join(r["j"] for r in await cur.fetchall())
        assert "UniqueSnippetWord" not in dump and "Organized hierarchy" not in dump
    cur = await db.execute("select column_name from information_schema.columns where table_name = 'threads_cache'")
    assert "snippet" not in {r["column_name"] for r in await cur.fetchall()}


# ---------------------------------------------------------------- demo mode and helpers


async def test_demo_snapshot_reads_the_fake_and_never_touches_the_database(fake: FakeGmail) -> None:
    snap = await read_snapshot(None, fake, mode="demo", now=NOW)  # type: ignore[arg-type]
    assert snap.complete and snap.synced_at == NOW
    assert {h.id for h in snap.headers} == set(await inbox_ids(fake))
    assert any(x.id == label_id("news") for x in snap.labels)
    fake.fail_next("get_thread", "not_found")  # a thread that vanishes while reading is skipped
    assert len((await read_snapshot(None, fake, mode="demo", now=NOW)).headers) == len(snap.headers) - 1  # type: ignore[arg-type]
    with pytest.raises(ValueError, match="fake mailbox"):
        await read_snapshot(None, None, mode="demo", now=NOW)  # type: ignore[arg-type]


async def test_demo_sync_is_trivially_complete_and_demo_writes_skip_the_database(fake: FakeGmail) -> None:
    out = await sync_inbox(None, fake, full=True, mode="demo", now=NOW)  # type: ignore[arg-type]
    assert out.complete and out.done == out.total == len(await inbox_ids(fake))
    thread: GmailThread = await fake.modify_thread(THREAD_IDS["news"], [label_id("receipts")], [])
    assert (await write_through(None, thread, mode="demo", now=NOW)).id == thread.id  # type: ignore[arg-type]
    headers = await refresh_threads(None, fake, [THREAD_IDS["news"], "nope"], mode="demo", now=NOW)  # type: ignore[arg-type]
    assert [h.id for h in headers] == [THREAD_IDS["news"]]


async def test_mailbox_address_is_cached_in_memory(fake: FakeGmail) -> None:
    assert await mailbox_address(fake) == "demo.owner@example.com"
    assert await mailbox_address(fake) == "demo.owner@example.com"
    assert fake.calls().count("profile") == 1


def test_make_gmail_client_modes() -> None:
    from app.gmail.real import RealGmail

    secrets = SimpleNamespace(client_id="a", client_secret="b", refresh_token="c", address="me@example.com")
    assert isinstance(make_gmail_client(SimpleNamespace(gmail_mode="demo"), None), FakeGmail)
    assert isinstance(make_gmail_client(SimpleNamespace(gmail_mode="real"), secrets), RealGmail)
    assert make_gmail_client(SimpleNamespace(gmail_mode="real"), None) is None
    assert (
        make_gmail_client(SimpleNamespace(gmail_mode="real"), SimpleNamespace(**{**vars(secrets), "refresh_token": ""}))
        is None
    )
    assert (
        make_gmail_client(
            SimpleNamespace(gmail_mode="real"),
            SimpleNamespace(client_id="", client_secret="", refresh_token="", address=""),
        )
        is None
    )


# ---------------------------------------------------------------- who a row shows (issue 15)


async def test_sync_stores_the_other_person_for_threads_the_owner_answered(db: Conn, fake: FakeGmail) -> None:
    await run_to_end(db, fake, full=True)
    cur = await db.execute("select id, sender_kind, counterpart from threads_cache where last_from_owner order by id")
    rows = {r["id"]: r for r in await cur.fetchall()}
    done = rows[THREAD_IDS["done"]]
    assert done["sender_kind"] == "you_and" and "ben@example.com" in done["counterpart"]
    cur = await db.execute(
        "select count(*) as n from threads_cache where not last_from_owner and sender_kind is not null"
    )
    assert (await cur.fetchone()) == {"n": 0}
    snapshot = await read_snapshot(db, None, mode="real", now=NOW)
    header = next(h for h in snapshot.headers if h.id == THREAD_IDS["done"])
    assert header.sender_kind == "you_and" and "ben@example.com" in (header.counterpart or "")


async def test_a_row_cached_before_the_migration_reads_as_you_until_the_next_sync_refreshes_it(
    db: Conn, fake: FakeGmail
) -> None:
    await run_to_end(db, fake, full=True)
    tid = THREAD_IDS["done"]
    # what a 0001-era row looks like: both new columns null (and a full sync waiting)
    await db.execute("update threads_cache set sender_kind = null, counterpart = null where id = %s", (tid,))
    await db.commit()
    header = next(h for h in (await read_snapshot(db, None, mode="real", now=NOW)).headers if h.id == tid)
    assert header.last_from_owner and header.sender_kind is None and header.counterpart is None
    await run_to_end(db, fake, full=True)
    cur = await db.execute("select sender_kind from threads_cache where id = %s", (tid,))
    assert (await cur.fetchone()) == {"sender_kind": "you_and"}


async def test_migration_0002_keeps_rows_and_queues_a_full_sync(fresh_db: str, tmp_path: Any) -> None:
    import shutil

    import psycopg
    from psycopg.rows import dict_row

    from app.core.migrate import MIGRATIONS_DIR, migrate

    only_first = tmp_path / "m"
    only_first.mkdir()
    shutil.copy(MIGRATIONS_DIR / "0001_init.sql", only_first)
    conn = await psycopg.AsyncConnection.connect(fresh_db, row_factory=dict_row)
    try:
        await migrate(conn, directory=only_first)
        await conn.execute(
            "insert into threads_cache (id, subject, sender, last_date, last_message_id, last_from_owner, label_ids, history_id)"
            " values ('a', 's', 'Me <me@example.com>', now(), 'm1', true, '{INBOX}', '5'),"
            "        ('b', 's', 'Cara <c@example.com>', now(), 'm2', false, '{INBOX}', '6')"
        )
        await conn.execute("update sync_state set history_id = '99', complete = true")
        await conn.commit()
        shutil.copy(MIGRATIONS_DIR / "0002_thread_counterpart.sql", only_first)
        assert await migrate(conn, directory=only_first) == ["0002_thread_counterpart.sql"]
        cur = await conn.execute(
            "select id, sender, last_from_owner, sender_kind, counterpart from threads_cache order by id"
        )
        rows = await cur.fetchall()
        assert [(r["id"], r["sender"], r["last_from_owner"]) for r in rows] == [
            ("a", "Me <me@example.com>", True),
            ("b", "Cara <c@example.com>", False),
        ]
        assert all(r["sender_kind"] is None and r["counterpart"] is None for r in rows)
        cur = await conn.execute("select history_id, complete from sync_state")
        assert (await cur.fetchone()) == {"history_id": None, "complete": True}  # the next sync is a full one
    finally:
        await conn.close()
