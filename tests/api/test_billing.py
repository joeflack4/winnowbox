"""Plans and payment: off means off, and only Stripe's signed messages change a plan."""

from __future__ import annotations

import json
import time
from typing import Any

import pytest

from app.billing.stripe import BadSignature, StandInApi, read_event, sign
from app.core.config import ConfigError, load_config
from tests.api.test_isolation import sign_up
from tests.conftest import Wb, WbFactory

SECRET = "whsec_test"


async def test_off_shows_the_plans_and_takes_no_payment(wb: Wb) -> None:
    info = (await wb.get("/api/billing")).json()
    assert info["payments"] == "off" and info["prices_are_examples"] is True
    assert [(p["id"], p["usd_per_month"]) for p in info["plans"]] == [("free", 0), ("plus", 9), ("pro", 19)]
    assert info["current"] == {"plan": "free", "state": "free", "renews_at": None, "ends_at": None}
    for path, body in (("checkout", {"plan": "plus"}), ("portal", None), ("webhook", {})):
        r = await wb.post(f"/api/billing/{path}", body)
        assert (r.status_code, r.json()["error"]["code"]) == (403, "payments_closed"), path


async def send(wb: Wb, event: dict[str, Any], *, secret: str | None = None) -> int:
    billing = wb.app.state.billing
    body = json.dumps(event).encode()
    header = sign(body, secret or billing._secret, int(time.time()))
    r = await wb.client.post("/api/billing/webhook", content=body, headers={"Stripe-Signature": header})
    return r.status_code


async def test_a_stand_in_payment_from_start_to_end(make_wb: WbFactory) -> None:
    wb = await make_wb(env={"PAYMENTS_MODE": "standin", "SIGNUPS_OPEN": "1"})
    bea = await sign_up(wb)
    r = await bea.post("/api/billing/checkout", {"plan": "plus"})
    assert r.status_code == 200 and r.json()["url"].endswith("/plans?from=checkout")
    mine = (await bea.get("/api/billing")).json()["current"]
    assert (mine["plan"], mine["state"]) == ("plus", "paid") and mine["renews_at"]
    assert (await wb.get("/api/billing")).json()["current"]["plan"] == "free"  # the owner didn't pay
    # a second checkout leads to the portal, not to a second subscription
    api: StandInApi = wb.app.state.billing._api
    assert (await bea.post("/api/billing/checkout", {"plan": "pro"})).json()["url"].endswith("/plans")
    assert len(api.subscriptions) == 1

    sub = next(iter(api.subscriptions.values()))
    event = {"id": "evt_1", "type": "customer.subscription.updated", "livemode": False,
             "data": {"object": {"id": sub["id"], "customer": sub["customer"], "status": "canceled"}}}  # fmt: skip
    # the message says "cancelled", Stripe says it's active: what Stripe says now counts
    assert await send(wb, event) == 204
    assert (await bea.get("/api/billing")).json()["current"]["state"] == "paid"
    sub["status"] = "canceled"
    assert await send(wb, event) == 204  # the same message again does nothing
    assert (await bea.get("/api/billing")).json()["current"]["state"] == "paid"
    assert await send(wb, {**event, "id": "evt_2"}) == 204
    assert (await bea.get("/api/billing")).json()["current"]["plan"] == "free"

    assert await send(wb, {**event, "id": "evt_3"}, secret="someone else's") == 400
    assert await send(wb, {**event, "id": "evt_4", "livemode": True}) == 400


def test_signatures() -> None:
    body = b'{"id": "evt_1", "type": "x"}'
    good = sign(body, SECRET, 1000)
    assert read_event(body, good, SECRET, at=1100)["id"] == "evt_1"
    assert read_event(body, good.replace(",", ",v1=00,"), SECRET, at=1100)  # one right signature is enough
    for bad_body, header, at in (
        (body + b" ", good, 1100),
        (body, good, 1301),
        (body, good, 600),
        (body, "", 1000),
        (body, "t=1000", 1000),
        (body, "t=1000,t=1000," + good.partition(",")[2], 1000),
        (body, good.replace("1000", "1001"), 1000),
    ):
        with pytest.raises(BadSignature):
            read_event(bad_body, header, SECRET, at=at)


@pytest.mark.parametrize(
    "env",
    [
        {"PAYMENTS_MODE": "standin", "K_SERVICE": "x", "PUBLIC_BASE_URL": "https://app.example.com"},
        {"PAYMENTS_MODE": "test"},
        {"PAYMENTS_MODE": "live", "WINNOWBOX_STRIPE": '{"secret_key": "sk_live_x", "webhook_secret": "w"}'},
        {"PAYMENTS_MODE": "test", "WINNOWBOX_STRIPE": '{"secret_key": "sk_live_x", "webhook_secret": "w"}'},
        {"PAYMENTS_MODE": "yes"},
    ],
)
def test_unsafe_settings_are_refused(env: dict[str, str]) -> None:
    with pytest.raises(ConfigError) as e:
        load_config({"DATABASE_URL": "postgresql://x", **env})
    assert "sk_live" not in str(e.value)
