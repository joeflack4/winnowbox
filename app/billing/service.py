"""Checkout, the customer portal and Stripe's messages.

- **Coming back from Stripe proves nothing.** Only a signed message does, and it only says that something changed: we
  then ask Stripe how the subscription is now, and save that. So late, repeated and out-of-order messages do no harm.
- No database connection is held while we wait for Stripe. A lease lets one checkout for each person, and one message
  for each customer, run at a time.
"""

from __future__ import annotations

import json
import time
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from dataclasses import dataclass
from datetime import datetime
from typing import Any
from uuid import UUID, uuid4

from app.billing.plans import Plan, PlanId, find_plan, lookup_key
from app.billing.stripe import BadSignature, BillingApi, StandInApi, StripeError, read_event, sign, subscription_row
from app.core.auth import User
from app.core.config import PaymentsMode
from app.core.db import Database
from app.core.errors import ApiError

__all__ = ["Billing", "Current", "current_plan"]

#: Longer than the calls to Stripe can take: five of 8 seconds.
LEASE_SECONDS = 60
#: Statuses that a second subscription must not be added to.
ONGOING = frozenset({"active", "trialing", "past_due", "unpaid", "paused"})
_STATE = {"active": "paid", "trialing": "paid", "past_due": "problem", "unpaid": "problem", "incomplete": "pending"}
_RANK = {"paid": 3, "problem": 2, "pending": 1}
_SUBSCRIPTION_EVENTS = frozenset(
    f"customer.subscription.{x}" for x in ("created", "updated", "deleted", "paused", "resumed")
)


@dataclass(frozen=True)
class Current:
    plan: PlanId = "free"
    state: str = "free"
    renews_at: datetime | None = None
    ends_at: datetime | None = None


async def current_plan(conn: Any, mode: PaymentsMode) -> Current:
    """The person's plan, on their own connection."""
    if mode == "off":
        return Current()
    cur = await conn.execute(
        "select s.plan, s.status, s.ends_at, s.period_ends_at from subscriptions s "
        "join payment_customers c using (user_id, customer_id) where c.mode = %s order by s.updated_at desc",
        (mode,),
    )
    best = Current()
    for row in await cur.fetchall():
        state, plan = _STATE.get(row["status"]), find_plan(row["plan"])
        if state and plan and _RANK[state] > _RANK.get(best.state, 0):
            best = Current(plan.id, state, None if row["ends_at"] else row["period_ends_at"], row["ends_at"])
    return best


class Billing:
    """Lives on ``app.state.billing``. ``api`` is ``None`` when payments are off."""

    def __init__(
        self, db: Database, mode: PaymentsMode, api: BillingApi | None, webhook_secret: str, app_url: str
    ) -> None:
        self._db = db
        self.mode = mode
        self._api = api
        self._secret = webhook_secret
        self._app_url = app_url

    def _require(self) -> BillingApi:
        if self._api is None:
            raise ApiError(403, "payments_closed", "Payments aren't open yet")
        return self._api

    @asynccontextmanager
    async def _lease(self, key: str) -> AsyncIterator[UUID]:
        token = uuid4()
        async with self._db.billing() as conn:
            cur = await conn.execute(
                "insert into leases (key, token, until) values (%s, %s, now() + make_interval(secs => %s)) "
                "on conflict (key) do update set token = excluded.token, until = excluded.until "
                "where leases.until < now() returning key",
                (key, token, LEASE_SECONDS),
            )
            got = await cur.fetchone()
        if got is None:
            raise ApiError(429, "rate_limited", "Busy. Try again in a moment.", headers={"Retry-After": "5"})
        try:
            yield token
        finally:
            async with self._db.billing() as conn:
                await conn.execute("delete from leases where key = %s and token = %s", (key, token))

    async def _customer(self, user_id: UUID) -> dict[str, Any] | None:
        async with self._db.billing() as conn:
            cur = await conn.execute(
                "select customer_id, open_checkout_id from payment_customers where user_id = %s and mode = %s",
                (user_id, self.mode),
            )
            return await cur.fetchone()

    async def checkout(self, user: User, plan: Plan) -> str:
        """The address of the page where the person pays, or of the portal if they already have a plan."""
        api = self._require()
        async with self._lease(f"checkout:{self.mode}:{user.id}"):
            try:
                url, subscription = await self._checkout(api, user, plan)
            except StripeError as exc:
                raise ApiError(502, "payments_unavailable", "Payment isn't available right now") from exc
        if isinstance(api, StandInApi) and subscription:
            await self._stand_in_message(subscription)
        return url

    async def _checkout(self, api: BillingApi, user: User, plan: Plan) -> tuple[str, str | None]:
        customer = await self._customer(user.id)
        if customer is None:
            made = await api.post("customers", {"email": user.email, "metadata[user_id]": str(user.id)})
            async with self._db.billing() as conn:
                await conn.execute(
                    "insert into payment_customers (user_id, mode, customer_id) values (%s, %s, %s)",
                    (user.id, self.mode, made["id"]),
                )
            customer = {"customer_id": made["id"], "open_checkout_id": None}
        customer_id = customer["customer_id"]
        # Close the earlier page first; if it was paid just now, the list shows it.
        await self._expire_checkout(api, customer["open_checkout_id"])
        # Ask Stripe, not our table: a payment's message may not have arrived yet.
        existing = await api.get("subscriptions", {"customer": customer_id, "status": "all", "limit": "100"})
        if any(s["status"] in ONGOING for s in existing["data"]):
            return await self._portal(api, customer_id), None

        prices = (await api.get("prices", {"lookup_keys[]": lookup_key(plan), "active": "true", "limit": "1"}))["data"]
        price = prices[0] if prices else {}
        every = price.get("recurring") or {}
        if (price.get("currency"), price.get("unit_amount"), every.get("interval"), every.get("interval_count")) != (
            "usd", plan.usd_per_month * 100, "month", 1,
        ):  # fmt: skip
            raise StripeError(0)  # never charge another amount than the one our page shows
        session = await api.post(
            "checkout/sessions",
            {
                "mode": "subscription",
                "customer": customer_id,
                "line_items[0][price]": price["id"],
                "line_items[0][quantity]": "1",
                "client_reference_id": str(user.id),
                "success_url": f"{self._app_url}/plans?from=checkout",
                "cancel_url": f"{self._app_url}/plans",
            },
        )
        async with self._db.billing() as conn:
            await conn.execute(
                "update payment_customers set open_checkout_id = %s where user_id = %s and mode = %s",
                (session["id"], user.id, self.mode),
            )
        return str(session["url"]), session.get("subscription")

    async def _portal(self, api: BillingApi, customer_id: str) -> str:
        made = await api.post(
            "billing_portal/sessions", {"customer": customer_id, "return_url": f"{self._app_url}/plans"}
        )
        return str(made["url"])

    @asynccontextmanager
    async def closing(self, user: User) -> AsyncIterator[None]:
        """Held while an account is deleted: no checkout can start meanwhile, and nothing may be left that would go
        on charging. 409 ``plan_active`` while a plan renews."""
        if self._db.split and self.mode == "off":  # no checkout can start, and the billing role may not be granted
            await self._refuse_if_charging(user.id)
            yield
            return
        async with self._lease(f"checkout:{self.mode}:{user.id}"):
            await self._refuse_if_charging(user.id)
            yield

    async def _refuse_if_charging(self, user_id: UUID) -> None:
        running = ApiError(
            409, "plan_active", "You have a paid plan. End it on the Plans page first, then delete your account."
        )
        async with self._db.connection(user_id) as conn:  # real money taken in a mode we can't ask Stripe about now
            cur = await conn.execute(
                "select 1 from subscriptions s join payment_customers c using (user_id, customer_id) "
                "where s.user_id = %s and c.mode = 'live' and c.mode <> %s and s.status = any(%s) "
                "and s.ends_at is null",
                (user_id, self.mode, list(ONGOING)),
            )
            if await cur.fetchone() is not None:
                raise running
        api = self._api
        if api is None or self.mode == "standin":  # off, or no money at all
            return
        customer = await self._customer(user_id)
        if customer is None:
            return
        try:  # ask Stripe, not our table, and close a payment page that is still open
            await self._expire_checkout(api, customer["open_checkout_id"])
            found = await api.get(
                "subscriptions", {"customer": customer["customer_id"], "status": "all", "limit": "100"}
            )
        except StripeError as exc:
            raise ApiError(502, "payments_unavailable", "Payment isn't available right now. Try again later.") from exc
        for sub in found["data"]:
            ending = sub.get("cancel_at") or sub.get("cancel_at_period_end")
            if sub["status"] in ONGOING | {"incomplete"} and not ending:
                raise running

    async def _expire_checkout(self, api: BillingApi, checkout_id: str | None) -> None:
        if not checkout_id:
            return
        try:
            await api.post(f"checkout/sessions/{checkout_id}/expire", {})
        except StripeError as exc:
            if exc.status != 400:  # 400: already expired or paid
                raise

    async def portal(self, user: User) -> str:
        """Stripe's page for changing or ending a plan."""
        api = self._require()
        customer = await self._customer(user.id)
        if customer is None:
            raise ApiError(404, "not_found", "There is no plan to manage")
        try:
            return await self._portal(api, customer["customer_id"])
        except StripeError as exc:
            raise ApiError(502, "payments_unavailable", "Payment isn't available right now") from exc

    async def message(self, body: bytes, signature: str) -> None:
        """Handle one message from Stripe. An ``ApiError`` of 5xx or 429 makes Stripe send it again."""
        api = self._require()
        try:
            event = read_event(body, signature, self._secret)
        except (BadSignature, ValueError):
            raise ApiError(400, "validation_error", "Bad signature") from None
        if bool(event.get("livemode")) != (self.mode == "live"):
            raise ApiError(400, "validation_error", "Wrong mode")
        thing = (event.get("data") or {}).get("object") or {}
        if event["type"] in _SUBSCRIPTION_EVENTS:
            subscription = thing.get("id")
        elif event["type"] == "checkout.session.completed":
            subscription = thing.get("subscription")
        else:
            return
        customer = thing.get("customer")
        if not isinstance(customer, str) or not isinstance(subscription, str) or not subscription.startswith("sub_"):
            return
        async with self._db.billing() as conn:
            cur = await conn.execute(
                "select user_id from payment_customers where customer_id = %s and mode = %s", (customer, self.mode)
            )
            owner = await cur.fetchone()
        if owner is None:
            return
        # One message at a time for each customer, so that an older answer can't be saved over a newer one.
        key = f"customer:{customer}"
        async with self._lease(key) as token:
            try:
                now = subscription_row(await api.get(f"subscriptions/{subscription}", {}))
            except StripeError as exc:
                raise ApiError(502, "payments_unavailable", "Try again") from exc
            async with self._db.billing() as conn:
                cur = await conn.execute("select 1 from leases where key = %s and token = %s for update", (key, token))
                if await cur.fetchone() is None:
                    raise ApiError(502, "payments_unavailable", "Try again")
                cur = await conn.execute(
                    "insert into payment_events (id, type) values (%s, %s) on conflict (id) do nothing returning id",
                    (event["id"], event["type"]),
                )
                if await cur.fetchone() is None or now["customer_id"] != customer:
                    return
                await conn.execute(
                    "insert into subscriptions (id, user_id, customer_id, plan, status, ends_at, period_ends_at) values "
                    "(%(id)s, %(user)s, %(customer_id)s, %(plan)s, %(status)s, %(ends_at)s, %(period_ends_at)s) "
                    "on conflict (id) do update set plan = excluded.plan, status = excluded.status, "
                    "ends_at = excluded.ends_at, period_ends_at = excluded.period_ends_at, updated_at = now() "
                    "where subscriptions.customer_id = excluded.customer_id",
                    {**now, "user": owner["user_id"]},
                )

    async def _stand_in_message(self, subscription: str) -> None:
        api = self._require()
        made = await api.get(f"subscriptions/{subscription}", {})
        event = {"id": f"evt_{uuid4().hex}", "type": "customer.subscription.created", "livemode": False,
                 "data": {"object": {"id": subscription, "customer": made["customer"]}}}  # fmt: skip
        body = json.dumps(event).encode()
        await self.message(body, sign(body, self._secret, int(time.time())))
