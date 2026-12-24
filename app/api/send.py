"""Reply and forward: duplicate guard, threading, and honest answers when Gmail's reply is lost.

The 60-second guard is one atomic insert into ``idempotency_keys`` (key derived from the fingerprint of
thread, recipients and text), committed before anything is sent, so two requests at the same moment
cannot both pass. If the outcome of the send is unknown the guard stays and nothing is ever resent.
"""

from __future__ import annotations

import logging
from datetime import datetime, timedelta
from typing import Any, Literal
from uuid import UUID, uuid5

from fastapi import Request
from psycopg import AsyncConnection

from app.api import schemas as s
from app.api.common import gmail_api_error, gmail_guard, release, stored
from app.api.views import summary
from app.core import clock
from app.core.config import Config
from app.core.errors import ApiError
from app.core.idempotency import StoredResponse
from app.core.stores import get_grouping_settings
from app.domain.mime import build_forward, build_reply, send_fingerprint, validate_recipients
from app.gmail.base import GmailClient, GmailError, GmailThread
from app.gmail.errors import SendOutcomeUnknown
from app.gmail.sync import mailbox_address, refresh_threads

logger = logging.getLogger("winnowbox.send")

GUARD_WINDOW = timedelta(seconds=60)
GUARD_ROUTE = "send-guard"
_GUARD_NAMESPACE = UUID("6f1c2a9e-5d3b-4c71-9a0e-2b7d8e4f1a63")


def _guard_key(fingerprint: str) -> UUID:
    return uuid5(_GUARD_NAMESPACE, fingerprint)


async def claim_guard(conn: AsyncConnection[Any], fingerprint: str, now: datetime) -> bool:
    """Atomically claim the right to send this exact message now. **Commits.** False: a twin is recent."""
    cur = await conn.execute(
        "insert into idempotency_keys (key, route, request_hash, status, response_code, created_at) "
        "values (%s, %s, %s, 'done', 204, %s) "
        "on conflict (user_id, key) do update set created_at = excluded.created_at "
        "where idempotency_keys.route = %s and idempotency_keys.created_at <= %s returning key",
        (_guard_key(fingerprint), GUARD_ROUTE, fingerprint, now, GUARD_ROUTE, now - GUARD_WINDOW),
    )
    claimed = await cur.fetchone() is not None
    await conn.commit()
    return claimed


async def release_guard(conn: AsyncConnection[Any], fingerprint: str) -> None:
    """Give the claim back after a send that definitely did not happen. **Commits.**"""
    await conn.rollback()
    await conn.execute(
        "delete from idempotency_keys where key = %s and route = %s", (_guard_key(fingerprint), GUARD_ROUTE)
    )
    await conn.commit()


async def _find_sent(gmail: GmailClient, thread_id: str, before: set[str], text: str) -> str | None:
    """The ID of a message the owner sent into the thread since ``before`` that starts with ``text``, else None."""
    try:
        thread = await gmail.get_thread(thread_id, full=True)
    except GmailError:
        return None
    wanted = text.strip()
    for message in reversed(thread.messages):
        if message.id in before or not message.sent_by_owner:
            continue
        if not wanted or (message.plain or "").lstrip().startswith(wanted):
            return message.id
    return None


async def _sent_answer(
    conn: AsyncConnection[Any], gmail: GmailClient, config: Config, thread_id: str, message_id: str
) -> StoredResponse:
    settings = await get_grouping_settings(conn)
    await release(conn)
    thread_summary: s.ThreadSummary | None = None
    try:
        headers = await refresh_threads(conn, gmail, [thread_id], mode=config.gmail_mode, now=clock.now())
        labels = await gmail.list_labels()
        if headers:
            thread_summary = summary(headers[0], labels, settings)
    except GmailError as exc:  # the message was sent; only the refresh failed
        logger.warning("thread not refreshed after a send: %s", type(exc).__name__)
        await conn.rollback()
    return stored(s.SendResult(status="sent", message_id=message_id, thread=thread_summary))


async def send_message(
    request: Request,
    conn: AsyncConnection[Any],
    config: Config,
    gmail: GmailClient,
    *,
    kind: Literal["reply", "forward"],
    thread_id: str,
    message_id: str,
    to: list[str],
    cc: list[str],
    text: str,
) -> StoredResponse:
    """Validate, guard against a twin, send once, and answer truthfully."""
    errors = validate_recipients(to, cc)
    if errors:
        raise ApiError(422, "validation_error", "; ".join(errors))
    await release(conn)
    with gmail_guard(request):
        thread: GmailThread = await gmail.get_thread(thread_id, full=True)
        owner = await mailbox_address(gmail)
    target = next((m for m in thread.messages if m.id == message_id), None)
    if target is None:
        raise ApiError(422, "validation_error", "That message is not in this thread")
    try:
        raw = (build_reply if kind == "reply" else build_forward)(
            thread, target, from_address=owner, to=to, cc=cc, text=text
        )
    except ValueError:
        raise ApiError(422, "validation_error", "The recipients are not valid") from None

    fingerprint = send_fingerprint(f"{kind}:{thread_id}:{message_id}", to, cc, text)
    if not await claim_guard(conn, fingerprint, clock.now()):
        raise ApiError(409, "duplicate_send", "The same message was just sent. Wait a minute to send it again.")
    before = {m.id for m in thread.messages}
    try:
        sent = await gmail.send(raw, thread_id)
    except SendOutcomeUnknown:
        logger.error("send outcome unknown for thread %s", thread_id)
        found = await _find_sent(gmail, thread_id, before, text)
        if found is None:  # cannot tell: say so, keep the guard, never resend
            return stored(s.SendResult(status="unknown", message_id=None, thread=None))
        return await _sent_answer(conn, gmail, config, thread_id, found)
    except GmailError as exc:  # Gmail refused: nothing was sent
        await release_guard(conn, fingerprint)
        raise gmail_api_error(request, exc) from None
    except BaseException:  # an unexpected failure: the send may have happened, so the guard stays
        await conn.rollback()
        raise
    return await _sent_answer(conn, gmail, config, thread_id, sent.id)
