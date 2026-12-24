"""Routes: plans and payment. Off unless ``PAYMENTS_MODE`` says otherwise."""

from __future__ import annotations

from fastapi import Depends, Request, Response

from app.api import schemas as s
from app.api.common import Conn, IdemKey, answer, idempotent, release, session_router, stored
from app.billing.plans import PLANS, PRICES_ARE_EXAMPLES, find_plan
from app.billing.service import Billing, current_plan
from app.core.auth import SessionData, require_session, signed_message
from app.core.errors import ApiError
from app.core.idempotency import StoredResponse

router = session_router()


def billing_of(request: Request) -> Billing:
    billing: Billing = request.app.state.billing
    return billing


@router.get("/billing", operation_id="getBilling", tags=["billing"], response_model=s.BillingInfo)
async def get_billing(request: Request, conn: Conn) -> Response:
    """The plans, and the person's own."""
    mode = billing_of(request).mode
    mine = await current_plan(conn, mode)
    plans = [
        s.Plan(id=p.id, name=p.name, usd_per_month=p.usd_per_month, for_whom=p.for_whom, includes=list(p.includes))
        for p in PLANS
    ]
    current = s.CurrentPlan.model_validate(
        {"plan": mine.plan, "state": mine.state, "renews_at": mine.renews_at, "ends_at": mine.ends_at}
    )
    return answer(s.BillingInfo(payments=mode, prices_are_examples=PRICES_ARE_EXAMPLES, plans=plans, current=current))


@router.post("/billing/checkout", operation_id="startCheckout", tags=["billing"], response_model=s.PageAddress)
async def start_checkout(
    request: Request,
    body: s.CheckoutRequest,
    conn: Conn,
    session: SessionData = Depends(require_session),  # noqa: B008
    key: IdemKey = None,
) -> Response:
    """The address of Stripe's page for paying. 403 ``payments_closed`` when payments are off."""

    async def handler() -> StoredResponse:
        plan = find_plan(body.plan)
        if plan is None or plan.usd_per_month == 0:
            raise ApiError(422, "validation_error", "Choose a plan that has a price")
        await release(conn)
        return stored(s.PageAddress(url=await billing_of(request).checkout(session.user, plan)))

    return await idempotent(request, conn, key, handler)


@router.post("/billing/portal", operation_id="openPortal", tags=["billing"], response_model=s.PageAddress)
async def open_portal(
    request: Request,
    conn: Conn,
    session: SessionData = Depends(require_session),  # noqa: B008
    key: IdemKey = None,
) -> Response:
    """The address of Stripe's page for changing or ending a plan. 403 ``payments_closed`` when payments are off."""

    async def handler() -> StoredResponse:
        await release(conn)
        return stored(s.PageAddress(url=await billing_of(request).portal(session.user)))

    return await idempotent(request, conn, key, handler)


@router.post("/billing/webhook", operation_id="billingWebhook", tags=["billing"], status_code=204,
             response_class=Response, dependencies=[Depends(signed_message)])  # fmt: skip
async def billing_webhook(request: Request) -> Response:
    """A message from Stripe. No session: the signature on the exact bytes is the proof."""
    await billing_of(request).message(await request.body(), request.headers.get("stripe-signature", ""))
    return Response(status_code=204)
