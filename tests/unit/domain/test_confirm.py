"""Confirm classification (guide sections 10.6 and 16.1)."""

from __future__ import annotations

import pytest

from app.domain.confirm import plan_confirm
from app.domain.models import ConfirmPlan
from tests.unit.domain.factories import SETTINGS, header, label

TRAVEL = label("Travel")
AI_TRAVEL = label("?Travel")
JOB = label("job-hunt")
AI_JOB = label("?job-hunt")
LABELS = [TRAVEL, AI_TRAVEL, JOB, AI_JOB]


@pytest.mark.parametrize(
    ("have", "ai", "labels", "expected"),
    [
        # one call: add x and remove ?x
        ({"L_?Travel"}, AI_TRAVEL, LABELS, ConfirmPlan("modify", "Travel", ("L_Travel",), ("L_?Travel",))),
        # only this section's label is removed; the other AI label stays
        (
            {"L_?Travel", "L_?job-hunt"},
            AI_JOB,
            LABELS,
            ConfirmPlan("modify", "job-hunt", ("L_job-hunt",), ("L_?job-hunt",)),
        ),
        # both labels present: still one add and one remove
        ({"L_?Travel", "L_Travel"}, AI_TRAVEL, LABELS, ConfirmPlan("modify", "Travel", ("L_Travel",), ("L_?Travel",))),
        # the base label does not exist yet
        ({"L_?Travel"}, AI_TRAVEL, [AI_TRAVEL], ConfirmPlan("modify", "Travel", (None,), ("L_?Travel",), True)),
        # base matched ignoring case, stored spelling used
        (
            {"L_?Travel"},
            AI_TRAVEL,
            [label("TRAVEL"), AI_TRAVEL],
            ConfirmPlan("modify", "TRAVEL", ("L_TRAVEL",), ("L_?Travel",)),
        ),
        # already confirmed: x without ?x
        ({"L_Travel"}, AI_TRAVEL, LABELS, ConfirmPlan("already_confirmed", "Travel")),
        ({"L_Travel", "L_?job-hunt"}, AI_TRAVEL, LABELS, ConfirmPlan("already_confirmed", "Travel")),
        # changed meanwhile: neither label
        (set(), AI_TRAVEL, LABELS, ConfirmPlan("not_applicable", "Travel")),
        ({"L_job-hunt"}, AI_TRAVEL, LABELS, ConfirmPlan("not_applicable", "Travel")),
        # the base does not exist and the AI label is gone from the thread
        ({"INBOX"}, AI_TRAVEL, [AI_TRAVEL], ConfirmPlan("not_applicable", "Travel")),
    ],
)
def test_plan_confirm(have: set[str], ai: object, labels: list[object], expected: ConfirmPlan) -> None:
    assert plan_confirm(header("t1", have | {"INBOX"}), ai, labels, SETTINGS) == expected  # type: ignore[arg-type]


def test_a_label_without_the_ai_prefix_is_not_applicable() -> None:
    plan = plan_confirm(header("t1", {"L_Travel"}), TRAVEL, LABELS, SETTINGS)
    assert plan.outcome == "not_applicable"


def test_system_label_with_the_same_name_is_not_the_base() -> None:
    labels = [label("Travel", id="Travel", type="system"), AI_TRAVEL]
    plan = plan_confirm(header("t1", {"L_?Travel"}), AI_TRAVEL, labels, SETTINGS)
    assert plan.create_base and plan.add == (None,)
