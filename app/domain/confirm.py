"""Confirm classification (guide section 10.6). Pure: decides the one Gmail call, makes none."""

from __future__ import annotations

from typing import TYPE_CHECKING

from app.domain.models import ConfirmPlan, GmailLabel, GroupingSettings, ThreadHeader

if TYPE_CHECKING:
    from collections.abc import Sequence

__all__ = ["plan_confirm"]


def plan_confirm(
    header: ThreadHeader,
    ai_label: GmailLabel,
    labels: Sequence[GmailLabel],
    settings: GroupingSettings,
) -> ConfirmPlan:
    """Plan confirming thread ``header`` in the section of ``ai_label`` (``?x``).

    Only that label is removed; ``x`` is added in the same call. When ``x`` does not exist
    yet the plan has ``create_base`` and a ``None`` in ``add`` for the caller to fill in.
    """
    prefix = settings.ai_prefix
    base_name = ai_label.name[len(prefix) :].strip() if prefix and ai_label.name.startswith(prefix) else ""
    if not base_name:
        return ConfirmPlan(outcome="not_applicable", base_name=ai_label.name)
    folded = base_name.casefold()
    base = next((lb for lb in labels if lb.type == "user" and lb.name.casefold() == folded), None)
    if ai_label.id not in header.label_ids:
        if base is not None and base.id in header.label_ids:
            return ConfirmPlan(outcome="already_confirmed", base_name=base.name)
        return ConfirmPlan(outcome="not_applicable", base_name=base.name if base else base_name)
    if base is None:
        return ConfirmPlan(outcome="modify", base_name=base_name, add=(None,), remove=(ai_label.id,), create_base=True)
    return ConfirmPlan(outcome="modify", base_name=base.name, add=(base.id,), remove=(ai_label.id,))
