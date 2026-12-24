"""The plans. The only place with prices."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Literal

__all__ = ["PLANS", "PRICES_ARE_EXAMPLES", "Plan", "PlanId", "find_plan", "lookup_key"]

PlanId = Literal["free", "plus", "pro"]

#: EXAMPLE PRICES. Joe hasn't decided them yet. While this is true, the page says so.
PRICES_ARE_EXAMPLES = True


@dataclass(frozen=True)
class Plan:
    id: PlanId
    name: str
    usd_per_month: int
    for_whom: str
    includes: tuple[str, ...]


PLANS: tuple[Plan, ...] = (
    Plan(
        "free",
        "Free",
        0,
        "Trying Winnowbox",
        ("Everyday inbox with a sample mailbox", "Fresh Start for 100 emails in total"),
    ),
    Plan(
        "plus",
        "Plus",
        9,
        "Sorting out one full mailbox",
        ("Everything in Free", "Planned: Fresh Start for up to 3,000 emails at a time"),
    ),
    Plan(
        "pro",
        "Pro",
        19,
        "Keeping it sorted",
        ("Everything in Plus", "Planned: your own AI account", "Planned: new email labelled as it arrives"),
    ),
)


def find_plan(plan_id: object) -> Plan | None:
    return next((p for p in PLANS if p.id == plan_id), None)


def lookup_key(plan: Plan) -> str:
    """How a plan's price is found in Stripe."""
    return f"winnowbox_{plan.id}_monthly"
