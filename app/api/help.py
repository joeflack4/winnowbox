"""Routes of the help assistant, under ``/api/help``: who may ask what, then on to the help service.

The paths are the service's own (``GET /api/help/config`` and so on), because its browser scripts call them. They are
served whatever is configured; without ``HELP_URL`` and ``HELP_APP_KEY`` they answer 404, or ``{"enabled": false}``.
They are a pass-through of another contract, so they are not in ``docs/api/openapi.yaml``.

- Every route needs a session. A change needs this app's ``Origin`` and a JSON body; it can't need the CSRF token or
  an ``Idempotency-Key``, because the service's scripts send neither. The session cookie is ``SameSite=Strict``, and
  a ``request_id`` keeps a question from being asked twice.
- The owner alone drafts replies, decides about drafts, reads the report and closes questions. Others get 404.
- Nothing about the person goes to the service but an id made from the account's number with a keyed hash. Nothing
  about mail, labels or the page does. A question may carry the robot's own earlier turns of the same chat: what the
  person typed to it and what it answered.

This module and ``app/help`` import nothing from the Gmail, Claude or mail parts of the app (``tests/api/test_help.py``).
"""

from __future__ import annotations

import hashlib
import hmac
from typing import Any, Literal

from fastapi import APIRouter, Depends, Path, Query, Request, Response
from fastapi.responses import FileResponse, JSONResponse
from pydantic import BaseModel, Field, StrictBool, field_validator

from app.core import clock
from app.core.auth import SessionData, address_key, client_address, require_session
from app.core.config import Config
from app.core.csrf import require_origin
from app.core.errors import ApiError
from app.help.limits import DAILY_PER_ACCOUNT, DAILY_QUESTIONS, EVERYONE, take_daily
from app.help.service import STATIC_FILES, TIMEOUT_SECONDS, HelpService, Unavailable

#: Who the service records as having decided about a draft, or closed a question.
STAFF = "owner"
#: The largest request these routes read (``app/main.py`` refuses larger ones). Room for what the fields allow in
#: three-byte characters: the whole history, or a thousand ids.
MAX_BODY_BYTES = 128 * 1024
MAX_WAIT = 25
#: The contract's limits on the earlier turns sent with a question: how many, and their characters together.
MAX_TURNS = 20
MAX_HISTORY = 24_000
_ID = r"^[A-Za-z0-9_-]{1,64}$"
_SLUG = r"^[A-Za-z0-9][A-Za-z0-9_-]{0,100}$"


def _no_route() -> ApiError:
    return ApiError(404, "not_found", "No such route")


async def help_session(request: Request) -> SessionData:
    """A session; for a change also this app's ``Origin`` and a JSON body, which another site's page can't send."""
    session = await require_session(request)
    if request.method not in ("GET", "HEAD", "OPTIONS"):
        await require_origin(request)
        if request.headers.get("content-type", "").partition(";")[0].strip().lower() != "application/json":
            raise ApiError(422, "validation_error", "Send JSON")
    return session


async def help_owner(session: SessionData = Depends(help_session)) -> SessionData:  # noqa: B008
    if not session.user.is_owner:
        raise _no_route()
    return session


router = APIRouter(prefix="/help", include_in_schema=False, dependencies=[Depends(help_session)])


def _service(request: Request) -> HelpService:
    service: HelpService | None = getattr(request.app.state, "help", None)
    if service is None:
        raise _no_route()
    return service


def _limit(request: Request, session: SessionData, kind: str) -> None:
    config: Config = request.app.state.config
    address = address_key(config, client_address(request))
    wait = request.app.state.help_limiter.take(kind, f"account:{session.user.id}", f"address:{address}")
    if wait:
        raise ApiError(429, "rate_limited", "Too many requests. Wait a while.", headers={"Retry-After": str(wait)})


def user_id(config: Config, session: SessionData) -> str:
    """The id the service knows a person by: a keyed hash of the account's number, which can't be turned back."""
    key = (config.core.session_key or "").encode()  # there is no assistant without one (app/core/lifecycle.py)
    return hmac.new(key, f"winnowbox-help-user:{session.user.id}".encode(), hashlib.sha256).hexdigest()[:32]


def _unavailable() -> ApiError:
    return ApiError(502, "internal_error", "The help assistant isn't answering. Try again later.")


async def _pass_on(request: Request, method: str, path: str, **more: Any) -> Response:
    try:
        status, data = await _service(request).call(method, path, **more)
    except Unavailable:
        raise _unavailable() from None
    if data is None:
        if status == 404:
            raise ApiError(404, "not_found", "Not found")
        if status == 429:
            raise ApiError(429, "rate_limited", "The help assistant is busy. Try again later.")
        raise ApiError(status if 400 <= status < 500 else 502, "validation_error", "The help assistant refused that")
    return JSONResponse(data, headers={"Cache-Control": "no-store"})


# ---------------------------------------------------------------- what everyone signed in may do


@router.get("/config")
async def get_config(request: Request, session: SessionData = Depends(help_session)) -> Response:  # noqa: B008
    """What the robot shows. ``enabled`` false: no help assistant, so the page has no robot and no switch."""
    service: HelpService | None = getattr(request.app.state, "help", None)
    if service:
        _limit(request, session, "read")
    found = await service.config() if service else {}
    return JSONResponse({**found, "enabled": service is not None}, headers={"Cache-Control": "no-store"})


@router.get("/static/{name}")
async def get_static(
    request: Request,
    name: str,
    session: SessionData = Depends(help_session),  # noqa: B008
) -> Response:
    """The service's browser scripts, served as this app's own so that the Content Security Policy holds."""
    service = _service(request)
    if name not in STATIC_FILES:
        raise _no_route()
    _limit(request, session, "read")
    try:
        content = await service.static(name)
    except Unavailable:
        raise _unavailable() from None
    return Response(content, media_type="text/javascript", headers={"Cache-Control": "private, max-age=300"})


@router.get("/media/{name}")
async def get_media(request: Request, name: str) -> Response:
    """A picture of the documentation: only those that a page shows."""
    documents = _service(request).documents
    path = documents.images.get(name) if documents else None
    if path is None:
        raise _no_route()
    return FileResponse(path, headers={"Cache-Control": "private, max-age=3600"})


@router.get("/search")
async def search(
    request: Request,
    q: str = Query(min_length=1, max_length=500),
    limit: int = Query(6, ge=1, le=20),
    mode: Literal["both", "words", "meaning"] = "both",
    session: SessionData = Depends(help_session),  # noqa: B008
) -> Response:
    _limit(request, session, "read")
    return await _pass_on(request, "GET", "search", params={"q": q, "limit": limit, "mode": mode})


@router.get("/articles")
async def articles(request: Request, session: SessionData = Depends(help_session)) -> Response:  # noqa: B008
    _limit(request, session, "read")
    return await _pass_on(request, "GET", "articles")


@router.get("/articles/{slug}")
async def article(
    request: Request,
    slug: str = Path(pattern=_SLUG),
    session: SessionData = Depends(help_session),  # noqa: B008
) -> Response:
    _limit(request, session, "read")
    return await _pass_on(request, "GET", f"articles/{slug}")


class Turn(BaseModel):
    """One earlier message of the robot's chat. Only these two things of it go on."""

    role: Literal["user", "assistant"]
    content: str = Field(min_length=1, max_length=MAX_HISTORY)


class Question(BaseModel):
    """What the robot and the desk send. What else they send (a user id, say) is dropped."""

    request_id: str = Field(pattern=r"^[A-Za-z0-9._:-]{1,100}$")
    question: str = Field(min_length=1, max_length=8000)
    kind: Literal["answer", "reply"] = "answer"
    history: list[Turn] = Field(default_factory=list, max_length=MAX_TURNS)

    @field_validator("history")
    @classmethod
    def _a_conversation(cls, turns: list[Turn]) -> list[Turn]:
        """Question and answer by turns, ending with an answer; the oldest go while it is too long."""
        if len(turns) % 2 or any(turn.role != ("assistant" if i % 2 else "user") for i, turn in enumerate(turns)):
            raise ValueError("not a conversation")
        while sum(len(turn.content) for turn in turns) > MAX_HISTORY:
            turns = turns[2:]
        return turns

    @field_validator("question")
    @classmethod
    def _not_blank(cls, value: str) -> str:
        if not value.strip():
            raise ValueError("empty")
        return value.strip()


@router.post("/questions")
async def ask(
    request: Request,
    body: Question,
    wait: int = Query(0, ge=0, le=MAX_WAIT),
    session: SessionData = Depends(help_session),  # noqa: B008
) -> Response:
    _service(request)
    if body.kind == "reply" and not session.user.is_owner:
        raise _no_route()
    if body.kind == "answer" and len(body.question) > 2000:
        raise ApiError(422, "validation_error", "That question is too long")
    _limit(request, session, "ask")
    asker = user_id(request.app.state.config, session)
    today = clock.now().date()
    async with request.app.state.pool.system() as conn:
        # One's own share first, so that someone who has used it up takes nothing from the others. The owner is never
        # refused because others have asked a lot.
        allowed = await take_daily(conn, today, asker, DAILY_PER_ACCOUNT) and (
            session.user.is_owner or await take_daily(conn, today, EVERYONE, DAILY_QUESTIONS)
        )
    if not allowed:
        raise ApiError(429, "rate_limited", "The assistant has answered all it can for today. Try again tomorrow.")
    sent = {
        # The service answers a repeated request_id with the same question, so each person's are kept apart.
        "request_id": hashlib.sha256(f"{asker}|{body.request_id}".encode()).hexdigest()[:40],
        "user_id": asker,
        "question": body.question,
        "kind": body.kind,
        # A draft for a customer stands alone.
        "history": [turn.model_dump() for turn in body.history] if body.kind == "answer" else [],
    }
    return await _pass_on(
        request, "POST", "questions", user_id=asker, params={"wait": wait}, body=sent, seconds=TIMEOUT_SECONDS + wait
    )


@router.get("/questions/{id}")
async def get_question(
    request: Request,
    id: str = Path(pattern=_ID),
    wait: int = Query(0, ge=0, le=MAX_WAIT),
    session: SessionData = Depends(help_session),  # noqa: B008
) -> Response:
    _limit(request, session, "read")
    asker = user_id(request.app.state.config, session)
    return await _pass_on(
        request, "GET", f"questions/{id}", user_id=asker, params={"wait": wait}, seconds=TIMEOUT_SECONDS + wait
    )


class Rating(BaseModel):
    helpful: StrictBool


@router.post("/questions/{id}/rating")
async def rate(
    request: Request,
    body: Rating,
    id: str = Path(pattern=_ID),
    session: SessionData = Depends(help_session),  # noqa: B008
) -> Response:
    _limit(request, session, "read")
    asker = user_id(request.app.state.config, session)
    return await _pass_on(request, "POST", f"questions/{id}/rating", user_id=asker, body=body.model_dump())


# ---------------------------------------------------------------- the owner's help desk


class Decision(BaseModel):
    decision: Literal["used", "edited", "discarded"]
    text: str | None = Field(None, max_length=16_000)


@router.post("/questions/{id}/decision")
async def decide(
    request: Request,
    body: Decision,
    id: str = Path(pattern=_ID),
    session: SessionData = Depends(help_owner),  # noqa: B008
) -> Response:
    _limit(request, session, "read")
    sent = {**body.model_dump(exclude_none=True), "by": STAFF}
    return await _pass_on(request, "POST", f"questions/{id}/decision", body=sent)


@router.get("/report")
async def report(
    request: Request,
    days: int = Query(30, ge=1, le=365),
    session: SessionData = Depends(help_owner),  # noqa: B008
) -> Response:
    _limit(request, session, "read")
    return await _pass_on(request, "GET", "report", params={"days": days})


class Close(BaseModel):
    ids: list[str] = Field(min_length=1, max_length=1000)

    @field_validator("ids")
    @classmethod
    def _ids(cls, values: list[str]) -> list[str]:
        if not all(0 < len(v) <= 64 and v.replace("-", "").replace("_", "").isalnum() for v in values):
            raise ValueError("not an id")
        return values


@router.post("/unanswered/close")
async def close_unanswered(
    request: Request,
    body: Close,
    session: SessionData = Depends(help_owner),  # noqa: B008
) -> Response:
    _limit(request, session, "read")
    return await _pass_on(request, "POST", "unanswered/close", body={"ids": body.ids, "by": STAFF})
