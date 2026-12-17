"""``app.core.lifecycle.shutdown`` closes the Gmail client when it can be closed."""

from __future__ import annotations

from fastapi import FastAPI

from app.core.lifecycle import shutdown
from app.gmail.fake import FakeGmail
from tests.gmail.conftest import fixed_clock, make_real
from tests.gmail.gmail_server import GmailServer


class Closable:
    closed = False

    async def aclose(self) -> None:
        self.closed = True


class Broken:
    async def aclose(self) -> None:
        raise RuntimeError("boom")


async def test_shutdown_closes_a_client_that_has_aclose() -> None:
    app = FastAPI()
    app.state.gmail = client = Closable()
    await shutdown(app)
    assert client.closed and app.state.gmail is None


async def test_shutdown_closes_the_real_clients_own_http_connection() -> None:
    real = make_real(GmailServer(FakeGmail(clock=fixed_clock)))
    app = FastAPI()
    app.state.gmail = real
    await shutdown(app)
    assert real._http.is_closed


async def test_shutdown_leaves_an_injected_http_client_open() -> None:
    import httpx

    http = httpx.AsyncClient()
    app = FastAPI()
    app.state.gmail = make_real(GmailServer(FakeGmail(clock=fixed_clock)), http=http)
    await shutdown(app)
    assert not http.is_closed
    await http.aclose()


async def test_shutdown_tolerates_clients_without_aclose_and_failing_ones() -> None:
    for gmail in (FakeGmail(clock=fixed_clock), None, Broken()):
        app = FastAPI()
        app.state.gmail = gmail
        app.state.runner = object()
        await shutdown(app)
        assert app.state.gmail is None and app.state.runner is None
