"""scripts/check_real_gmail.py: what it may write, against a made-up Gmail. No test contacts Google."""

from __future__ import annotations

import base64
from collections.abc import Iterator
from types import ModuleType
from typing import Any

import pytest

from app.gmail.fake import FakeGmail
from tests.gmail.conftest import far_future_token, fixed_clock, never_sleep
from tests.gmail.gmail_server import GmailServer, install
from tests.scripts.conftest import load_script

TO = "second.owner@example.com"
ARGS = ["--project", "example-project", "--to", TO, "--i-own-this-address"]


@pytest.fixture
def mod() -> ModuleType:
    return load_script("check_real_gmail")


@pytest.fixture
def server() -> Iterator[GmailServer]:
    server = GmailServer(FakeGmail(clock=fixed_clock))
    router = install(server)
    yield server
    router.stop()


def maker(mod: ModuleType, server: GmailServer) -> Any:
    def make(project: str, guard: Any, stats: Any) -> Any:
        secret = {
            "client_id": "id",
            "client_secret": "secret",
            "refresh_token": "refresh",
            "address": server.backend.owner_address,
        }
        return mod.build_client(secret, guard, stats, sleep=never_sleep, token_refresher=far_future_token)

    return make


def raw(to: str, extra: str = "") -> str:
    return base64.urlsafe_b64encode(f"To: {to}\n{extra}\nhello\n".encode()).decode()


def test_the_guard_refuses_every_write_outside_the_test_label_and_thread(mod: ModuleType) -> None:
    guard = mod.Guard(TO, "?winnowbox-check-0000aaaa")
    with pytest.raises(mod.Refused):  # nothing has been created yet, so nothing may be changed
        guard.check("POST", "threads/t1/modify", {"addLabelIds": ["L1"]})
    guard.label_id, guard.thread_id = "L1", "t1"
    refused: list[tuple[str, str, Any]] = [
        ("DELETE", "labels/L1", None),
        ("DELETE", "threads/t1", None),
        ("POST", "threads/t1/trash", None),
        ("PATCH", "labels/L1", {"name": "x"}),
        ("POST", "labels", {"name": "Work"}),
        ("POST", "threads/t2/modify", {"addLabelIds": ["L1"]}),
        ("POST", "threads/t1/modify", {"removeLabelIds": ["INBOX"]}),
        ("POST", "threads/t1/modify", {"addLabelIds": ["L1"], "removeLabelIds": ["UNREAD"]}),
        ("POST", "messages/send", {"raw": raw("stranger@example.com")}),
        ("POST", "messages/send", {"raw": raw(TO, "Bcc: stranger@example.com\n")}),
        ("POST", "messages/send", {"raw": raw(TO), "threadId": "t2"}),
    ]
    for method, path, body in refused:
        with pytest.raises(mod.Refused):
            guard.check(method, path, body)
    for number in range(3):
        guard.check("POST", "messages/send", {"raw": raw(TO, f"X-N: {number}\n")})
    guard.check("POST", "messages/send", {"raw": raw(TO, "X-N: 2\n")})  # a retry of the same message
    with pytest.raises(mod.Refused):
        guard.check("POST", "messages/send", {"raw": raw(TO, "X-N: 3\n")})


def test_the_guard_reads_every_recipient_header(mod: ModuleType) -> None:
    guard = mod.Guard(TO, "?winnowbox-check-0000aaaa")
    for message in (
        raw(TO, "To: stranger@example.com\n"),
        raw(TO, f"To: {TO}\n"),
        raw(TO, "Cc:\n"),
        raw(TO, f"Cc: {TO}\nCc: stranger@example.com\n"),
        raw(TO, "Bcc:\nBcc: stranger@example.com\n"),
    ):
        with pytest.raises(mod.Refused):
            guard.check("POST", "messages/send", {"raw": message})


async def test_an_accepted_message_is_never_sent_again(mod: ModuleType, server: GmailServer) -> None:
    guard = mod.Guard(TO, "?winnowbox-check-0000aaaa")
    gmail, http = maker(mod, server)("p", guard, mod.Stats())
    messages = [f"From: demo.owner@example.com\nTo: {TO}\nSubject: {n}\n\nhello\n".encode() for n in range(4)]
    try:
        await gmail.send(messages[0], None)
        with pytest.raises(mod.Refused):
            await gmail.send(messages[0], None)
        for message in messages[1:3]:
            await gmail.send(message, None)
        with pytest.raises(mod.Refused):
            await gmail.send(messages[3], None)
    finally:
        await http.aclose()
    assert len([s for s in server.seen if s.path == "messages/send"]) == 3


def test_nothing_happens_without_permission_to_send_or_on_a_dry_run(
    mod: ModuleType, capsys: pytest.CaptureFixture[str]
) -> None:
    def make(*_: Any) -> Any:
        raise AssertionError("the secret must not be read")

    for argv in (["--project", "p", "--to", TO], ["--project", "p", "--i-own-this-address"]):
        with pytest.raises(SystemExit) as stop:
            mod.main(argv, make=make)
        assert stop.value.code == 2
    assert mod.main(["--to", TO, "--dry-run"], make=make) == 0
    assert TO not in capsys.readouterr().out


async def test_a_whole_run_touches_only_its_own_label_and_thread(
    mod: ModuleType, server: GmailServer, capsys: pytest.CaptureFixture[str]
) -> None:
    server.backend.reset()
    existing = await server.backend.list_inbox_thread_ids(100)
    threads = [await server.backend.get_thread(t, full=True) for t in existing]
    args = mod.argparse.Namespace(project="p", to=TO, limit=300, only=[1, 2, 3, 4, 5])

    assert await mod.amain(args, maker(mod, server)) == 0

    out = capsys.readouterr().out
    assert "5 passed, 0 failed." in out
    writes = [s for s in server.seen if s.method != "GET"]
    assert {s.method for s in writes} == {"POST"}
    assert len([s for s in writes if s.path == "messages/send"]) == 3
    modified = {s.path for s in writes if s.path.endswith("/modify")}
    assert len(modified) == 1
    assert modified.pop().split("/")[1] not in existing
    for thread in threads:  # untouched, and nothing about them is printed
        assert await server.backend.get_thread(thread.id, full=True) == thread
        assert not thread.subject or thread.subject not in out
        assert thread.last_message.from_ not in out
    assert TO not in out
    assert "test-token" not in out


async def test_a_wrong_assumption_is_a_fail_and_a_non_zero_exit(
    mod: ModuleType, server: GmailServer, capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    real_create = server.backend.create_label
    made: list[str] = []

    async def create_twice(name: str) -> Any:
        if made:  # a Gmail that does not refuse a duplicate
            return (await server.backend.list_labels())[-1]
        made.append(name)
        return await real_create(name)

    monkeypatch.setattr(server.backend, "create_label", create_twice)
    args = mod.argparse.Namespace(project="p", to=TO, limit=300, only=[2])

    assert await mod.amain(args, maker(mod, server)) == 1
    assert "FAIL 2." in capsys.readouterr().out
    assert not [s for s in server.seen if s.path == "messages/send"]
