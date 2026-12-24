"""Stripe through its web API: the few calls we need, with httpx, which the app already uses. No card number comes here.

``StripeApi`` talks to Stripe. ``StandInApi`` answers in its place without a network, for trying the whole flow on
one's own computer. Both are used the same way, and both make the same signed messages count.
"""

from __future__ import annotations

import hashlib
import hmac
import json
import time
from datetime import UTC, datetime, timedelta
from typing import Any, Protocol
from uuid import uuid4

import httpx

from app.billing.plans import PLANS, find_plan, lookup_key

__all__ = [
    "BadSignature",
    "BillingApi",
    "StandInApi",
    "StripeApi",
    "StripeError",
    "read_event",
    "sign",
    "subscription_row",
]

API = "https://api.stripe.com/v1"
#: The version of Stripe's answers that this file reads.
API_VERSION = "2026-10-28.basil"
TIMEOUT_SECONDS = 8.0
SIGNATURE_AGE_SECONDS = 300


class StripeError(Exception):
    """Stripe didn't do what was asked. Holds a status, never Stripe's words."""

    def __init__(self, status: int) -> None:
        super().__init__(f"stripe answered {status}")
        self.status = status


class BadSignature(Exception):
    """A message that Stripe didn't sign, or an old one."""


class BillingApi(Protocol):
    async def post(self, path: str, data: dict[str, str]) -> dict[str, Any]: ...
    async def get(self, path: str, params: dict[str, str]) -> dict[str, Any]: ...


class StripeApi:
    def __init__(self, secret_key: str) -> None:
        self._key = secret_key

    def __repr__(self) -> str:
        return "StripeApi(<key hidden>)"

    async def _call(self, method: str, path: str, **kwargs: Any) -> dict[str, Any]:
        try:
            async with httpx.AsyncClient(timeout=TIMEOUT_SECONDS) as client:
                r = await client.request(
                    method,
                    f"{API}/{path}",
                    headers={"Authorization": f"Bearer {self._key}", "Stripe-Version": API_VERSION},
                    **kwargs,
                )
        except httpx.HTTPError:
            raise StripeError(0) from None
        if r.status_code != 200:
            raise StripeError(r.status_code)
        body: dict[str, Any] = r.json()
        return body

    async def post(self, path: str, data: dict[str, str]) -> dict[str, Any]:
        return await self._call("POST", path, data=data)

    async def get(self, path: str, params: dict[str, str]) -> dict[str, Any]:
        return await self._call("GET", path, params=params)


class StandInApi:
    """Pays at once with no money: the checkout "page" is our own page, and the message that follows is signed."""

    def __init__(self, app_url: str) -> None:
        self._app_url = app_url
        self.subscriptions: dict[str, dict[str, Any]] = {}

    async def post(self, path: str, data: dict[str, str]) -> dict[str, Any]:
        if path == "customers":
            return {"id": f"cus_standin_{uuid4().hex}"}
        if path == "checkout/sessions":
            plan = find_plan(data["line_items[0][price]"].removeprefix("price_"))
            assert plan is not None
            sub = f"sub_standin_{uuid4().hex}"
            self.subscriptions[sub] = {
                "id": sub,
                "customer": data["customer"],
                "status": "active",
                "cancel_at": None,
                "cancel_at_period_end": False,
                "items": {
                    "data": [
                        {
                            "current_period_end": int((datetime.now(UTC) + timedelta(days=30)).timestamp()),
                            "price": {"lookup_key": lookup_key(plan)},
                        }
                    ]
                },
            }
            return {"id": f"cs_{uuid4().hex}", "url": data["success_url"], "subscription": sub}
        if path == "billing_portal/sessions":
            return {"url": data["return_url"]}
        return {}

    async def get(self, path: str, params: dict[str, str]) -> dict[str, Any]:
        if path == "prices":
            plan = next(p for p in PLANS if lookup_key(p) == params["lookup_keys[]"])
            price = {"id": f"price_{plan.id}", "currency": "usd", "unit_amount": plan.usd_per_month * 100,
                     "recurring": {"interval": "month", "interval_count": 1}}  # fmt: skip
            return {"data": [price]}
        if path == "subscriptions":
            return {"data": [s for s in self.subscriptions.values() if s["customer"] == params["customer"]]}
        return self.subscriptions[path.removeprefix("subscriptions/")]


def sign(body: bytes, secret: str, at: int) -> str:
    """The ``Stripe-Signature`` header for ``body``."""
    mac = hmac.new(secret.encode(), f"{at}.".encode() + body, hashlib.sha256).hexdigest()
    return f"t={at},v1={mac}"


def read_event(body: bytes, header: str, secret: str, *, at: float | None = None) -> dict[str, Any]:
    """The message, if the signature is right for these exact bytes and not older than five minutes."""
    parts = [p.partition("=") for p in header.split(",")]
    stamps = [v for k, _, v in parts if k.strip() == "t"]
    if len(stamps) != 1 or not stamps[0].isdigit() or len(stamps[0]) > 12:
        raise BadSignature
    if abs((time.time() if at is None else at) - int(stamps[0])) > SIGNATURE_AGE_SECONDS:
        raise BadSignature
    expected = sign(body, secret, int(stamps[0])).partition("v1=")[2]
    if not any(k.strip() == "v1" and hmac.compare_digest(v.encode(), expected.encode()) for k, _, v in parts):
        raise BadSignature
    event = json.loads(body)
    if not isinstance(event, dict) or not isinstance(event.get("id"), str) or not isinstance(event.get("type"), str):
        raise BadSignature
    return event


def _date(seconds: Any) -> datetime | None:
    return datetime.fromtimestamp(seconds, UTC) if isinstance(seconds, int) and seconds else None


def subscription_row(sub: dict[str, Any]) -> dict[str, Any]:
    """What we keep of a subscription."""
    keys = {lookup_key(p): p.id for p in PLANS if p.usd_per_month}
    items = sub["items"]["data"]

    def plan_of(item: dict[str, Any]) -> str | None:
        # Also by metadata: after a price change, an old price no longer has the lookup key.
        price = item["price"]
        found = find_plan((price.get("metadata") or {}).get("winnowbox_plan"))
        return keys.get(price.get("lookup_key")) or (found.id if found else None)

    item = next((i for i in items if plan_of(i)), items[0] if items else None)
    period_ends = _date(item.get("current_period_end")) if item else None
    customer = sub["customer"]
    return {
        "id": sub["id"],
        "customer_id": customer if isinstance(customer, str) else customer["id"],
        "status": sub["status"],
        "plan": plan_of(item) if item else None,
        "ends_at": _date(sub.get("cancel_at")) or (period_ends if sub.get("cancel_at_period_end") else None),
        "period_ends_at": period_ends,
    }
