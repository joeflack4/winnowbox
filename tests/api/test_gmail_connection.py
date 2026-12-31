"""Connecting one's own Gmail, against a fake Google: its token and revoke addresses, and a Gmail for each account.

Nothing here contacts Google. The fake checks what the real one would: the client, the one-time code, the redirect
address and that the verifier matches the S256 challenge. All people and mail are made up.
"""

from __future__ import annotations

import asyncio
import base64
import hashlib
import json
import logging
import uuid
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from dataclasses import dataclass, field
from datetime import timedelta
from typing import Any
from urllib.parse import parse_qs, urlsplit

import httpx
import pytest
import respx
import respx.router

from app.core import clock
from app.core.db import OWNER_ID
from app.core.gmail_oauth import GOOGLE, SCOPE
from app.core.token_box import MailboxKey, TokenBox, TokenBoxError
from app.gmail.fake import FakeGmail
from tests.api.test_isolation import sign_up
from tests.conftest import ORIGIN, Wb, WbFactory, patch
from tests.gmail.gmail_server import GmailServer
from tests.pgfixtures import system_connect

CLIENT = {"client_id": "1234567890-connect.apps.googleusercontent.com", "client_secret": "connect-secret-for-tests"}
TOKEN_KEY = base64.urlsafe_b64encode(bytes(range(32))).decode().rstrip("=")
ENV = {
    "WINNOWBOX_GMAIL_CONNECT": json.dumps({**CLIENT, "token_key": TOKEN_KEY}),
    "GMAIL_CONNECT": "1",
    "SIGNUPS_OPEN": "1",
}
ROBIN, SAM = "robin.tester@example.com", "sam.tester@example.com"


def b64(raw: bytes) -> str:
    return base64.urlsafe_b64encode(raw).decode().rstrip("=")


@dataclass
class Google:
    """The fake. As at the real one, a permission belongs to a mailbox and the client together: revoking any refresh
    token ends all of that mailbox's."""

    mailboxes: dict[str, GmailServer]
    scope: str = SCOPE
    revoke_status: int = 200
    codes: dict[str, tuple[str, str]] = field(default_factory=dict)
    refresh: dict[str, str] = field(default_factory=dict)
    access: dict[str, str] = field(default_factory=dict)
    ended: set[str] = field(default_factory=set)
    made: int = 0
    profile_works: bool = True
    hold: asyncio.Event | None = None

    def consent(self, url: str, address: str) -> dict[str, str]:
        """Somebody says yes on the consent page. Returns what Google adds to the callback address."""
        asked = {k: v[0] for k, v in parse_qs(urlsplit(url).query).items()}
        assert url.startswith(GOOGLE.auth + "?")
        assert asked["scope"] == SCOPE and asked["response_type"] == "code" and asked["access_type"] == "offline"
        assert asked["code_challenge_method"] == "S256" and asked["redirect_uri"] == f"{ORIGIN}/gmail/callback"
        assert CLIENT["client_secret"] not in url
        self.made += 1
        code = f"code-{self.made}"
        self.codes[code] = (address, asked["code_challenge"])
        self.ended.discard(address)
        return {"state": asked["state"], "code": code}

    def token(self, request: httpx.Request) -> httpx.Response:
        form = {k: v[0] for k, v in parse_qs(request.content.decode()).items()}
        refused = httpx.Response(400, json={"error": "invalid_grant"})
        if form.get("client_id") != CLIENT["client_id"] or form.get("client_secret") != CLIENT["client_secret"]:
            return httpx.Response(401, json={"error": "invalid_client"})
        self.made += 1
        answer = {"access_token": f"access-{self.made}", "expires_in": 3600, "token_type": "Bearer"}
        if form["grant_type"] == "refresh_token":
            address = self.refresh.get(form["refresh_token"], "")
            if not address or address in self.ended:
                return refused
        else:
            address, challenge = self.codes.pop(form["code"], ("", ""))
            good = b64(hashlib.sha256(form["code_verifier"].encode()).digest()) == challenge
            if not address or not good or form["redirect_uri"] != f"{ORIGIN}/gmail/callback":
                return refused
            answer |= {"refresh_token": f"refresh-{self.made}", "scope": self.scope}
            self.refresh[f"refresh-{self.made}"] = address
        self.access[str(answer["access_token"])] = address
        return httpx.Response(200, json=answer)

    def revoke(self, request: httpx.Request) -> httpx.Response:
        assert not request.url.query
        if self.revoke_status != 200:
            return httpx.Response(self.revoke_status)
        address = self.refresh.get(parse_qs(request.content.decode())["token"][0], "")
        if not address or address in self.ended:
            return httpx.Response(400, json={"error": "invalid_token"})
        self.ended.add(address)
        return httpx.Response(200)

    async def gmail(self, request: httpx.Request) -> httpx.Response:
        address = self.access.get(request.headers["authorization"].removeprefix("Bearer "), "")
        if not address or address in self.ended:
            return httpx.Response(401, json={"error": {"code": 401, "status": "UNAUTHENTICATED"}})
        if self.hold is not None:
            await self.hold.wait()
        if request.url.path.endswith("/profile"):
            if not self.profile_works:
                return httpx.Response(503)
            profile = await self.mailboxes[address].backend.profile()
            return httpx.Response(200, json={"emailAddress": address, "historyId": profile.history_id})
        return await self.mailboxes[address].handle(request)


@pytest.fixture
async def google() -> AsyncIterator[Google]:
    mailboxes = {}
    for address in (ROBIN, SAM):
        backend = FakeGmail(clock=clock.now)
        backend.add_message(f"only-{address[:3]}", from_owner=False, text="Hello", subject=f"Letter for {address}")
        mailboxes[address] = GmailServer(backend)
    fake = Google(mailboxes)
    with respx.mock(assert_all_called=False) as mock:
        mock.post(GOOGLE.token).mock(side_effect=fake.token)
        mock.post(GOOGLE.revoke).mock(side_effect=fake.revoke)
        mock.route(host="gmail.googleapis.com").mock(side_effect=fake.gmail)
        yield fake


@pytest.fixture
async def app(make_wb: WbFactory) -> Wb:
    return await make_wb(env=ENV)


async def rows(wb: Wb, sql: str) -> list[dict[str, Any]]:
    async with await system_connect(wb.dsn) as conn:
        return list(await (await conn.execute(sql)).fetchall())


async def back(person: Wb, google: Google, address: str) -> dict[str, str]:
    """To Google and back: what the callback page then has."""
    started = await person.post("/api/gmail/connection/start")
    assert started.status_code == 200, started.text
    return google.consent(started.json()["url"], address)


async def connect(person: Wb, google: Google, address: str) -> httpx.Response:
    return await person.post("/api/gmail/connection/finish", await back(person, google, address))


async def synced(person: Wb) -> str:
    r = await person.post("/api/sync", {"full": True})
    assert r.status_code == 200, r.text
    return r.text


async def state_of(person: Wb) -> str:
    return str((await person.get("/api/gmail/connection")).json()["state"])


async def test_connect_read_and_disconnect(app: Wb, google: Google, caplog: pytest.LogCaptureFixture) -> None:
    caplog.set_level(logging.DEBUG)
    ann = await sign_up(app, "ann@example.com")
    assert (await ann.get("/api/session")).json()["user"]["mailbox"] == "sample"
    trip = await back(ann, google, ROBIN)
    r = await ann.post("/api/gmail/connection/finish", trip)
    assert r.status_code == 200 and r.json()["state"] == "connected" and r.json()["address"] == ROBIN
    session = (await ann.get("/api/session")).json()
    assert session["user"]["mailbox"] == "gmail" and session["mode"] == {"gmail": "real", "runner": "disabled"}
    assert f"Letter for {ROBIN}" in await synced(ann)

    # In the database: nothing readable, and nothing that opens for somebody else.
    [row] = await rows(app, "select * from gmail_connections")
    token = next(iter(google.refresh))
    assert token.encode() not in bytes(row["sealed"]) and ROBIN.encode() not in bytes(row["sealed"])
    box = TokenBox(TOKEN_KEY)
    assert box.open(row["user_id"], bytes(row["sealed"])) == MailboxKey(token, ROBIN)
    with pytest.raises(TokenBoxError):
        box.open(uuid.uuid4(), bytes(row["sealed"]))
    exported = (await ann.get("/api/account/export")).text
    assert "sealed" not in exported and token not in exported

    gone = await ann.send("DELETE", "/api/gmail/connection")
    assert gone.status_code == 200 and gone.json() == {"revoked": True}
    assert google.ended == {ROBIN} and await rows(app, "select * from gmail_connections") == []
    assert (await ann.get("/api/session")).json()["user"]["mailbox"] == "sample"
    assert ROBIN not in (await ann.get("/api/inbox")).text
    for secret in (token, trip["code"], trip["state"], ROBIN, CLIENT["client_secret"], *google.access):
        assert secret not in "\n".join(r.getMessage() for r in caplog.records if r.name.startswith("winnowbox"))


async def test_a_trip_belongs_to_one_person_and_works_once(app: Wb, google: Google) -> None:
    ann, bob = await sign_up(app, "ann@example.com"), await sign_up(app, "bob@example.com")
    trip = await back(ann, google, ROBIN)
    finish = "/api/gmail/connection/finish"

    async def code_of(person: Wb, body: dict[str, str]) -> str:
        r = await person.post(finish, body)
        return "ok" if r.status_code == 200 else str(r.json()["error"]["code"])

    assert await code_of(bob, trip) == "gmail_connect_expired"  # somebody else's state
    assert await code_of(ann, {**trip, "state": "x" * 43}) == "gmail_connect_expired"
    assert (await ann.send("POST", finish, trip, headers={"X-CSRF-Token": "wrong"})).status_code == 403
    assert (await app.client.post(finish, json=trip, headers={"Origin": "https://evil.example"})).status_code == 403
    other = await back(ann, google, ROBIN)
    assert await code_of(ann, {"state": other["state"], "code": trip["code"]}) == "gmail_connect_expired"  # PKCE
    fresh = await back(ann, google, ROBIN)
    assert await code_of(ann, fresh) == "ok"
    assert await code_of(ann, fresh) == "gmail_connect_expired"  # used up
    late = await back(bob, google, SAM)
    clock.set_now(clock.now() + timedelta(minutes=11))
    assert await code_of(bob, late) == "gmail_connect_expired"


async def test_refused_or_without_the_permission_connects_nothing(app: Wb, google: Google) -> None:
    ann = await sign_up(app, "ann@example.com")
    trip = await back(ann, google, ROBIN)
    r = await ann.post("/api/gmail/connection/finish", {"state": trip["state"], "error": "access_denied"})
    assert r.status_code == 400 and r.json()["error"]["code"] == "gmail_connect_refused"
    google.scope = "openid"
    r = await connect(ann, google, ROBIN)
    assert r.status_code == 400 and r.json()["error"]["code"] == "gmail_permission_missing"
    assert await rows(app, "select * from gmail_connections") == []
    assert (await ann.get("/api/session")).json()["user"]["mailbox"] == "sample"


async def test_people_never_reach_each_others_mailbox(app: Wb, google: Google) -> None:
    ann, bob = await sign_up(app, "ann@example.com"), await sign_up(app, "bob@example.com")
    assert (await connect(ann, google, ROBIN)).status_code == 200
    taken = await connect(bob, google, ROBIN)
    assert taken.status_code == 409 and taken.json()["error"]["code"] == "gmail_in_use"
    assert f"Letter for {ROBIN}" in await synced(ann)  # and hers still works
    assert (await connect(bob, google, SAM)).status_code == 200
    his = await synced(bob)
    assert f"Letter for {SAM}" in his and ROBIN not in his
    assert SAM not in (await ann.get("/api/inbox")).text
    [a] = await rows(app, "select user_id from users u join gmail_connections c on c.user_id = u.id "
                          "where u.email = 'ann@example.com'")  # fmt: skip
    async with app.app.state.pool.connection(a["user_id"]) as conn:  # what a request can see at all
        assert len(await (await conn.execute("select 1 from gmail_connections")).fetchall()) == 1
    # The owner's mailbox is the deployed one, whatever others connect.
    assert (await app.get("/api/gmail/connection")).json()["available"] is False
    assert (await app.post("/api/gmail/connection/start")).status_code == 404
    assert (await app.send("DELETE", "/api/gmail/connection")).status_code == 404
    assert ROBIN not in (await app.get("/api/inbox")).text
    assert app.app.state.gmail is app.gmail
    assert all(r["user_id"] != OWNER_ID for r in await rows(app, "select user_id from gmail_connections"))


async def test_removed_at_google_then_connected_again(app: Wb, google: Google) -> None:
    ann = await sign_up(app, "ann@example.com")
    assert (await connect(ann, google, ROBIN)).status_code == 200
    await synced(ann)
    google.ended.add(ROBIN)  # removed on Google's account page, or expired
    # A 409, not a 5xx: only she can fix it, and a 5xx sets off the error alert. First Google's refusal, then the
    # answer while it is known.
    for r in (await ann.post("/api/sync", {"full": True}), await ann.get("/api/labels")):
        assert (r.status_code, r.json()["error"]["code"]) == (409, "gmail_unavailable")
    assert await state_of(ann) == "needs_reconnect"
    inbox = await ann.get("/api/inbox")  # never the sample mail instead
    assert inbox.json()["threads"] == {} and (await ann.get("/api/session")).json()["mode"]["gmail"] == "real"
    assert (await connect(ann, google, ROBIN)).status_code == 200
    assert await state_of(ann) == "connected" and f"Letter for {ROBIN}" in await synced(ann)
    # Twice while it works: still one row, and the newer token isn't ended with the older one.
    assert (await connect(ann, google, ROBIN)).status_code == 200
    assert google.ended == set() and len(await rows(app, "select 1 as x from gmail_connections")) == 1
    await synced(ann)
    # Another mailbox instead: the first one's permission ends, and nothing of it is left.
    assert (await connect(ann, google, SAM)).status_code == 200
    assert google.ended == {ROBIN} and ROBIN not in await synced(ann)


async def test_google_down_while_disconnecting_and_deleting_the_account(app: Wb, google: Google) -> None:
    ann = await sign_up(app, "ann@example.com")
    await connect(ann, google, ROBIN)
    google.revoke_status = 503
    assert (await ann.send("DELETE", "/api/gmail/connection")).json() == {"revoked": False}
    assert await rows(app, "select * from gmail_connections") == [] and await state_of(ann) == "not_connected"
    google.revoke_status = 200
    await connect(ann, google, ROBIN)
    r = await ann.post("/api/account/delete", {"password": "bea's own password"})
    assert r.status_code == 204, r.text
    assert google.ended == {ROBIN} and await rows(app, "select * from gmail_connections") == []


async def test_ai_stays_off_for_connected_mail(app: Wb, google: Google) -> None:
    ann = await sign_up(app, "ann@example.com")
    await connect(ann, google, ROBIN)
    await synced(ann)
    assert (await ann.get("/api/fresh-start")).json()["ai_available"] is False
    assert (await ann.get("/api/status")).json()["runner"]["state"] == "disabled"
    assert (await ann.post("/api/classify-all", {})).status_code >= 400
    assert await rows(app, "select 1 from runs where status <> 'failed'") == []


async def test_switched_off_or_paused(make_wb: WbFactory, google: Google) -> None:
    on = await make_wb(env=ENV)
    ann = await sign_up(on, "ann@example.com")
    await connect(ann, google, ROBIN)
    paused = await make_wb(env={**ENV, "GMAIL_CONNECT": "0"})
    cookies = dict(ann.client.cookies)
    ann.client = httpx.AsyncClient(transport=httpx.ASGITransport(app=paused.app), base_url=ORIGIN, cookies=cookies)
    assert (await ann.get("/api/session")).json()["user"]["mailbox"] == "sample"
    assert (await ann.post("/api/gmail/connection/start")).status_code == 404
    seen = (await ann.get("/api/gmail/connection")).json()
    assert seen["available"] is False and seen["state"] == "connected"
    assert (await ann.send("DELETE", "/api/gmail/connection")).json() == {"revoked": True}
    await ann.client.aclose()


async def test_disconnecting_wins_over_whatever_is_under_way(app: Wb, google: Google) -> None:
    ann = await sign_up(app, "ann@example.com")
    await connect(ann, google, ROBIN)
    connections = app.app.state.gmail_connections
    [row] = await rows(app, "select user_id from gmail_connections")
    # Another tab reads the row just before the disconnect, and answers after it.
    connections._known.clear()
    real, reading, go_on = app.app.state.pool.connection, asyncio.Event(), asyncio.Event()

    @asynccontextmanager
    async def slow(user_id: Any) -> AsyncIterator[Any]:
        async with real(user_id) as conn:
            yield conn
        if not reading.is_set():
            reading.set()
            await go_on.wait()

    patch(app.app.state.pool, "connection", slow)
    other_tab = asyncio.create_task(connections.current(row["user_id"]))
    await reading.wait()
    google.revoke_status = 503
    trip = await back(ann, google, SAM)
    gone, late = await asyncio.gather(
        ann.send("DELETE", "/api/gmail/connection"), ann.post("/api/gmail/connection/finish", trip)
    )
    assert gone.json() == {"revoked": False} and late.status_code == 400
    go_on.set()
    assert await other_tab is None and await state_of(ann) == "not_connected"
    assert await rows(app, "select 1 as x from gmail_connections") == []


async def test_a_permission_that_is_not_kept_is_ended_at_google(app: Wb, google: Google) -> None:
    ann = await sign_up(app, "ann@example.com")
    google.profile_works = False
    assert (await connect(ann, google, ROBIN)).status_code == 502
    assert google.ended == {ROBIN}
    google.profile_works = True

    async def broken(*_: Any) -> None:
        raise OSError

    patch(app.app.state.gmail_connections, "_save", broken)
    assert (await connect(ann, google, SAM)).status_code == 500
    assert google.ended == {ROBIN, SAM}


async def test_one_person_waiting_for_gmail_does_not_stop_the_owner(app: Wb, google: Google) -> None:
    ann = await sign_up(app, "ann@example.com")
    await connect(ann, google, ROBIN)
    await synced(ann)
    google.hold = asyncio.Event()
    waiting = [asyncio.create_task(ann.get(f"/api/threads/only-{ROBIN[:3]}")) for _ in range(12)]
    try:
        await asyncio.sleep(0.5)
        assert (await asyncio.wait_for(app.get("/api/status"), 5)).status_code == 200
    finally:
        google.hold.set()
    assert {r.status_code for r in await asyncio.gather(*waiting)} == {200}


async def test_connected_mail_is_never_kept_in_the_database(app: Wb, google: Google) -> None:
    ann = await sign_up(app, "ann@example.com")
    await connect(ann, google, ROBIN)
    assert (await ann.send("PATCH", "/api/settings", {"keep_mail_on_server": True})).status_code == 422
    await synced(ann)
    assert await rows(app, "select 1 as x from threads_cache") == []


async def test_another_gmail_is_asked_about_the_hosted_ai_again(app: Wb, google: Google) -> None:
    """What was agreed to is cleared whenever the mailbox changes, so a second Gmail never inherits it."""
    ann = await sign_up(app, "ann@example.com")

    async def agree() -> None:
        await rows(
            app,
            "insert into ai_agreements (user_id, version, agreed_at) select id, 'v', now() from users"
            " where email = 'ann@example.com' returning 1",
        )

    await agree()
    await connect(ann, google, ROBIN)
    assert await rows(app, "select 1 from ai_agreements") == []
    await agree()
    assert (await ann.send("DELETE", "/api/gmail/connection")).status_code == 200
    assert await rows(app, "select 1 from ai_agreements") == []
