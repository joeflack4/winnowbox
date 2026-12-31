"""Helpers every route module shares: the router class, dependencies, JSON answers and Gmail error mapping.

``WbRoute`` is the safety net: a Gmail error nobody handled becomes 502 ``gmail_unavailable`` (or
409, 429, 404) and any other unexpected exception becomes 500 ``internal_error``. Only the exception's
type is logged, because messages can hold mail content.
"""

from __future__ import annotations

import logging
import math
from collections.abc import AsyncIterator, Awaitable, Callable, Coroutine, Iterator, Sequence
from contextlib import AbstractAsyncContextManager, asynccontextmanager, contextmanager
from typing import Annotated, Any, cast
from uuid import UUID

from fastapi import APIRouter, Depends, Header, HTTPException, Request, Response
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from fastapi.routing import APIRoute
from psycopg import AsyncConnection
from pydantic import BaseModel

from app.api.schemas import GmailState
from app.core import clock
from app.core.auth import User, require_agent, require_session, signed_message
from app.core.config import Config, get_config
from app.core.csrf import require_csrf, require_origin
from app.core.db import Database, get_conn
from app.core.errors import ApiError
from app.core.idempotency import StoredResponse, run_idempotent
from app.core.retention import expire_for
from app.gmail.base import (
    GmailAuthError,
    GmailClient,
    GmailError,
    GmailNotFound,
    GmailRateLimited,
)
from app.gmail.connections import ConnectedMailbox, GmailConnections
from app.gmail.errors import ChangedButUnread, SendOutcomeUnknown
from app.gmail.headerstore import MemoryStore, store_for
from app.gmail.tenants import SampleMailboxes
from app.runner.base import SkillRunner

logger = logging.getLogger("winnowbox.api")

Conn = Annotated[AsyncConnection[dict[str, Any]], Depends(get_conn, scope="function")]
Cfg = Annotated[Config, Depends(get_config)]
IdemKey = Annotated[UUID | None, Header(alias="Idempotency-Key")]
CSRF = Depends(require_csrf)

# ---------------------------------------------------------------- Gmail state


def _user_of(request: Request) -> User:
    user: User | None = getattr(request.state, "user", None)
    if user is None:  # a route without a person can reach nobody's mailbox
        raise ApiError(401, "unauthorized", "Sign in required")
    return user


async def load_mailbox(request: Request) -> None:
    """Dependency of every session route, right after ``require_session``: finds the Gmail this person connected
    themselves (``None``: none, or the feature is off) before anything asks for a mailbox or their config."""
    user = _user_of(request)
    connections: GmailConnections | None = getattr(request.app.state, "gmail_connections", None)
    on = connections is not None and request.app.state.config.gmail_connect and not user.is_owner
    request.state.mailbox = await connections.current(user.id) if connections is not None and on else None


async def expire_runs(request: Request) -> None:
    """Dependency of every route that reads a person's runs: theirs that are too old are deleted before anything is
    read (``app/core/retention.py``)."""
    await expire_for(request.app.state.pool, _user_of(request).id, now=clock.now())


def mailbox_of(request: Request) -> ConnectedMailbox | None:
    """What ``load_mailbox`` found. Not having looked is an error: a guess could be the wrong mailbox."""
    if not hasattr(request.state, "mailbox"):
        raise RuntimeError("load_mailbox has not run")
    mailbox: ConnectedMailbox | None = request.state.mailbox
    return mailbox


def gmail_of(request: Request) -> GmailClient | None:
    """The signed-in person's mailbox, or ``None`` when Gmail is not connected.

    The deployed connection (``app.state.gmail``) is the owner's. Everyone else has the mailbox they connected
    themselves, or else a sample mailbox."""
    user = _user_of(request)
    if user.is_owner:
        client: GmailClient | None = getattr(request.app.state, "gmail", None)
        return client
    mailbox = mailbox_of(request)
    if mailbox is not None:
        return mailbox.client
    samples: SampleMailboxes = request.app.state.samples
    return samples.get(user.id)


def runner_of(request: Request) -> SkillRunner:
    """The signed-in person's runner: the deployed one is the owner's, and none for a mailbox somebody connected:
    no AI reads it. Everyone else has the sample runner."""
    own = _user_of(request).is_owner
    name = "runner" if own else "sample_runner" if mailbox_of(request) is None else "no_runner"
    runner: SkillRunner | None = getattr(request.app.state, name, None)
    if runner is None:
        raise ApiError(502, "runner_unavailable", "Claude is not connected")
    return runner


def mark_disconnected(request: Request) -> None:
    """Remember that Gmail refused our token (real mode shows "Gmail is disconnected")."""
    if _user_of(request).is_owner:
        request.app.state.gmail_disconnected = True
    elif (mailbox := mailbox_of(request)) is not None:
        mailbox.refused = True  # until they reconnect


def mark_connected(request: Request) -> None:
    if _user_of(request).is_owner:
        request.app.state.gmail_disconnected = False


def gmail_state(request: Request, config: Config) -> GmailState:
    """The state ``GET /api/status`` reports for Gmail. ``config`` is the person's own (``get_config``)."""
    if not _user_of(request).is_owner and (mailbox := mailbox_of(request)) is not None:
        return "disconnected" if mailbox.refused else "connected"
    if gmail_of(request) is None:
        return "demo" if config.gmail_mode == "demo" else "not_connected"
    if config.gmail_mode == "demo":
        return "demo"
    return "disconnected" if getattr(request.app.state, "gmail_disconnected", False) else "connected"


def _disconnected(request: Request) -> ApiError:
    """Google refused our token. Somebody who connected their own mailbox only has to reconnect it, so that is a 409:
    they can end the access at any time, and a 5xx would set off the error alert. For the deployed (owner's) mailbox
    it stays a 502, because only the person running the app can fix that."""
    own = not _user_of(request).is_owner and mailbox_of(request) is not None
    return ApiError(409 if own else 502, "gmail_unavailable", "Gmail is disconnected")


def require_gmail(request: Request, config: Cfg) -> GmailClient:
    """Dependency: the Gmail client, or ``gmail_unavailable`` when it is missing (502) or disconnected."""
    client = gmail_of(request)
    if client is None:
        raise ApiError(502, "gmail_unavailable", "Gmail is not connected")
    if gmail_state(request, config) == "disconnected":
        raise _disconnected(request)
    return client


Gm = Annotated[GmailClient, Depends(require_gmail)]


def mail_not_loaded() -> ApiError:
    return ApiError(409, "mail_not_loaded", "Your inbox is still being loaded. Try again in a moment.")


async def require_loaded(conn: Conn, config: Cfg, gmail: Gm) -> GmailClient:
    """Dependency for changes whose answer shows the inbox: refused before anything is done while the server has no
    picture of it (it has just started and keeps no lasting copy). The browser syncs and sends the change again."""
    if config.gmail_mode == "real":
        store = await store_for(conn)
        await conn.commit()
        if isinstance(store, MemoryStore) and store.empty:
            raise mail_not_loaded()
    return gmail


LoadedGm = Annotated[GmailClient, Depends(require_loaded, scope="function")]


def gmail_api_error(request: Request, exc: GmailError) -> ApiError:
    """Map a Gmail error nobody handled to an API error. Subclasses are tested before their parents."""
    if isinstance(exc, SendOutcomeUnknown):
        return ApiError(502, "gmail_unavailable", "Gmail did not answer. Check your Sent mail before trying again.")
    if isinstance(exc, ChangedButUnread):
        return ApiError(502, "gmail_unavailable", "Gmail applied the change but could not be re-read. Sync to refresh.")
    if isinstance(exc, GmailAuthError):
        mark_disconnected(request)
        return _disconnected(request)
    if isinstance(exc, GmailRateLimited):
        wait = max(1, math.ceil(exc.retry_after)) if exc.retry_after else 30
        return ApiError(429, "rate_limited", "Gmail is busy. Try again shortly.", headers={"Retry-After": str(wait)})
    if isinstance(exc, GmailNotFound):
        return ApiError(404, "not_found", "Gmail does not have that")
    return ApiError(502, "gmail_unavailable", "Gmail could not be reached")


# ---------------------------------------------------------------- router


class WbRoute(APIRoute):
    """A route that turns unexpected failures into the standard error shape."""

    def get_route_handler(self) -> Callable[[Request], Coroutine[Any, Any, Response]]:
        original = super().get_route_handler()
        path = self.path

        async def handler(request: Request) -> Response:
            try:
                return await original(request)
            except (ApiError, HTTPException, RequestValidationError):
                raise
            except GmailError as exc:
                logger.warning("gmail error in %s: %s", path, type(exc).__name__)
                raise gmail_api_error(request, exc) from None
            except Exception as exc:
                logger.error("unhandled error in %s: %s", path, type(exc).__name__)
                raise ApiError(500, "internal_error", "Something went wrong") from None

        return handler


class WbRouter(APIRouter):
    """A router that protects every route by default.

    A route gets ``require_session`` first, and ``require_csrf`` (token and Origin) when it changes
    state, unless it names its own authentication (``require_origin`` for login, ``require_agent`` for
    the agent API). A route added later is therefore never open by accident.
    """

    def __init__(self) -> None:
        super().__init__(route_class=WbRoute)

    def add_api_route(
        self, path: str, endpoint: Callable[..., Any], *, dependencies: Sequence[Any] | None = None, **kwargs: Any
    ) -> None:
        deps = list(dependencies or [])
        own = any(getattr(d, "dependency", None) in OWN_AUTH for d in deps)
        if not own:
            methods = {m.upper() for m in kwargs.get("methods") or ()}
            deps = [Depends(require_session), Depends(expire_runs), Depends(load_mailbox), *deps]
            if methods - {"GET", "HEAD", "OPTIONS"}:
                deps.append(CSRF)
        elif any(getattr(d, "dependency", None) is require_agent for d in deps):
            deps.append(Depends(expire_runs))
        super().add_api_route(path, endpoint, dependencies=deps, **kwargs)


#: A route with one of these names its own authentication. ``app/api/owner.py`` adds the owner's.
OWN_AUTH: set[Any] = {require_origin, require_agent, signed_message}


def session_router() -> WbRouter:
    """A router whose routes need a session, and a CSRF token when they change state."""
    return WbRouter()


# ---------------------------------------------------------------- JSON


def dump(value: Any) -> Any:
    """Plain JSON data of a model or a list of models. ``organize_text`` is left out when empty."""
    data: Any
    if isinstance(value, BaseModel):
        data = value.model_dump(mode="json", by_alias=True)
    elif isinstance(value, Sequence) and not isinstance(value, str):
        data = [v.model_dump(mode="json", by_alias=True) if isinstance(v, BaseModel) else v for v in value]
    else:
        data = value
    return _strip(data)


def _strip(data: Any) -> Any:
    """Drop keys the contract makes optional (not nullable) when they are empty."""
    if isinstance(data, dict):
        optional = {"organize_text"}
        if "thread_id" in data and "status" in data:  # a ThreadResult
            optional |= {"error", "thread"}
        if "number" in data and "url" in data:  # a Posting
            optional.add("company")
        return {k: _strip(v) for k, v in data.items() if not (k in optional and v is None)}
    if isinstance(data, list):
        return [_strip(v) for v in data]
    return data


def answer(value: Any, status: int = 200, headers: dict[str, str] | None = None) -> JSONResponse:
    return JSONResponse(dump(value), status_code=status, headers=headers)


def stored(value: Any, status: int = 200) -> StoredResponse:
    """A body-free answer in the form ``run_idempotent`` keeps (lists are stored as they are)."""
    return StoredResponse(status_code=status, body=cast(Any, dump(value)))


@contextmanager
def gmail_guard(request: Request) -> Iterator[None]:
    """Inside a handler: turn any Gmail error into the API error for it (so the idempotency key is freed)."""
    try:
        yield
    except GmailError as exc:
        raise gmail_api_error(request, exc) from None


async def idempotent_stored(
    request: Request, conn: AsyncConnection[Any], key: UUID | None, handler: Callable[[], Awaitable[StoredResponse]]
) -> StoredResponse:
    """Run ``handler`` at most once per Idempotency-Key and return its (first) stored answer."""
    return await run_idempotent(
        conn,
        key=key,
        route=f"{request.method} {request.url.path}",
        request_body=await request.body(),
        handler=handler,
        now=clock.now(),
    )


async def idempotent(
    request: Request, conn: AsyncConnection[Any], key: UUID | None, handler: Callable[[], Awaitable[StoredResponse]]
) -> Response:
    """Like ``idempotent_stored``, sent as the response."""
    result = await idempotent_stored(request, conn, key, handler)
    if result.body is None:
        return Response(status_code=result.status_code)
    return JSONResponse(result.body, status_code=result.status_code)


@asynccontextmanager
async def own_connection(request: Request) -> AsyncIterator[AsyncConnection[dict[str, Any]]]:
    """What ``get_conn`` gives a route (their turn, then their connection), for a block of a handler that must hold
    neither while it waits for something outside."""
    db: Database = request.app.state.pool
    user_id = _user_of(request).id
    async with db.turn(user_id), db.connection(user_id) as conn:
        yield conn


class ShortConnection:
    """Stands in for a connection in ``run_idempotent``: opens a real one when a transaction starts and closes it at
    ``commit`` or ``rollback``, so none is open while the handler works."""

    def __init__(self, open_connection: Callable[[], AbstractAsyncContextManager[Any]], user_id: UUID) -> None:
        self._open_connection = open_connection
        self.user_id = user_id
        """Read by ``run_idempotent``, which limits how many changes one account may make."""
        self._open: AbstractAsyncContextManager[Any] | None = None
        self._conn: Any = None

    async def execute(self, *args: Any) -> Any:
        if self._conn is None:
            self._open = self._open_connection()
            self._conn = await self._open.__aenter__()
        return await self._conn.execute(*args)

    async def _end(self, how: str) -> None:
        if self._conn is None or self._open is None:
            return
        try:
            await getattr(self._conn, how)()
        finally:
            opened, self._open, self._conn = self._open, None, None
            await opened.__aexit__(None, None, None)

    async def commit(self) -> None:
        await self._end("commit")

    async def rollback(self) -> None:
        await self._end("rollback")


async def release(conn: AsyncConnection[Any]) -> None:
    """End the open transaction before a Gmail or Claude call (never hold one across an outside request)."""
    await conn.commit()
