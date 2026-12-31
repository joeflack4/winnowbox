"""Ticket 113: pictures shown because of their sender stop loading when the person says stop."""

from __future__ import annotations

import asyncio
import re
from uuid import UUID

from tests.conftest import Wb, WbFactory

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
    async with wb.app.state.pool.system() as conn:
        cur = await conn.execute("select value from settings where key = 'image_senders'")
        [row] = await cur.fetchall()
    assert sorted(row["value"]) == names
