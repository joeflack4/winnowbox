"""Routes: a person's own AI accounts and who answers for them (``app/ai``).

All need a session, and the changing ones the CSRF token and Origin. A key comes in, is checked with its provider,
and is sealed; it never goes back out, into a log, an error or a stored answer. That is why none of these routes
takes an Idempotency-Key (which keeps a hash of the request). No database connection is held while a provider is
waited for. A provider's own words are never read, only the kind of failure.
"""

from __future__ import annotations

import asyncio
import json
import logging
from dataclasses import asdict
from urllib.parse import urlencode

import httpx
from fastapi import Request, Response

from app.ai.accounts import KEY_PATTERN, AiAccounts
from app.ai.adapters import client_for, read_capped
from app.ai.base import LlmBusy, LlmError, LlmNotConfigured, LlmOutOfCredit, LlmRefused
from app.ai.providers import PROVIDERS, ProviderSpec, valid_model
from app.ai.who import gate_allows
from app.api import schemas as s
from app.api.common import answer, mailbox_of, own_connection, session_router
from app.core import clock
from app.core.errors import ApiError
from app.core.gmail_oauth import challenge_of, random_value

logger = logging.getLogger("winnowbox.ai")
router = session_router()

CHECK_SECONDS = 10.0
EXCHANGE_BYTES = 20_000
TEST_SECONDS = 25.0
#: Filled in on OpenRouter's page for the person to change: a limit in US dollars, and when the key ends.
SIGN_IN_LIMIT = "5"
SIGN_IN_EXPIRES = "90-days"
SIGN_IN_PATH = "/ai/openrouter/callback"
OPENROUTER_AUTH = "https://openrouter.ai/auth"
OPENROUTER_EXCHANGE = "https://openrouter.ai/api/v1/auth/keys"

_NO_STORE = {"Cache-Control": "no-store"}
_PROBLEMS: tuple[tuple[type[LlmError], s.AiProblem, str], ...] = (
    (LlmNotConfigured, "bad_key", "The provider refused this key."),
    (LlmOutOfCredit, "out_of_credit", "That account is out of credit, or its spending limit is reached."),
    (LlmBusy, "busy", "The provider is busy. Try again in a minute."),
    (LlmRefused, "model_refused", "The provider refused the request. Check the model's name."),
    (LlmError, "down", "The provider could not be reached. Try again."),
)


def _problem(exc: LlmError) -> tuple[s.AiProblem, str]:
    return next((problem, words) for kind, problem, words in _PROBLEMS if isinstance(exc, kind))


def _refused(exc: LlmError) -> ApiError:
    problem, words = _problem(exc)
    logger.warning("an ai key was not taken: %s", problem)
    if problem == "bad_key":
        return ApiError(400, "ai_key_refused", words)
    return ApiError(409, "ai_unavailable", words)


def _accounts(request: Request) -> AiAccounts:
    accounts: AiAccounts = request.app.state.ai
    return accounts


def _connecting(request: Request) -> AiAccounts:
    """The accounts, when keys can be stored here."""
    accounts = _accounts(request)
    if accounts.box is None:
        raise ApiError(409, "ai_unavailable", "AI accounts can't be connected on this Winnowbox.")
    return accounts


def _spec(provider: str) -> ProviderSpec:
    spec = PROVIDERS.get(provider)
    if spec is None:
        raise ApiError(404, "not_found", "No such provider")
    return spec


def _model(spec: ProviderSpec, name: str) -> str:
    if not valid_model(spec, name):
        raise ApiError(422, "validation_error", f"That isn't a {spec.name} model Winnowbox can use")
    return name


def _mail(request: Request) -> s.AiMail:
    user = request.state.user
    if user.is_owner:
        return "owner"
    if mailbox_of(request) is None:
        return "sample"
    config = request.app.state.config
    if gate_allows(config, "fresh_start"):
        return "connected_all"
    return "connected_clicks" if gate_allows(config, "skill") else "connected_off"


async def _view(request: Request) -> Response:
    accounts = _accounts(request)
    async with own_connection(request) as conn:
        mode, chosen = await accounts.choice(conn)
        connections = await accounts.connections(conn)
        classify = request.state.user.is_owner and await accounts.classify_choice(conn)
    view = s.AiSettings(
        can_connect=accounts.box is not None,
        mode=mode,
        provider=chosen,
        mail=_mail(request),
        classify_with_chosen=classify,
        providers=[s.AiProvider.model_validate(asdict(p) | {"models": list(p.models)}) for p in PROVIDERS.values()],
        connections=[s.AiConnection.model_validate(asdict(c)) for c in connections],
    )
    return answer(view, headers=_NO_STORE)


@router.get("/ai", operation_id="getAiSettings", tags=["ai"], response_model=s.AiSettings)
async def settings(request: Request) -> Response:
    """The providers, what this person connected (never a key) and who answers for them."""
    return await _view(request)


@router.put("/ai/connections/{provider}", operation_id="addAiKey", tags=["ai"], response_model=s.AiSettings)
async def add_key(provider: str, request: Request, body: s.AiKeyRequest) -> Response:
    """Check a key with its provider, without sending anything else, and keep it sealed."""
    accounts, spec = _connecting(request), _spec(provider)
    user_id = request.state.user.id
    key = body.key.strip()
    if not KEY_PATTERN.fullmatch(key):
        raise ApiError(422, "validation_error", "That doesn't look like an API key")
    model = _model(spec, body.model or spec.default_model)
    if spec.confirm is not None and not body.confirmed:
        raise ApiError(422, "validation_error", f"Please confirm: {spec.confirm}")
    accounts.places.attempt(user_id)
    with accounts.places.one(user_id):
        try:
            await accounts.adapter(provider, key, model).check(seconds=CHECK_SECONDS)
        except LlmError as exc:
            raise _refused(exc) from None
    async with own_connection(request) as conn:
        await accounts.save(conn, user_id, provider, key, model, confirmed=spec.confirm is not None, now=clock.now())
    logger.info("an ai account was connected")
    return await _view(request)


@router.patch("/ai/connections/{provider}", operation_id="changeAiModel", tags=["ai"], response_model=s.AiSettings)
async def change_model(provider: str, request: Request, body: s.AiModelRequest) -> Response:
    accounts, model = _accounts(request), _model(_spec(provider), body.model)
    async with own_connection(request) as conn:
        if not await accounts.set_model(conn, provider, model, now=clock.now()):
            raise ApiError(404, "not_found", "That provider isn't connected")
    return await _view(request)


@router.post("/ai/connections/{provider}/test", operation_id="testAiKey", tags=["ai"], response_model=s.AiTestResult)
async def test_key(provider: str, request: Request) -> Response:
    """Check the key, then ask the chosen model one tiny made-up question. No email goes with it."""
    accounts = _connecting(request)
    _spec(provider)
    user_id = request.state.user.id
    accounts.places.attempt(user_id)
    async with own_connection(request) as conn:
        model = await accounts.open(conn, user_id, provider)
    if model is None:
        raise ApiError(404, "not_found", "That provider isn't connected")
    problem: s.AiProblem | None = None
    with accounts.places.one(user_id):
        try:
            if not model.available:
                raise LlmNotConfigured
            await model.check(seconds=CHECK_SECONDS)
            reply = await model.complete(
                system='This is a test. Answer only with the JSON {"ok": true}.',
                user='{"test": true}',
                schema={
                    "type": "object",
                    "properties": {"ok": {"type": "boolean"}},
                    "required": ["ok"],
                    "additionalProperties": False,
                },
                max_tokens=1000,
                seconds=TEST_SECONDS,
            )
            try:
                if json.loads(reply.text).get("ok") is not True:
                    problem = "bad_answer"
            except (ValueError, AttributeError, RecursionError):
                problem = "bad_answer"
        except LlmError as exc:
            problem = _problem(exc)[0]
    if problem in (None, "bad_key"):
        async with own_connection(request) as conn:
            await accounts.set_state(conn, provider, refused=problem == "bad_key")
    return answer(s.AiTestResult(ok=problem is None, problem=problem), headers=_NO_STORE)


@router.delete("/ai/connections/{provider}", operation_id="removeAiKey", tags=["ai"], response_model=s.AiSettings)
async def remove_key(provider: str, request: Request) -> Response:
    """Delete the stored key. Doing it twice is harmless. The key stays valid at the provider."""
    _spec(provider)
    async with own_connection(request) as conn:
        await _accounts(request).remove(conn, provider)
    return await _view(request)


@router.put("/ai/choice", operation_id="chooseAi", tags=["ai"], response_model=s.AiSettings)
async def choose(request: Request, body: s.AiChoiceRequest) -> Response:
    """Who answers. Nothing else ever changes this, except removing the chosen connection (back to nobody)."""
    accounts = _accounts(request)
    if body.mode not in ("none", "own", "local"):
        raise ApiError(422, "validation_error", "That can't be chosen yet")
    if (body.mode == "own") != (body.provider is not None):
        raise ApiError(422, "validation_error", "Name a provider with your own account, and only then")
    async with own_connection(request) as conn:
        if body.provider is not None:
            _connecting(request)
            if body.provider not in {c.provider for c in await accounts.connections(conn)}:
                raise ApiError(404, "not_found", "That provider isn't connected")
        await accounts.choose(conn, body.mode, body.provider, now=clock.now())
    return await _view(request)


@router.put("/ai/classify", operation_id="chooseAiForClassify", tags=["ai"], response_model=s.AiSettings)
async def choose_classify(request: Request, body: s.AiClassifyRequest) -> Response:
    """The owner's switch: Classify on the chosen AI instead of Claude. Everyone else's Classify is on theirs."""
    if not request.state.user.is_owner:
        raise ApiError(422, "validation_error", "Classify already runs on the AI you choose")
    async with own_connection(request) as conn:
        if not await _accounts(request).set_classify(conn, body.chosen, now=clock.now()):
            raise ApiError(422, "validation_error", "Choose an AI first")
    return await _view(request)


@router.post("/ai/openrouter/start", operation_id="startOpenRouter", tags=["ai"], response_model=s.AiSignInStart)
async def start_sign_in(request: Request) -> Response:
    """Where to send the browser to sign in with OpenRouter (OAuth with PKCE, no registration)."""
    accounts = _connecting(request)
    accounts.places.attempt(request.state.user.id)
    state, verifier = random_value(), random_value()
    async with own_connection(request) as conn:
        await accounts.start_trip(conn, state, verifier, now=clock.now())
    query = urlencode(
        {
            "callback_url": f"{request.app.state.config.public_base_url}{SIGN_IN_PATH}",
            "code_challenge": challenge_of(verifier),
            "code_challenge_method": "S256",
            "limit": SIGN_IN_LIMIT,
            "expiration": SIGN_IN_EXPIRES,
            "key_label": "Winnowbox",
            "state": state,
        }
    )
    page = OPENROUTER_AUTH if accounts.standin is None else f"{accounts.standin}/openrouter/auth"
    return answer(s.AiSignInStart(url=f"{page}?{query}"), headers=_NO_STORE)


async def _exchange(accounts: AiAccounts, code: str, verifier: str) -> str:
    """OpenRouter's one-time code for a key of the person's."""
    address = OPENROUTER_EXCHANGE if accounts.standin is None else f"{accounts.standin}/openrouter/auth/keys"
    body = {"code": code, "code_verifier": verifier, "code_challenge_method": "S256"}
    try:
        async with (
            asyncio.timeout(CHECK_SECONDS),  # for all of it: an answer that trickles in ends too
            client_for(CHECK_SECONDS, accounts.transport) as client,
            client.stream("POST", address, json=body) as response,
        ):
            status = response.status_code
            raw = await read_capped(response, EXCHANGE_BYTES) if status == 200 else None
        data = None if raw is None else json.loads(raw)
    except (httpx.HTTPError, TimeoutError, ValueError, RecursionError):
        raise ApiError(409, "ai_unavailable", "OpenRouter could not be reached. Try again.") from None
    if status in (400, 403):
        raise ApiError(400, "ai_sign_in_expired", "That sign-in took too long or was used already. Start again.")
    key = data.get("key") if isinstance(data, dict) else None
    if not isinstance(key, str) or not KEY_PATTERN.fullmatch(key):
        raise ApiError(409, "ai_unavailable", "OpenRouter could not be reached. Try again.")
    return key


@router.post("/ai/openrouter/finish", operation_id="finishOpenRouter", tags=["ai"], response_model=s.AiSettings)
async def finish_sign_in(request: Request, body: s.AiSignInFinish) -> Response:
    """What OpenRouter sent the browser back with. The state works once, and only for the person who started."""
    accounts, spec = _connecting(request), PROVIDERS["openrouter"]
    user_id = request.state.user.id
    accounts.places.attempt(user_id)
    async with own_connection(request) as conn:
        verifier = await accounts.take_trip(conn, body.state, now=clock.now())  # used up, whatever follows
    if verifier is None:
        raise ApiError(400, "ai_sign_in_expired", "That sign-in took too long or was used already. Start again.")
    with accounts.places.one(user_id):
        key = await _exchange(accounts, body.code, verifier)
    async with own_connection(request) as conn:
        await accounts.save(conn, user_id, spec.key, key, spec.default_model, confirmed=False, now=clock.now())
    logger.info("an ai account was connected by sign-in")
    return await _view(request)
