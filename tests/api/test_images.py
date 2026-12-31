"""Ticket 113: pictures shown because of their sender stop loading when the person says stop."""

from __future__ import annotations

import asyncio
import re
import time
from uuid import UUID

from app.core.image_proxy import Fetcher
from tests.api.test_isolation import sign_up
from tests.conftest import Wb, WbFactory
from tests.pgfixtures import system_connect

SENDER = "shop@example.com"


class _Fetcher:
    def __init__(self) -> None:
        self.asked: list[str] = []

    async def fetch(self, user_id: UUID, url: str) -> tuple[str, bytes]:
        self.asked.append(url)
        return "image/png", b"\x89PNG\r\n\x1a\n"


async def _pictures(wb: Wb, path: str = "/api/threads/t19") -> list[str]:
    body = (await wb.get(path)).json()
    html = body["messages"][0]["formatted"]["html"] if "messages" in body else body["html"]
    return re.findall(r'src="([^"]*)"', html)


async def test_stop_always_showing_reaches_copies_already_made(make_wb: WbFactory) -> None:
    wb = await make_wb()
    fetcher = wb.app.state.image_fetcher = _Fetcher()
    assert len(await _pictures(wb)) == 1  # only the picture inside the email
    once = (await _pictures(wb, "/api/messages/m_t19_1/formatted?images=true"))[1]
    assert (await wb.send("POST", "/api/image-senders", {"sender": SENDER, "allowed": True})).status_code == 200
    standing = (await _pictures(wb))[1]
    assert standing != once and (await wb.get(standing)).status_code == 200
    assert (await wb.send("POST", "/api/image-senders", {"sender": SENDER, "allowed": False})).status_code == 200
    fetcher.asked.clear()
    assert (await wb.get(standing)).status_code == 404 and fetcher.asked == []  # an old copy loads nothing
    assert (await wb.get(once)).status_code == 200  # Show images, asked for once, still works


async def test_senders_allowed_at_the_same_moment_are_all_kept(wb: Wb) -> None:
    names = [f"news{n}@example.com" for n in range(8)]
    answers = await asyncio.gather(
        *(wb.send("POST", "/api/image-senders", {"sender": name, "allowed": True}) for name in names)
    )
    assert [a.status_code for a in answers] == [200] * len(names)
    async with await system_connect(wb.dsn) as conn:  # the app's own pool has no owner login when split
        cur = await conn.execute("select value from settings where key = 'image_senders'")
        [row] = await cur.fetchall()
    assert sorted(row["value"]) == names


async def test_slow_pictures_hold_up_nobody_else(make_wb: WbFactory) -> None:
    owner = await make_wb(env={"SIGNUPS_OPEN": "1"})
    other = await sign_up(owner)
    await owner.send("POST", "/api/image-senders", {"sender": SENDER, "allowed": True})
    picture = (await _pictures(owner))[1]  # shown because of the sender, so each request looks that up first
    fetcher = owner.app.state.image_fetcher = Fetcher()
    arrived = asyncio.Event()

    async def slow(url: str) -> tuple[str, bytes]:
        await arrived.wait()
        return "image/png", b"\x89PNG\r\n\x1a\n"

    fetcher._follow = slow  # type: ignore[method-assign]
    pictures = [asyncio.create_task(owner.get(picture)) for _ in range(14)]
    await asyncio.sleep(1)
    refused = [t.result() for t in pictures if t.done()]
    assert [r.status_code for r in refused] == [429] * 4  # ten are held: four running, six waiting
    started = time.perf_counter()
    for wb in (other, owner):
        assert (await asyncio.wait_for(wb.get("/api/inbox"), 3)).status_code == 200
    assert time.perf_counter() - started < 2
    arrived.set()
    codes = [(await t).status_code for t in pictures]
    assert sorted(codes) == [200] * 10 + [429] * 4


async def test_pictures_inside_emails_are_limited(wb: Wb) -> None:
    source = (await _pictures(wb))[0]
    now = most = 0

    async def slow(message_id: str, content_id: str) -> tuple[str, bytes]:
        nonlocal now, most
        now += 1
        most = max(most, now)
        await asyncio.sleep(0.05)
        now -= 1
        return "image/png", b"\x89PNG\r\n\x1a\n"

    wb.app.state.gmail.inline_image = slow
    answers = await asyncio.gather(*(wb.get(source) for _ in range(9)))
    assert sorted(a.status_code for a in answers) == [200] * 6 + [429] * 3 and most == 2
    wb.app.state.inline_limits.most = 6  # as many as were let in: the next is over the limit for the period
    assert (await wb.get(source)).status_code == 429
