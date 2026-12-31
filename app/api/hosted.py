"""Routes: Winnowbox's hosted AI, the switch in Settings, Privacy (``app/ai/hosted.py``).

Switching on saves when the person agreed and to which text, and chooses the hosted AI. Nothing else ever does.
Needs a session, and the change the CSRF token and Origin.
"""

from __future__ import annotations

from fastapi import Request, Response

from app.ai import hosted as hosting
from app.ai.accounts import AiAccounts
from app.ai.providers import PROVIDERS
from app.ai.who import gate_allows, hosted_model
from app.api import schemas as s
from app.api.ai import _mail
from app.api.common import answer, mailbox_of, own_connection, session_router
from app.core import clock
from app.core.config import DEFAULT_LLM_MODEL
from app.core.errors import ApiError

router = session_router()

_NOT_YET = "Not available yet: this Winnowbox has no AI model set up for its hosted AI."


def _connected(request: Request) -> bool:
    return not request.state.user.is_owner and mailbox_of(request) is not None


def _reader(request: Request, mode: str, chosen: str | None, hosted_on: bool, company: str) -> tuple[str, list[str]]:
    """Who the server would send this person's email to, as ``who_answers`` decides it."""
    config, user = request.app.state.config, request.state.user
    connected = _connected(request)
    if connected and not gate_allows(config, "skill"):
        return "nobody", []
    if mode == "own" and chosen in PROVIDERS:
        spec = PROVIDERS[chosen]
        return "own", [spec.name]
    if mode == "local":
        return "local", []
    if mode == "hosted":
        return ("hosted", ["Hugging Face", company]) if hosted_on else ("nobody", [])
    if user.is_owner:
        if config.llm_mode == "huggingface" and config.hf_token:
            price = hosting.PRICES.get(config.llm_model)
            return "deployment", ["Hugging Face", price.company if price else "the company that runs the model"]
        # The built-in sorter is for demo mode only: otherwise Fresh Start has no AI here.
        return ("built_in", []) if config.llm_mode == "fake" else ("nobody", [])
    return ("nobody", []) if connected else ("built_in", [])


async def _view(request: Request) -> Response:
    accounts: AiAccounts = request.app.state.ai
    config, user, now = request.app.state.config, request.state.user, clock.now()
    model = hosted_model(request)
    name = model[0].model if model else DEFAULT_LLM_MODEL
    price = model[1] if model else hosting.PRICES[DEFAULT_LLM_MODEL]
    version = hosting.terms_version(name, connected=_connected(request))
    cap, cap_everyone = hosting.micro(config.hosted_ai_daily_usd), hosting.micro(config.hosted_ai_daily_usd_all)
    async with own_connection(request) as conn:
        mode, chosen = await accounts.choice(conn)
        agreed = await hosting.agreement(conn)
        cur = await conn.execute(
            "select micro_usd from ai_spend where user_id = app_user_id() and day = %s", (now.date(),)
        )
        row = await cur.fetchone()
        used = int(row["micro_usd"]) if row else 0
        cur = await conn.execute("select hosted_everyone_room(%s, %s) as room", (now.date(), cap_everyone))
        room_row = await cur.fetchone()
        room = int(room_row["room"]) if room_row else 0
    on = mode == "hosted"
    current = agreed is not None and agreed[0] == version
    reader, recipients = _reader(request, mode, chosen, on and current and model is not None, price.company)
    typical = hosting.typical_action_cost(price)
    left = max(0, cap - used)
    if not user.is_owner:  # whichever runs out first
        left = min(left, max(0, cap_everyone - used))
        # What others use counts once little is left: before that its coarse steps would only mislead.
        if room < cap_everyone // 10:
            left = min(left, room)
    view = s.AiHosted(
        available=model is not None,
        unavailable_reason=None if model else _NOT_YET,
        on=on,
        needs_agreement=on and not current,
        version=version,
        statement=hosting.statement(price.company),
        agreed_at=agreed[1] if agreed else None,
        model=name,
        model_company=price.company,
        reader=reader,
        recipients=recipients,
        mail=_mail(request),
        unlimited=user.is_owner,
        daily_limit_micro_usd=cap,
        used_micro_usd=used,
        everyone_used_up=not user.is_owner and room < typical and room < cap - used,
        typical_action_micro_usd=typical,
        typical_action_emails=hosting.TYPICAL_EMAILS,
        typical_action_email_chars=hosting.TYPICAL_EMAIL_CHARS,
        actions_per_day=cap // typical,
        actions_left=left // typical,
        resets_at=hosting.resets_at(now),
    )
    return answer(view, headers={"Cache-Control": "no-store"})


@router.get("/ai/hosted", operation_id="getHostedAi", tags=["ai"], response_model=s.AiHosted)
async def overview(request: Request) -> Response:
    """Who reads this person's email, whether the hosted AI is on, its limit and what is used today."""
    return await _view(request)


@router.put("/ai/hosted", operation_id="switchHostedAi", tags=["ai"], response_model=s.AiHosted)
async def switch(request: Request, body: s.AiHostedRequest) -> Response:
    """On: agree to the current text and choose the hosted AI, in one step. Off: back to nobody, at once."""
    accounts: AiAccounts = request.app.state.ai
    model = hosted_model(request)
    async with own_connection(request) as conn:
        if not body.on:
            mode, _ = await accounts.choice(conn)
            if mode == "hosted":
                await accounts.choose(conn, "none", None, now=clock.now())
        else:
            if model is None:
                raise ApiError(409, "ai_unavailable", _NOT_YET)
            version = hosting.terms_version(model[0].model, connected=_connected(request))
            if body.version != version:
                raise ApiError(409, "ai_unavailable", "What you agree to has changed. Read it again, then switch on.")
            await conn.execute(
                "insert into ai_agreements (version, agreed_at) values (%s, %s) on conflict (user_id) "
                "do update set version = excluded.version, agreed_at = excluded.agreed_at",
                (version, clock.now()),
            )
            await accounts.choose(conn, "hosted", None, now=clock.now())
    return await _view(request)
