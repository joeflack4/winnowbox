"""Which actions a row shows (guide sections 9.7, 10.5) and action form rules. Pure."""

from __future__ import annotations

from typing import TYPE_CHECKING

from app import skill_library
from app.domain.models import ActionDef, ActionHandler, GroupingSettings, Section
from app.runner.base import MAX_THREADS_PER_RUN

if TYPE_CHECKING:
    from collections.abc import Sequence

    from app.api.schemas import ActionInput, ActionPatch

__all__ = [
    "emails_per_call",
    "intersect_actions",
    "is_action_allowed",
    "per_call_limit",
    "resolve_actions",
    "validate_action_input",
]

#: Handlers of the actions that are forced first (and ``classify_all``, which lives in the top bar).
FORCED_HANDLERS: frozenset[str] = frozenset({"confirm_classification", "classify", "apply_to_jobs", "classify_all"})
#: Section base labels starting with this (ignoring case) get ``apply-to-jobs``.
JOB_PREFIX = "job"
#: Visibility types an owner-made action may use.
OWNER_VISIBILITY = frozenset({"all", "uncategorized", "label_prefix"})


#: What an action does for one email only: it replies in that email's thread, or works through its jobs.
ONE_EMAIL_HANDLERS = frozenset({"apply_to_jobs", "organize_hierarchy"})
ONE_EMAIL_SKILLS = frozenset({"list-job-postings-from-email"})


def per_call_limit(action: ActionDef) -> int:
    """The most emails one AI call of this action can take, whatever its setting. A library skill's listing says;
    built-in actions with no AI, and the ones above, take one."""
    if skill_library.is_library(action.skill):
        skill = skill_library.find(action.skill)
        return 1 if skill is None else skill.max_emails
    if action.kind != "skill" or action.handler in ONE_EMAIL_HANDLERS or action.skill in ONE_EMAIL_SKILLS:
        return 1
    return MAX_THREADS_PER_RUN


def emails_per_call(action: ActionDef) -> int:
    """How many emails one call takes now: the person's setting can only narrow ``per_call_limit``."""
    return per_call_limit(action) if action.together else 1


def _is_forced(action: ActionDef) -> bool:
    return action.forced or action.handler in FORCED_HANDLERS


def _forced_handler_for(section: Section) -> ActionHandler | None:
    if section.kind == "uncategorized":
        return "classify"
    if section.kind == "ai":
        return "confirm_classification"
    if (section.base_name or "").casefold().startswith(JOB_PREFIX):
        return "apply_to_jobs"
    return None


def is_action_allowed(action: ActionDef, section: Section, settings: GroupingSettings) -> bool:
    """True when ``action`` may be used on a thread in ``section``. Deleted and draft actions never are."""
    if action.deleted or action.draft:
        return False
    if action.handler in FORCED_HANDLERS:
        return action.handler == _forced_handler_for(section)
    vis = action.visibility
    if vis.type == "all":
        return True
    if vis.type == "uncategorized":
        return section.kind == "uncategorized"
    if vis.type == "ai":
        return section.kind == "ai"
    if vis.type == "label_prefix":
        prefix = (vis.prefix or "").strip().casefold()
        return (
            bool(prefix) and section.kind != "uncategorized" and (section.base_name or "").casefold().startswith(prefix)
        )
    return False  # top_bar: not a row action


#: Archive and Delete are fixed row buttons, never ordered actions (migration 0003 retires their seeded rows).
FIXED_ROW_HANDLERS = frozenset({"archive", "trash"})


def resolve_actions(section: Section, actions: Sequence[ActionDef], settings: GroupingSettings) -> list[ActionDef]:
    """Forced action first, then the owner's published actions allowed here, in the owner's order."""
    live = sorted((a for a in actions if not a.deleted), key=lambda a: a.position)
    result: list[ActionDef] = []
    wanted = _forced_handler_for(section)
    if wanted is not None:
        forced = next((a for a in live if a.handler == wanted and not a.draft), None)
        if forced is not None:
            result.append(forced)
    result.extend(
        a
        for a in live
        if not _is_forced(a) and a.handler not in FIXED_ROW_HANDLERS and is_action_allowed(a, section, settings)
    )
    return result


def intersect_actions(per_section: Sequence[Sequence[ActionDef]]) -> list[ActionDef]:
    """Actions allowed for every checked row, in the first row's order.

    ``apply_to_jobs`` is left out: it works on one email at a time (guide section 9.4).
    """
    if not per_section:
        return []
    common = set.intersection(*({a.id for a in actions} for actions in per_section))
    seen: set[object] = set()
    result: list[ActionDef] = []
    for action in per_section[0]:
        if action.id in common and action.id not in seen and action.handler != "apply_to_jobs":
            seen.add(action.id)
            result.append(action)
    return result


def validate_action_input(data: ActionInput | ActionPatch, current: ActionDef | None) -> list[str]:
    """Rules of the new-action form that the wire schema cannot express; ``[]`` means fine.

    ``data`` is an ``ActionInput`` (create) or an ``ActionPatch`` applied over ``current``.
    Whether a locked action may change is the store's rule (``action_locked``), not checked here.
    """
    fields = getattr(data, "model_fields_set", None)

    def pick(name: str, fallback: object) -> object:
        value = getattr(data, name, None)
        if current is None or fields is None or name in fields:
            return value
        return fallback

    label = pick("label", current.label if current else "")
    skill = pick("skill", current.skill if current else None)
    draft = pick("draft", current.draft if current else True)
    visibility = pick("visibility", current.visibility if current else None)
    errors: list[str] = []
    if not isinstance(label, str) or not label.strip():
        errors.append("The label is required")
    if draft is False and not (isinstance(skill, str) and skill.strip()):
        errors.append("A draft with no skill cannot be published")
    vis_type = getattr(visibility, "type", None)
    if vis_type is None:
        errors.append("Choose where the action shows")
    elif vis_type not in OWNER_VISIBILITY:
        errors.append("Choose everywhere, Uncategorized only, or labels starting with some text")
    elif vis_type == "label_prefix":
        prefix = getattr(visibility, "prefix", None)
        if not isinstance(prefix, str) or not prefix.strip():
            errors.append("Enter the text the label must start with")
    return errors
