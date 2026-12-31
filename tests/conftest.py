"""Fixtures for the API tests (owner: WP5): a running app on a throwaway database, a signed-in client.

``make_wb(...)`` builds the real app (``create_app``) with its real start-up (migrations, seeds), the
fake mailbox and the fake runner, and gives back a ``Wb`` whose helpers add the cookie, Origin, CSRF
token and a new Idempotency-Key the way the browser does.

``TEST_LOGINS=split pytest tests/api/...`` runs the same tests with separate database logins
(docs/runbooks/separate-db-logins.md), as does ``make_wb(logins="split")``.
"""

from __future__ import annotations

import json
import os
import uuid
from collections.abc import AsyncIterator, Awaitable, Callable, Iterator
from contextlib import AsyncExitStack
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import httpx
import pytest
from fastapi import FastAPI

from app.core import clock
from app.core.auth import hash_agent_token, hash_password
from app.core.migrate import migrate
from app.gmail.fake import FakeGmail
from app.gmail.fixtures import label_id
from app.main import create_app
from tests.pgfixtures import add_db_logins, system_connect

OWNER_EMAIL = "owner@example.com"
PASSWORD = "correct horse"
AGENT_TOKEN = "agent-token-for-tests"
ORIGIN = "http://localhost:8000"


@dataclass
class Wb:
    """A running app and a client. ``gmail`` is the fake mailbox when the app has one."""

    app: FastAPI
    client: httpx.AsyncClient
    gmail: FakeGmail | None
    dsn: str
    csrf: str = ""
    headers: dict[str, str] = field(default_factory=lambda: {"Origin": ORIGIN})

    async def login(self) -> None:
        r = await self.client.post(
            "/api/login", json={"email": OWNER_EMAIL, "password": PASSWORD}, headers={"Origin": ORIGIN}
        )
        assert r.status_code == 204, r.text
        self.csrf = (await self.client.get("/api/session")).json()["csrf_token"]

    def write_headers(self, key: str | None = None) -> dict[str, str]:
        return {"Origin": ORIGIN, "X-CSRF-Token": self.csrf, "Idempotency-Key": key or str(uuid.uuid4())}

    async def get(self, path: str, **kw: Any) -> httpx.Response:
        return await self.client.get(path, **kw)

    async def send(
        self, method: str, path: str, body: Any = None, *, key: str | None = None, headers: dict[str, str] | None = None
    ) -> httpx.Response:
        h = {**self.write_headers(key), **(headers or {})}
        h = {k: v for k, v in h.items() if v != ""}
        if body is None:
            return await self.client.request(method, path, headers=h)
        return await self.client.request(method, path, json=body, headers=h)

    async def post(self, path: str, body: Any = None, **kw: Any) -> httpx.Response:
        return await self.send("POST", path, {} if body is None else body, **kw)

    async def agent(self, method: str, path: str, body: Any = None, token: str = AGENT_TOKEN) -> httpx.Response:
        h = {"Authorization": f"Bearer {token}"}
        if body is None:
            return await self.client.request(method, path, headers=h)
        return await self.client.request(method, path, json=body, headers=h)

    def lid(self, name: str) -> str:
        """The fixture label's ID."""
        return label_id(name)

    async def inbox(self) -> dict[str, Any]:
        r = await self.get("/api/inbox")
        assert r.status_code == 200, r.text
        data: dict[str, Any] = r.json()
        return data

    async def action_id(self, key: str) -> str:
        actions = (await self.get("/api/actions")).json()
        return str(next(a["id"] for a in actions if a["key"] == key))


WbFactory = Callable[..., Awaitable[Wb]]


@pytest.fixture
async def make_wb(fresh_db: str, monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> AsyncIterator[WbFactory]:
    """Factory: ``await make_wb(gmail_mode="demo", runner_mode="demo", test_hooks=False, login=True, **env)``."""
    stack = AsyncExitStack()
    web = tmp_path / "web"
    web.mkdir()

    async def build(
        *,
        gmail_mode: str = "demo",
        runner_mode: str | None = None,
        test_hooks: bool = False,
        login: bool = True,
        real_fake_gmail: bool = False,
        env: dict[str, str] | None = None,
        logins: str | None = None,
    ) -> Wb:
        core = {
            "password_hash": hash_password(PASSWORD, n=2**4),
            "session_key": "k" * 40,
            "owner_email": OWNER_EMAIL,
            "agent_token_hash": hash_agent_token(AGENT_TOKEN),
        }
        values = {
            "DATABASE_URL": fresh_db,
            "WINNOWBOX_CORE": json.dumps(core),
            "GMAIL_MODE": gmail_mode,
            "RUNNER_MODE": runner_mode or ("demo" if gmail_mode == "demo" else "disabled"),
            "PUBLIC_BASE_URL": ORIGIN,
            "TEST_HOOKS": "1" if test_hooks else "0",
            **(env or {}),
        }
        if (logins or os.environ.get("TEST_LOGINS")) == "split":
            async with await system_connect(fresh_db) as conn:
                await migrate(conn)
            values["DATABASE_REQUEST_URL"], values["DATABASE_AUTH_URL"] = add_db_logins(fresh_db)
            values["DATABASE_OWNER_URL"] = values.pop("DATABASE_URL")  # test hooks and looking at results
            monkeypatch.delenv("DATABASE_URL", raising=False)
        for name in (
            "WINNOWBOX_GMAIL",
            "WINNOWBOX_CLAUDE",
            "WINNOWBOX_GOOGLE",
            "K_SERVICE",
            "HELP_URL",
            "HELP_APP_KEY",
        ):
            monkeypatch.delenv(name, raising=False)
        for k, v in values.items():
            monkeypatch.setenv(k, v)
        app = create_app(web_dist=web)
        await stack.enter_async_context(app.router.lifespan_context(app))
        if real_fake_gmail:  # real mode, with the fake standing in for Google
            app.state.gmail = FakeGmail(clock=clock.now)
        transport = httpx.ASGITransport(app=app, raise_app_exceptions=False)
        client = await stack.enter_async_context(httpx.AsyncClient(transport=transport, base_url=ORIGIN))
        gmail = app.state.gmail if isinstance(app.state.gmail, FakeGmail) else None
        wb = Wb(app=app, client=client, gmail=gmail, dsn=fresh_db)
        if login:
            await wb.login()
        return wb

    yield build
    clock.set_now(None)
    await stack.aclose()


@pytest.fixture
async def wb(make_wb: WbFactory) -> Wb:
    """The default app: demo Gmail, demo runner, signed in."""
    return await make_wb()


_PATCHED: list[tuple[Any, str, Any, bool]] = []


def patch(obj: Any, name: str, value: Any) -> None:
    """Replace an attribute (a method of a fake, a module's clock) until the test ends."""
    had = name in getattr(obj, "__dict__", {})
    _PATCHED.append((obj, name, getattr(obj, name, None), had))
    setattr(obj, name, value)


@pytest.fixture(autouse=True)
def _undo_patches() -> Iterator[None]:
    yield
    while _PATCHED:
        obj, name, old, had = _PATCHED.pop()
        if had:
            setattr(obj, name, old)
        else:
            delattr(obj, name)
