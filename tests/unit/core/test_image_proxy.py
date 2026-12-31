"""Ticket 113: the image proxy fetches addresses a stranger chose. A local stand-in plays the web server."""

from __future__ import annotations

import asyncio
import socket
import time
from collections.abc import AsyncIterator
from concurrent.futures import ThreadPoolExecutor
from uuid import uuid4

import pytest

from app.core import image_proxy
from app.core.image_proxy import Fetcher, ImageRefused, Tokens, is_public

PNG = b"\x89PNG\r\n\x1a\n" + b"0" * 32
PUBLIC = "93.184.216.34"
#: What each made-up name resolves to.
NAMES = {
    "images.example.com": [PUBLIC],
    "internal.example.com": ["10.0.0.5"],
    "mixed.example.com": [PUBLIC, "127.0.0.1"],
}


def test_only_public_addresses_are_allowed() -> None:
    for bad in (
        "127.0.0.1", "0.0.0.0", "10.1.2.3", "172.16.0.1", "192.168.1.1", "169.254.169.254", "100.64.0.1",  # noqa: S104
        "224.0.0.1", "240.0.0.1", "255.255.255.255", "168.63.129.16", "::1", "::", "fe80::1", "fe80::1%en0",
        "fc00::1", "fd00:ec2::254", "ff02::1", "::ffff:127.0.0.1", "::ffff:169.254.169.254", "::ffff:8.8.8.8",
        "64:ff9b::a9fe:a9fe", "2002:7f00:1::", "2001:0:4136:e378:8000:63bf:3fff:fdd2", "not-an-address",
    ):  # fmt: skip
        assert not is_public(bad), bad
    assert is_public(PUBLIC) and is_public("8.8.8.8") and is_public("2606:4700:4700::1111")


def _reply(status: str, headers: dict[str, str], body: bytes = b"") -> bytes:
    lines = [f"HTTP/1.1 {status}", *(f"{k}: {v}" for k, v in headers.items()), "Connection: close"]
    return "\r\n".join(lines).encode() + b"\r\n\r\n" + body


def _image(body: bytes = PNG, kind: str = "image/png") -> bytes:
    return _reply("200 OK", {"Content-Type": kind, "Content-Length": str(len(body)), "Set-Cookie": "a=b"}, body)


def _to(where: str) -> bytes:
    return _reply("302 Found", {"Location": where, "Set-Cookie": "a=b", "Content-Length": "0"})


ROUTES = {
    "/ok": _image(),
    "/jpeg-said-png": _image(b"\xff\xd8\xff" + b"0" * 20),
    "/hop": _to("/ok"),
    "/loop": _to("/loop"),
    "/to-internal": _to("http://internal.example.com/secret"),
    "/to-metadata": _to("http://169.254.169.254/latest/meta-data/"),
    "/to-file": _to("file:///etc/passwd"),
    "/svg": _image(b"<svg xmlns='http://www.w3.org/2000/svg'/>", "image/svg+xml"),
    "/html-as-image": _image(b"<!DOCTYPE html><script>x()</script>"),
    "/html": _image(PNG, "text/html"),
    "/huge": _reply("200 OK", {"Content-Type": "image/png", "Content-Length": "999999999"}, PNG),
    "/endless": _reply("200 OK", {"Content-Type": "image/png"}, PNG + b"0" * 2000),
}


@pytest.fixture
async def web() -> AsyncIterator[tuple[Fetcher, list[str], list[tuple[str, int]]]]:
    """A fetcher whose connections end at the stand-in, the requests it got, and the addresses dialled."""
    requests: list[str] = []
    dialled: list[tuple[str, int]] = []

    async def serve(reader: asyncio.StreamReader, writer: asyncio.StreamWriter) -> None:
        head = (await reader.readuntil(b"\r\n\r\n")).decode()
        requests.append(head)
        path = head.split(" ")[1].split("?")[0]
        if path == "/slow":
            await asyncio.sleep(1)
        writer.write(ROUTES.get(path, _reply("404 Not Found", {"Content-Length": "0"})))
        writer.close()

    server = await asyncio.start_server(serve, "127.0.0.1", 0)
    port = server.sockets[0].getsockname()[1]

    async def resolve(host: str, _: int) -> list[str]:
        return NAMES.get(host, [host])  # an address written as a number "resolves" to itself

    def dial(address: str, wanted: int) -> tuple[str, int]:
        dialled.append((address, wanted))
        return "127.0.0.1", port

    yield Fetcher(resolve=resolve, dial=dial, deadline=0.5), requests, dialled
    server.close()


async def test_a_picture_is_fetched_from_the_checked_address_with_nothing_about_the_person(web) -> None:  # type: ignore[no-untyped-def]
    fetcher, requests, dialled = web
    me = uuid4()
    assert await fetcher.fetch(me, "http://images.example.com/hop?id=1") == ("image/png", PNG)
    assert (await fetcher.fetch(me, "http://images.example.com/jpeg-said-png"))[0] == "image/jpeg"
    assert set(dialled) == {(PUBLIC, 80)} and len(dialled) == 3  # the address that was checked, each time
    for head in requests:
        names = {line.split(":")[0].lower() for line in head.splitlines()[1:] if line}
        assert names == {"host", "user-agent", "accept", "accept-encoding", "connection"}


async def test_what_is_refused(web, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture) -> None:  # type: ignore[no-untyped-def]
    fetcher, _, dialled = web
    me = uuid4()
    caplog.set_level("DEBUG", logger="winnowbox")

    async def why(url: str) -> str:
        with pytest.raises(ImageRefused) as refused:
            await fetcher.fetch(me, url)
        return str(refused.value)

    for url, reason in (
        ("file:///etc/passwd", "scheme"),
        ("ftp://images.example.com/ok", "scheme"),
        ("data:image/png;base64,AAAA", "scheme"),
        ("http://user:pw@images.example.com/ok", "url"),
        ("http://images.example.com:8080/ok", "port"),
        ("http://internal.example.com/ok", "address"),
        ("http://mixed.example.com/ok", "address"),
        ("http://127.0.0.1/ok", "address"),
        ("http://[::1]/ok", "address"),
        ("http://[::ffff:10.0.0.1]/ok", "address"),
    ):
        assert await why(url) == reason, url
    assert dialled == []  # nothing was connected to
    for path, reason in (
        ("/loop", "redirects"),
        ("/to-internal", "address"),
        ("/to-metadata", "address"),
        ("/to-file", "scheme"),
        ("/svg", "type"),
        ("/html-as-image", "type"),
        ("/html", "type"),
        ("/huge", "size"),
        ("/slow", "slow"),
        ("/missing?secret-tracking-id", "status"),
    ):
        assert await why(f"http://images.example.com{path}") == reason, path
    assert all(address == PUBLIC for address, _ in dialled)
    monkeypatch.setattr(image_proxy, "MAX_BYTES", 1000)
    assert await why("http://images.example.com/endless") == "size"  # no length given: counted as it arrives
    fetcher.limits.most = 0
    assert await why("http://images.example.com/ok") == "busy"
    assert "secret-tracking-id" not in caplog.text


def test_a_token_is_one_persons_and_runs_out() -> None:
    tokens, me = Tokens("k" * 40), uuid4()
    token = tokens.seal(me, {"u": "http://images.example.com/ok?id=abc"}, now=1000)
    assert tokens.open(me, token, now=1000) == {"u": "http://images.example.com/ok?id=abc"}
    assert "example" not in token
    assert tokens.seal(me, {"u": "http://images.example.com/ok?id=abc"}, now=1001) == token  # the same HTML again
    for who, value, when in (
        (uuid4(), token, 1000),
        (me, token[:-4] + "AAAA", 1000),
        (me, "nonsense", 1000),
        (me, token, 1000 + Tokens.LIFE + 2),
    ):
        with pytest.raises(ImageRefused):
            tokens.open(who, value, now=when)
    with pytest.raises(ImageRefused):
        Tokens("j" * 40).open(me, token, now=1000)


async def test_only_so_many_fetches_run_at_once(web, monkeypatch: pytest.MonkeyPatch) -> None:  # type: ignore[no-untyped-def]
    fetcher, requests, _ = web
    fetcher.limits = image_proxy.Limits(8, 1, 600)
    monkeypatch.setattr(image_proxy, "WAIT", 0.1)
    me = uuid4()
    first, second = await asyncio.gather(
        fetcher.fetch(me, "http://images.example.com/slow"),
        fetcher.fetch(me, "http://images.example.com/ok"),
        return_exceptions=True,
    )
    assert str(first) == "slow" and str(second) == "busy" and len(requests) == 1


async def test_slow_name_lookups_do_not_hold_up_other_work(monkeypatch: pytest.MonkeyPatch) -> None:
    def slow(*_: object, **__: object) -> list[object]:
        time.sleep(0.3)
        return []

    loop = asyncio.get_running_loop()
    loop.set_default_executor(ThreadPoolExecutor(max_workers=1))  # what signing in shares
    monkeypatch.setattr(socket, "getaddrinfo", slow)
    lookups = [asyncio.create_task(image_proxy._resolve("slow.example.com", 80)) for _ in range(8)]
    await asyncio.sleep(0.05)
    started = time.perf_counter()
    await asyncio.to_thread(lambda: None)
    assert time.perf_counter() - started < 0.2
    await asyncio.gather(*lookups)
