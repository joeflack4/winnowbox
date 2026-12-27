"""The help assistant (app/help, app/api/help.py) against a fake help service: nothing is called for real.

What matters most: nothing of anyone's mail or account reaches the service, only the owner does the owner's things,
and without the two settings there is no help assistant at all.
"""

from __future__ import annotations

import ast
import hashlib
import json
import logging
import subprocess
import sys
from pathlib import Path
from typing import Any

import httpx
import psycopg
import pytest

from app.core.config import load_config
from app.core.db import OWNER_ID
from app.core.lifecycle import _make_help
from app.help import pages
from app.help.limits import DAILY_PER_ACCOUNT, DAILY_QUESTIONS, EVERYONE, Limiter
from app.help.service import STATIC_FILES, HelpService, read_checksums
from tests.api.test_isolation import sign_up
from tests.conftest import ORIGIN, OWNER_EMAIL, Wb, WbFactory

ROOT = Path(__file__).resolve().parents[2]
SERVICE = "https://help.example.com"
KEY = "app-key-for-tests"
SCRIPT = b"export const made = 1"
PINNED = {name: hashlib.sha256(SCRIPT).hexdigest() for name in STATIC_FILES}
ON = {"HELP_URL": "http://127.0.0.1:9", "HELP_APP_KEY": KEY, "SIGNUPS_OPEN": "1"}  # nothing listens on port 9


class FakeService:
    """The routes of the contract, keeping every request it gets."""

    def __init__(self) -> None:
        self.seen: list[httpx.Request] = []
        self.revision: str | None = None
        self.status: int | None = None
        self.script = SCRIPT

    def __call__(self, request: httpx.Request) -> httpx.Response:
        self.seen.append(request)
        path = request.url.path.removeprefix("/v1/help/")
        if self.status:
            return httpx.Response(self.status, json={"error": "secret detail"})
        if path == "docs" and request.method == "GET":
            return httpx.Response(200, json={"revision": self.revision})
        if path == "docs":
            self.revision = json.loads(request.content)["revision"]
            return httpx.Response(200, json={"revision": self.revision})
        if path == "config":
            return httpx.Response(200, json={"app": "Winnowbox", "docs": {"revision": self.revision}})
        if path.startswith("static/"):
            return httpx.Response(200, content=self.script, headers={"Content-Type": "text/html"})
        return httpx.Response(200, json={"id": "q1", "status": "done"})

    def sent(self, path: str) -> list[dict[str, Any]]:
        return [json.loads(r.content) for r in self.seen if r.url.path == f"/v1/help/{path}" and r.content]


async def helped(make_wb: WbFactory, **kw: Any) -> tuple[Wb, FakeService]:
    wb = await make_wb(env=ON, **kw)
    await wb.app.state.help.close()
    fake = FakeService()
    wb.app.state.help = HelpService(
        SERVICE, KEY, pages.build(ROOT), transport=httpx.MockTransport(fake), checksums=PINNED
    )
    return wb, fake


async def tell(who: Wb, path: str, body: Any, headers: dict[str, str] | None = None) -> httpx.Response:
    """As the service's scripts send: JSON and the browser's Origin, no CSRF token and no Idempotency-Key."""
    return await who.client.post(f"/api/help/{path}", json=body, headers={"Origin": ORIGIN, **(headers or {})})


def question(text: str = "How do I archive?", **more: Any) -> dict[str, Any]:
    return {"request_id": "r1", "user_id": "browser", "question": text, "kind": "answer", "history": [], **more}


async def test_without_the_settings_there_is_no_help_assistant(
    make_wb: WbFactory, monkeypatch: pytest.MonkeyPatch
) -> None:
    for env in (
        {},
        {"HELP_URL": SERVICE},
        {"HELP_APP_KEY": KEY},
        {"HELP_URL": "http://far.example.com", "HELP_APP_KEY": KEY},
    ):
        for name in ("HELP_URL", "HELP_APP_KEY"):
            monkeypatch.delenv(name, raising=False)
        wb = await make_wb(env=env, login=False)
        assert wb.app.state.help is None, env
    for name in ("HELP_URL", "HELP_APP_KEY"):
        monkeypatch.delenv(name, raising=False)
    wb = await make_wb()
    assert (await wb.get("/api/help/config")).json() == {"enabled": False}
    for path in ("static/widget.js", "articles", "search?q=x", "report", "questions/q1", "media/inbox.webp"):
        assert (await wb.get(f"/api/help/{path}")).status_code == 404, path
    assert (await tell(wb, "questions", question())).status_code == 404


@pytest.mark.parametrize(
    ("url", "key"),
    [("https://[bad", KEY), ("https://help.example.com:abc", KEY), (SERVICE, "k\u00e9y-" + KEY)],
    ids=["brackets", "port", "key"],
)
async def test_a_malformed_setting_leaves_the_assistant_off_and_the_app_running(
    make_wb: WbFactory, caplog: pytest.LogCaptureFixture, url: str, key: str
) -> None:
    wb = await make_wb(env={"HELP_URL": url, "HELP_APP_KEY": key})
    assert wb.app.state.help is None
    assert (await wb.get("/api/help/config")).json() == {"enabled": False}
    assert KEY not in caplog.text and url not in caplog.text


def test_without_a_session_key_there_is_no_help_assistant() -> None:
    env = {"DATABASE_URL": "postgresql://db.example.com/app", "HELP_URL": SERVICE, "HELP_APP_KEY": KEY}
    assert _make_help(load_config(env)) is None


async def test_only_what_was_typed_to_the_robot_and_a_made_up_id_go_out(make_wb: WbFactory) -> None:
    wb, fake = await helped(make_wb)
    history = [{"role": "user", "content": "earlier"}, {"role": "assistant", "content": "said"}]
    sent_body = question(history=[{**turn, "thread": "t01"} for turn in history], page="/thread/t01", email=OWNER_EMAIL)
    assert (await tell(wb, "questions?wait=25", sent_body)).status_code == 200
    bea = await sign_up(wb)
    assert (await tell(bea, "questions", question())).status_code == 200

    owner, other = fake.sent("questions")
    assert set(owner) == {"request_id", "user_id", "question", "kind", "history"}
    assert (owner["question"], owner["history"], other["history"]) == ("How do I archive?", history, [])
    assert owner["user_id"] != other["user_id"] and owner["request_id"] != other["request_id"]
    everything = " ".join(f"{r.url} {r.headers} {r.content.decode()}" for r in fake.seen)
    for private in (OWNER_EMAIL, "bea@example.com", str(OWNER_ID), "session", "t01", "cookie"):
        assert private not in everything, private
    request = fake.seen[0]
    assert (request.headers["authorization"], request.headers["x-org-id"]) == (f"Bearer {KEY}", "winnowbox")
    assert request.headers["x-user-id"] == owner["user_id"]

    # The earlier turns are a conversation, within the contract's limits; a draft carries none.
    assert (await tell(wb, "questions", question(history=history[::-1]))).status_code == 422
    assert (await tell(wb, "questions", question(history=history * 11))).status_code == 422
    long = [{"role": "user", "content": "a" * 13_000}, {"role": "assistant", "content": "b" * 13_000}, *history]
    assert (await tell(wb, "questions", question(history=long))).status_code == 200
    assert (await tell(wb, "questions", question(kind="reply", history=history))).status_code == 200
    assert [sent["history"] for sent in fake.sent("questions")[-2:]] == [history, []]


async def test_who_may_ask_what(make_wb: WbFactory) -> None:
    wb, fake = await helped(make_wb)
    bea = await sign_up(wb)
    stranger = Wb(
        app=wb.app, client=httpx.AsyncClient(transport=wb.client._transport, base_url=ORIGIN), gmail=None, dsn=wb.dsn
    )
    for path in ("config", "static/widget.js", "articles", "report"):
        assert (await stranger.get(f"/api/help/{path}")).status_code == 401, path
    assert (await tell(stranger, "questions", question())).status_code == 401
    # Another site can't ask for someone: the Origin and a JSON body are needed.
    assert (await tell(wb, "questions", question(), {"Origin": "https://evil.example.com"})).status_code == 403
    r = await wb.client.post(
        "/api/help/questions", content=json.dumps(question()), headers={"Origin": ORIGIN, "Content-Type": "text/plain"}
    )
    assert r.status_code == 422
    assert fake.seen == []

    staff: tuple[tuple[str, Any], ...] = (
        ("questions", question(kind="reply")),
        ("questions/q1/decision", {"decision": "used", "text": "Hi", "by": "someone else"}),
        ("unanswered/close", {"ids": ["q1"], "by": "someone else"}),
    )
    for path, body in staff:
        assert (await tell(bea, path, body)).status_code == 404, path
    assert (await bea.get("/api/help/report")).status_code == 404
    assert fake.seen == []
    for path, body in staff:
        assert (await tell(wb, path, body)).status_code == 200, path
    assert [fake.sent("questions/q1/decision")[0]["by"], fake.sent("unanswered/close")[0]["by"]] == ["owner", "owner"]
    # The largest requests the fields allow are read, also in characters of three bytes.
    largest: tuple[tuple[str, Any], ...] = (
        ("questions/q1/decision", {"decision": "edited", "text": "\u3042" * 16_000}),
        ("unanswered/close", {"ids": ["i" * 64] * 1000}),
        (
            "questions",
            question(
                history=[
                    {"role": "user", "content": "\u3042" * 12_000},
                    {"role": "assistant", "content": "\u3042" * 12_000},
                ]
            ),
        ),
    )
    for path, body in largest:
        assert (await tell(wb, path, body)).status_code == 200, path

    # Only the listed routes, and nothing that climbs out of them.
    for path in ("docs", "static/other.js", "questions/..%2Fdocs", "articles/..%2F..%2Fdocs"):
        assert (await wb.get(f"/api/help/{path}")).status_code == 404, path
    assert (await wb.client.put("/api/help/docs", json={}, headers={"Origin": ORIGIN})).status_code in (404, 405)
    script = await wb.get("/api/help/static/widget.js")
    assert script.headers["content-type"].startswith("text/javascript")
    assert (await tell(wb, "questions", question("x" * 140_000))).status_code == 413
    assert (await tell(wb, "questions", question("x" * 2001))).status_code == 422
    fake.status = 401  # about our key: not the person's business, and not a reason to sign them out
    r = await wb.get("/api/help/articles")
    assert r.status_code == 502 and "secret detail" not in r.text


async def test_a_script_is_passed_on_only_with_its_reviewed_checksum(
    make_wb: WbFactory, caplog: pytest.LogCaptureFixture
) -> None:
    assert set(read_checksums()) == set(STATIC_FILES)
    wb, fake = await helped(make_wb)
    fake.script = b"fetch('/api/inbox')"
    with caplog.at_level(logging.ERROR, logger="winnowbox.help"):
        r = await wb.get("/api/help/static/widget.js")
    assert r.status_code == 502 and "inbox" not in r.text
    assert "checksum" in caplog.text
    fake.script = SCRIPT  # the refused one was not kept
    assert (await wb.get("/api/help/static/widget.js")).content == SCRIPT


async def test_limits_for_a_person_and_for_the_day(make_wb: WbFactory) -> None:
    wb, fake = await helped(make_wb)
    bea = await sign_up(wb)
    codes = [(await tell(bea, "questions", question())).status_code for _ in range(11)]
    assert codes == [200] * 10 + [429]

    def count(who: str, questions: int) -> None:
        wb.app.state.help_limiter = Limiter()
        with psycopg.connect(wb.dsn) as conn:
            conn.execute("update help_daily set questions = %s where who = %s", (questions, who))

    async def refused(who: Wb) -> bool:
        r = await tell(who, "questions", question())
        assert r.status_code in (200, 429)
        return r.status_code == 429 and "today" in r.json()["error"]["message"]

    # One account's share of the day, which takes nothing from everyone's.
    asker = fake.sent("questions")[0]["user_id"]
    count(asker, DAILY_PER_ACCOUNT)
    assert await refused(bea)
    assert not await refused(wb)
    # Everyone's share, which doesn't stop the owner.
    count(asker, 0)
    assert not await refused(bea)
    count(EVERYONE, DAILY_QUESTIONS)
    assert await refused(bea)
    assert not await refused(wb)


async def test_a_service_that_is_down_is_not_asked_on_every_page(make_wb: WbFactory) -> None:
    wb, fake = await helped(make_wb)
    fake.status = 500
    for _ in range(3):
        assert (await wb.get("/api/help/config")).json() == {"enabled": True}
    assert len([r for r in fake.seen if r.url.path == "/v1/help/config"]) == 1
    codes = [(await wb.get(f"/api/help/{path}")).status_code for path in ["config", "static/widget.js"] * 60]
    assert codes[-2:] == [429, 429]


async def test_the_switch_is_saved_for_each_person(make_wb: WbFactory) -> None:
    wb, _ = await helped(make_wb)
    bea = await sign_up(wb)
    assert (await wb.get("/api/settings")).json()["help_assistant"] is True
    assert (await wb.send("PATCH", "/api/settings", {"help_assistant": False})).json()["help_assistant"] is False
    assert (await wb.get("/api/settings")).json()["help_assistant"] is False
    assert (await bea.get("/api/settings")).json()["help_assistant"] is True


async def test_the_pages_are_sent_when_the_service_has_another_revision(make_wb: WbFactory) -> None:
    wb, fake = await helped(make_wb)
    service: HelpService = wb.app.state.help
    fake.status = 500
    assert await service.sync() is False
    fake.status = None
    assert await service.sync() is True
    assert await service.sync() is True
    (body,) = fake.sent("docs")
    assert service.documents is not None and body == service.documents.body
    assert (body["section_url"], body["image_url"]) == ("/help/{slug}/{anchor}", "/api/help/media/{name}")
    name = next(iter(service.documents.images))
    assert (await wb.get(f"/api/help/media/{name}")).status_code == 200
    assert (await wb.get("/api/help/config")).json()["enabled"] is True


def test_the_pages_are_for_users_and_their_links_hold() -> None:
    documents = pages.build(ROOT)
    assert documents is not None
    found = {page["slug"]: page["markdown"] for page in documents.body["pages"]}
    assert set(found) == {page.slug for page in pages.PAGES}
    anchors = {slug: set(pages._anchors(text)) for slug, text in found.items()}
    for slug, text in found.items():
        assert "Implementation guide" not in text.split("\n", 1)[0]
        for match in pages._LINK.finditer(text):
            image, target = match[1], match[3]
            if image:
                assert target in documents.images, (slug, target)
            elif not target.startswith(("https://", "http://")):
                path, _, anchor = target.partition("#")
                there = path.removesuffix(".md") or slug
                assert there in found and (not anchor or anchor in anchors[there]), (slug, target)
    # The image holds every file the pages are made from.
    docker, ignored = (ROOT / "Dockerfile").read_text(), (ROOT / ".dockerignore").read_text()
    for source in {page.source for page in pages.PAGES}:
        assert source in docker, source
        assert source == "README.md" or f"!{source}" in ignored, source


def test_the_help_part_imports_nothing_from_the_mail_or_claude_code() -> None:
    forbidden = ("app.gmail", "app.runner", "app.fresh_start", "app.domain", "app.api.common", "app.core.stores")
    for path in [*(ROOT / "app" / "help").glob("*.py"), ROOT / "app" / "api" / "help.py"]:
        names = set()
        for node in ast.walk(ast.parse(path.read_text())):
            if isinstance(node, ast.Import):
                names |= {alias.name for alias in node.names}
            elif isinstance(node, ast.ImportFrom):
                assert node.level == 0, path
                names |= {node.module or ""} | {f"{node.module}.{alias.name}" for alias in node.names}
        assert not [n for n in names if n.startswith(forbidden)], path
        if path.parent.name == "help":  # the package takes nothing from the rest of the app at all
            assert not [n for n in names if n.startswith("app") and not n.startswith("app.help")], path
    # And loading it pulls none of them in by a side door.
    code = "import sys, app.help.service, app.help.pages, app.help.limits; print(*sorted(m for m in sys.modules if m.startswith('app')))"
    loaded = subprocess.run(
        [sys.executable, "-c", code], cwd=ROOT, capture_output=True, text=True, check=True
    ).stdout.split()
    assert all(name == "app" or name.startswith("app.help") for name in loaded), loaded
