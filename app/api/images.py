"""Routes for pictures in emails (ticket 113): the formatted message, the image proxy, and the senders whose
pictures a person has chosen to always see.

Nothing here keeps a message or a picture. The list of senders is one row of the person's own settings.
"""

from __future__ import annotations

import asyncio
import logging
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from functools import partial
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
from app.core.image_proxy import MAX_BYTES, Fetcher, ImageRefused, Limits, Tokens, raster_type
from app.domain.formatted import TooComplex, authenticated_sender, sanitize, sender_address
from app.domain.models import GmailMessage, MessageText
from app.domain.text import message_text

logger = logging.getLogger("winnowbox.images")

router = session_router()

_KEY = "image_senders"
MAX_SENDERS = 500
#: Reading a stranger's HTML takes CPU, so it happens here, a couple at a time, and never on the event loop.
_PARSING = ThreadPoolExecutor(max_workers=2, thread_name_prefix="mail-html")
#: Pictures inside emails, each a read of the whole message from Gmail: at once for all and per person, and in all.
INLINE_AT_ONCE, INLINE_EACH, INLINE_MOST = 4, 2, 200
#: Running and waiting. With the proxy's (16 in all, 10 each) well under the 40 requests a server holds at once.
INLINE_HELD, INLINE_HELD_EACH = 8, 6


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


def _inline_limits(request: Request) -> Limits:
    state = request.app.state
    if getattr(state, "inline_limits", None) is None:
        state.inline_limits = Limits(
            INLINE_AT_ONCE, INLINE_EACH, INLINE_MOST, held=INLINE_HELD, held_each=INLINE_HELD_EACH
        )
    limits: Limits = state.inline_limits
    return limits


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


def _formatted(
    tokens: Tokens, user_id: UUID, message: GmailMessage, senders: list[str], show: bool
) -> s.FormattedBody | None:
    """The message's HTML made safe, or ``None`` when it has none. Raises ``TooComplex``."""
    source = message.html
    if not source:
        return None
    now = clock.now().timestamp()
    sender = sender_address(message.from_raw or message.from_)
    allowed = sender is not None and sender in senders
    authentic = authenticated_sender(message)
    # Pictures shown because of the sender are asked for with the sender's name, and the proxy checks again
    # that it is still allowed: a copy of the message kept somewhere loads nothing after "Stop".
    standing = {"s": sender} if sender is not None and allowed and authentic else {}
    show = show or bool(standing)

    def address(what: dict[str, str]) -> str:
        return f"/api/mail-image?t={tokens.seal(user_id, what, now=now)}"

    html, blocked = sanitize(
        source,
        inline=lambda content_id: address({"m": message.id, "c": content_id}),
        remote=(lambda url: address({"u": url, **standing})) if show else None,
    )
    return s.FormattedBody(
        html=html,
        blocked_images=blocked,
        images_shown=show,
        sender=sender,
        sender_allowed=allowed,
        can_allow_sender=sender is not None and authentic,
    )


def _read(
    tokens: Tokens, user_id: UUID, message: GmailMessage, senders: list[str], show: bool
) -> tuple[MessageText, s.FormattedBody | None, bool]:
    """``(plain text, formatted, formatting was given up)``."""
    text = message_text(message)
    try:
        return text, _formatted(tokens, user_id, message, senders, show), False
    except TooComplex:
        return text, None, True


async def off_loop[T](work: Callable[[], T]) -> T:
    """Run ``work``, which reads a stranger's mail, in the parsing threads."""
    return await asyncio.get_running_loop().run_in_executor(_PARSING, work)


async def read_message(
    request: Request, message: GmailMessage, senders: list[str], *, show: bool = False
) -> tuple[MessageText, s.FormattedBody | None, bool]:
    """``_read`` in the parsing threads."""
    work = partial(_read, _tokens(request), request.state.user.id, message, senders, show)
    return await off_loop(work)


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
    _, body, _ = await read_message(request, await gmail.get_message(id), senders, show=images)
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
        # Make the row, then lock it: two changes at once would otherwise each write back a list without the other.
        await conn.execute(
            "insert into settings (key, value) values (%s, '[]') on conflict (user_id, key) do nothing", (_KEY,)
        )
        cur = await conn.execute("select value from settings where key = %s for update", (_KEY,))
        row = await cur.fetchone()
        senders = [str(x) for x in (row["value"] if row else []) if x != sender]
        if body.allowed:
            if len(senders) >= MAX_SENDERS:
                raise ApiError(422, "validation_error", "That's too many senders. Stop showing some first.")
            senders.append(sender)
        await conn.execute("update settings set value = %s, updated_at = now() where key = %s", (Jsonb(senders), _KEY))
        return stored(s.ImageSender(sender=sender, allowed=body.allowed))

    return await idempotent(request, conn, key, handler)


@router.get("/mail-image", operation_id="getMailImage", tags=["threads"], response_class=Response)
async def mail_image(request: Request, t: Annotated[str, Query(max_length=12000)]) -> Response:
    """One picture of a shown message: from inside the email, or fetched by the server for the person.

    No ``Conn`` here: a picture can take seconds, and a request's database connection is one of very few."""
    user_id: UUID = request.state.user.id
    try:
        what = _tokens(request).open(user_id, t, now=clock.now().timestamp())
        if "s" in what:  # shown because of the sender: is that still so? (one person's connection, closed at once)
            async with request.app.state.pool.connection(user_id) as conn:
                senders = await allowed_senders(conn)
            if what["s"] not in senders:
                raise ImageRefused("sender")
        if "u" in what:
            kind, data = await _fetcher(request).fetch(user_id, what["u"])
        else:
            gmail = require_gmail(request, get_config(request))
            async with _inline_limits(request).place(user_id):
                _, data = await gmail.inline_image(what["m"], what["c"])
            found = raster_type(data[:16])
            if found is None or len(data) > MAX_BYTES:
                raise ImageRefused("type")
            kind = found
    except ImageRefused as exc:
        logger.info("image not shown: %s", exc)  # never the address
        if str(exc) == "busy":
            raise ApiError(429, "rate_limited", "Too many pictures at once", headers={"Retry-After": "5"}) from None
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
