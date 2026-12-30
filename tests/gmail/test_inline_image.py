"""Ticket 113: a picture inside an email is found by its Content-ID and read as an attachment."""

from __future__ import annotations

import base64

import httpx
import pytest

from app.gmail.base import GmailNotFound
from app.gmail.real import RealGmail

PNG = b"\x89PNG\r\n\x1a\nxxxx"


def _part(mime: str, cid: str) -> dict[str, object]:
    return {
        "mimeType": mime,
        "headers": [{"name": "Content-ID", "value": f"<{cid}>"}],
        "body": {"attachmentId": "a1", "size": 12},
    }


async def test_inline_image_reads_only_the_named_image_part() -> None:
    def answer(request: httpx.Request) -> httpx.Response:
        if request.url.path.endswith("/attachments/a1"):
            return httpx.Response(200, json={"data": base64.urlsafe_b64encode(PNG).decode().rstrip("=")})
        return httpx.Response(
            200, json={"payload": {"parts": [_part("text/html", "page"), _part("image/png", "logo")]}}
        )

    async with httpx.AsyncClient(transport=httpx.MockTransport(answer)) as http:
        gmail = RealGmail(
            client_id="c", client_secret="s", refresh_token="r", address="me@example.com", http=http,
            token_refresher=lambda: ("token", 4e12),
        )  # fmt: skip
        assert await gmail.inline_image("m1", "logo") == ("image/png", PNG)
        for wrong in ("page", "other"):
            with pytest.raises(GmailNotFound):
                await gmail.inline_image("m1", wrong)
