"""Routes for pictures in emails (ticket 113): the formatted message, the image proxy, and the senders whose
pictures a person has chosen to always see.

Nothing here keeps a message or a picture. The list of senders is one row of the person's own settings.
"""

from __future__ import annotations

import logging
from typing import Annotated
from uuid import UUID

from fastapi import Path, Query, Request, Response
from psycopg.types.json import Jsonb

from app.api import schemas as s
from app.api.common import Conn, Gm, IdemKey, answer, idempotent, release, require_gmail, session_router, stored
from app.core import clock
from app.core.config import get_config
from app.core.errors import ApiError
from app.core.idempotency import StoredResponse
from app.core.image_proxy import MAX_BYTES, Fetcher, ImageRefused, Tokens, raster_type
from app.domain.formatted import MAX_HTML_CHARS, authenticated_sender, sanitize, sender_address
from app.domain.models import GmailMessage

logger = logging.getLogger("winnowbox.images")

router = session_router()

_KEY = "image_senders"
MAX_SENDERS = 500


def _tokens(request: Request) -> Tokens:
    state = request.app.state
    if getattr(state, "image_tokens", None) is None:
        state.image_tokens = Tokens(state.config.core.session_key)
    tokens: Tokens = state.image_tokens
    return tokens


def _fetcher(request: Request) -> Fetcher:
    state = request.app.state
    if getattr(state, "image_fetcher", None) is None:
        standin = state.config.image_standin_url
        state.image_fetcher = Fetcher() if standin is None else _standin_fetcher(standin)
    fetcher: Fetcher = state.image_fetcher
    return fetcher


def _standin_fetcher(url: str) -> Fetcher:
    """Tests and demos (test hooks only): names under ``example.com`` are served by a local stand-in, and no
    other name is looked up, so nothing outside this computer is ever contacted."""
    port = int(url.rsplit(":", 1)[1])

    async def resolve(host: str, _: int) -> list[str]:
        return ["93.184.216.34"] if host.endswith(".example.com") else []

    return Fetcher(resolve=resolve, dial=lambda _a, _p: ("127.0.0.1", port))


async def allowed_senders(conn: Conn) -> list[str]:
    cur = await conn.execute("select value from settings where key = %s", (_KEY,))
    row = await cur.fetchone()
    return [str(v) for v in row["value"]] if row else []


def formatted_body(
    request: Request, message: GmailMessage, senders: list[str], *, show: bool = False
) -> s.FormattedBody | None:
    """The message's HTML made safe, or ``None`` when it has none (or far too much)."""
    source = message.html
    if not source or len(source) > MAX_HTML_CHARS:
        return None
    user_id: UUID = request.state.user.id
    tokens = _tokens(request)
    now = clock.now().timestamp()
    sender = sender_address(message.from_)
    allowed = sender is not None and sender in senders
    authentic = authenticated_sender(message)
    show = show or (allowed and authentic)

    def address(what: dict[str, str]) -> str:
        return f"/api/mail-image?t={tokens.seal(user_id, what, now=now)}"

    html, blocked = sanitize(
        source,
        inline=lambda content_id: address({"m": message.id, "c": content_id}),
        remote=(lambda url: address({"u": url})) if show else None,
    )
    return s.FormattedBody(
        html=html,
        blocked_images=blocked,
        images_shown=show,
        sender=sender,
        sender_allowed=allowed,
        can_allow_sender=sender is not None and authentic,
    )


@router.get(
    "/messages/{id}/formatted",
    operation_id="getFormattedMessage",
    tags=["threads"],
    response_model=s.FormattedBody,
)
async def get_formatted(
    id: Annotated[str, Path(pattern=r"^[\w-]{1,128}$")], request: Request, conn: Conn, gmail: Gm, images: bool = False
) -> Response:
    """One message's formatted text, read from Gmail now. ``images=true`` is the Show images button."""
    senders = await allowed_senders(conn)
    await release(conn)
    body = formatted_body(request, await gmail.get_message(id), senders, show=images)
    if body is None:
        raise ApiError(404, "not_found", "That message has no formatted text")
    return answer(body, headers={"Cache-Control": "no-store"})


@router.post("/image-senders", operation_id="setImageSender", tags=["threads"], response_model=s.ImageSender)
async def set_sender(request: Request, body: s.ImageSender, conn: Conn, key: IdemKey = None) -> Response:
    """Always show pictures from this address, or stop. They still need Gmail's authentication check to pass."""

    async def handler() -> StoredResponse:
        sender = sender_address(body.sender)
        if sender is None or sender != body.sender.lower():
            raise ApiError(422, "validation_error", "That isn't an email address")
        senders = [x for x in await allowed_senders(conn) if x != sender]
        if body.allowed:
            if len(senders) >= MAX_SENDERS:
                raise ApiError(422, "validation_error", "That's too many senders. Stop showing some first.")
            senders.append(sender)
        await conn.execute(
            "insert into settings (key, value) values (%s, %s) "
            "on conflict (user_id, key) do update set value = excluded.value, updated_at = now()",
            (_KEY, Jsonb(senders)),
        )
        return stored(s.ImageSender(sender=sender, allowed=body.allowed))

    return await idempotent(request, conn, key, handler)


@router.get("/mail-image", operation_id="getMailImage", tags=["threads"], response_class=Response)
async def mail_image(request: Request, t: Annotated[str, Query(max_length=12000)]) -> Response:
    """One picture of a shown message: from inside the email, or fetched by the server for the person."""
    user_id: UUID = request.state.user.id
    try:
        what = _tokens(request).open(user_id, t, now=clock.now().timestamp())
        if "u" in what:
            kind, data = await _fetcher(request).fetch(user_id, what["u"])
        else:
            gmail = require_gmail(request, get_config(request))
            _, data = await gmail.inline_image(what["m"], what["c"])
            found = raster_type(data[:16])
            if found is None or len(data) > MAX_BYTES:
                raise ImageRefused("type")
            kind = found
    except ImageRefused as exc:
        logger.info("image not shown: %s", exc)  # never the address
        if str(exc) == "busy":
            raise ApiError(429, "rate_limited", "Too many pictures at once", headers={"Retry-After": "30"}) from None
        raise ApiError(404, "not_found", "That picture isn't available") from None
    return Response(
        data,
        media_type=kind,
        headers={
            "Cache-Control": "private, no-store",
            "Content-Disposition": "inline",
            "Content-Security-Policy": "default-src 'none'; sandbox",
            "Cross-Origin-Resource-Policy": "same-origin",
            "X-Content-Type-Options": "nosniff",
        },
    )
