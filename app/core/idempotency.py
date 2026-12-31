"""Idempotency keys (guide 11.3): a repeated click never runs a handler twice.

``run_idempotent`` claims the key with an insert that only one connection can win, commits the
claim, runs the handler, and stores its answer. A second request with the same key while the
first is running gets 409; after it, it gets the first answer; with another body, 422.

Stored answers must contain no message text (lead's amendment): handlers return IDs and status.
Only a hash of the request body is kept, never the body.
The database gets the answer without the emails' header rows (``_without_mail``); a repeat within minutes, which is
what the keys are for, gets the full answer from this process's memory.
"""

from __future__ import annotations

import hashlib
import logging
from collections import OrderedDict
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Any
from uuid import UUID

from psycopg import AsyncConnection
from psycopg.types.json import Jsonb

from app.core.db import OWNER_ID
from app.core.errors import ApiError

__all__ = ["KEY_RETENTION", "StoredResponse", "forget_answers", "purge_old_keys", "run_idempotent"]

logger = logging.getLogger("winnowbox.idempotency")

KEY_RETENTION = timedelta(hours=48)
CHANGES_PER_HOUR = 600
CHANGES_KEPT = 5000  # in 48 hours
ANSWER_BYTES_KEPT = 10_000_000


#: The newest full answers, by person and key. Used only when the database says that the key was used for this request.
_recent: OrderedDict[tuple[UUID | None, UUID], Any] = OrderedDict()
RECENT_KEPT = 200


def forget_answers(person: UUID | None) -> None:
    """Drop the full answers kept in memory for a person, when what they hold about their mail is deleted."""
    for found in [k for k in _recent if k[0] == person]:
        del _recent[found]


def _without_mail(body: Any) -> Any:
    """An answer without subjects and senders: the rows of changed emails are left out, their ids stay. The browser
    keeps the rows it has until its next sync."""
    if not isinstance(body, dict):
        return body
    out = dict(body)
    if isinstance(out.get("inbox_patch"), dict):
        out["inbox_patch"] = {**out["inbox_patch"], "threads": {}}
    for name in ("results", "archived"):
        if isinstance(out.get(name), list):
            out[name] = [{k: v for k, v in r.items() if k != "thread"} for r in out[name]]
    if isinstance(out.get("thread"), dict):
        out["thread"] = None
    return out


@dataclass(frozen=True)
class StoredResponse:
    """A route's answer as stored and replayed: a status and a body-free JSON object (or none)."""

    status_code: int
    body: dict[str, Any] | None


def _request_hash(route: str, request_body: bytes) -> str:
    return hashlib.sha256(route.encode() + b"\0" + request_body).hexdigest()


async def run_idempotent(
    conn: AsyncConnection[Any],
    *,
    key: UUID | None,
    route: str,
    request_body: bytes,
    handler: Callable[[], Awaitable[StoredResponse]],
    now: datetime,
) -> StoredResponse:
    """Run ``handler`` at most once per ``key`` and return its (stored) answer.

    **Commits**, twice: the ``running`` claim before ``handler`` is called (so a second request
    on another connection sees it at once), and the handler's database writes together with the
    stored answer after it.

    - ``key`` is ``None``: ``idempotency_key_missing`` (422).
    - Same key and request: the first answer again. While the first is still running: 409
      ``idempotency_in_flight``. Same key with another route or body: 422 ``idempotency_key_reused``.
    - ``handler`` raises ``ApiError``: it failed before any outside effect, so its writes are rolled
      back, the claim is removed (the owner may try again with the same key) and the error is re-raised.
    - ``handler`` raises anything else: the outcome is unknown (a send or a run start may have
      happened), so the claim stays and is stored as a 500 ``internal_error`` answer: the same key
      never runs the handler again. A handler that knows an outside call has an unknown result
      should return its own ``unknown`` answer instead of raising.
    """
    if key is None:
        raise ApiError(422, "idempotency_key_missing", "Idempotency-Key header is required")
    request_hash = _request_hash(route, request_body)
    person: UUID | None = getattr(conn, "user_id", None)
    await _check_allowance(conn, now)

    cur = await conn.execute(
        "insert into idempotency_keys (key, route, request_hash, status, created_at) "
        "values (%s, %s, %s, 'running', %s) on conflict (user_id, key) do nothing returning key",
        (key, route, request_hash, now),
    )
    claimed = await cur.fetchone() is not None
    await conn.commit()  # the claim is visible to every other connection from here on

    if not claimed:
        cur = await conn.execute(
            "select route, request_hash, status, response_code, response from idempotency_keys where key = %s", (key,)
        )
        row = await cur.fetchone()
        await conn.commit()
        if row is None:  # removed between the two statements: the owner may simply retry
            raise ApiError(409, "idempotency_in_flight", "A request with this key is being retried; try again")
        if row["route"] != route or row["request_hash"] != request_hash:
            raise ApiError(422, "idempotency_key_reused", "This Idempotency-Key was used for a different request")
        if row["status"] != "done":
            raise ApiError(409, "idempotency_in_flight", "A request with this key is still running")
        return StoredResponse(row["response_code"], _recent.get((person, key), row["response"]))

    try:
        response = await handler()
    except ApiError:
        await conn.rollback()
        await conn.execute("delete from idempotency_keys where key = %s", (key,))
        await conn.commit()
        raise
    except BaseException as exc:
        await conn.rollback()
        logger.error("handler failed after claiming a key: %s", type(exc).__name__)
        unknown = {"error": {"code": "internal_error", "message": "The outcome is unknown. Check before trying again."}}
        await conn.execute(
            "update idempotency_keys set status = 'done', response_code = 500, response = %s where key = %s",
            (Jsonb(unknown), key),
        )
        await conn.commit()
        raise

    await conn.execute(
        "update idempotency_keys set status = 'done', response_code = %s, response = %s where key = %s",
        (response.status_code, None if response.body is None else Jsonb(_without_mail(response.body)), key),
    )
    await conn.commit()
    _recent[person, key] = response.body
    _recent.move_to_end((person, key))
    if len(_recent) > RECENT_KEPT:
        _recent.popitem(last=False)
    return response


async def _check_allowance(conn: AsyncConnection[Any], now: datetime) -> None:
    """Everyone but the owner: a limit on changes and on what their stored answers take, so that one account can't
    fill the database that all share. Their old keys are removed first."""
    user_id = getattr(conn, "user_id", None)
    if user_id is None or user_id == OWNER_ID:
        return
    await conn.execute("delete from idempotency_keys where created_at < %s", (now - KEY_RETENTION,))
    cur = await conn.execute(
        "select count(*) filter (where created_at > %s) as hour, count(*) as kept, "
        "coalesce(sum(pg_column_size(response)), 0) as bytes from idempotency_keys",
        (now - timedelta(hours=1),),
    )
    row = await cur.fetchone()
    await conn.commit()
    if row and (row["hour"] >= CHANGES_PER_HOUR or row["kept"] >= CHANGES_KEPT or row["bytes"] >= ANSWER_BYTES_KEPT):
        raise ApiError(
            429, "rate_limited", "That's a lot of changes. Please try again later.", headers={"Retry-After": "900"}
        )


async def purge_old_keys(conn: AsyncConnection[Any], *, now: datetime) -> int:
    """Delete keys older than 48 hours (run at start-up). Returns how many were removed."""
    cur = await conn.execute("delete from idempotency_keys where created_at < %s", (now - KEY_RETENTION,))
    return cur.rowcount
