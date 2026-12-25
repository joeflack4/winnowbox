"""Inbox sections and labels (guide sections 9.1, 9.4, 9.5). Pure."""

from __future__ import annotations

from dataclasses import replace
from typing import TYPE_CHECKING

from app.domain.models import (
    ActionDef,
    GmailLabel,
    GroupingSettings,
    Section,
    ThreadHeader,
)

if TYPE_CHECKING:
    from collections.abc import Sequence

__all__ = ["IGNORED_LABEL", "build_sections", "chips_for", "is_groupable", "is_ignored", "move_labels", "to_label_view"]

UNCATEGORIZED_KEY = "uncategorized"
UNCATEGORIZED_TITLE = "Uncategorized"
#: The Gmail label of an ignored email. Never a group or a label to classify into, whatever the settings say.
IGNORED_LABEL = "ignored"
IGNORED_KEY = "ignored"
IGNORED_TITLE = "Ignored"


def is_ignored(name: str) -> bool:
    return name.casefold() == IGNORED_LABEL


def _excluded(name: str, settings: GroupingSettings) -> bool:
    folded = name.casefold()
    if is_ignored(name):
        return True
    if any(p and folded.startswith(p.casefold()) for p in settings.non_group_prefixes):
        return True
    return folded in {n.casefold() for n in settings.non_group_names}


def _ai_base(name: str, settings: GroupingSettings) -> str | None:
    """The base name when ``name`` has the AI prefix and something after it, else ``None``."""
    prefix = settings.ai_prefix
    if prefix and name.startswith(prefix):
        base = name[len(prefix) :].strip()
        return base or None
    return None


def is_groupable(label: GmailLabel, settings: GroupingSettings) -> bool:
    """A user label not excluded by a non-group prefix or name (an AI label is judged by its base too)."""
    if label.type != "user" or _excluded(label.name, settings):
        return False
    base = _ai_base(label.name, settings)
    return base is None or not _excluded(base, settings)


def to_label_view(label: GmailLabel, settings: GroupingSettings) -> tuple[bool, str, bool]:
    """``(is_ai, base_name, groupable)``. ``base_name`` is the name without the AI prefix for an AI label."""
    groupable = is_groupable(label, settings)
    base = _ai_base(label.name, settings) if groupable else None
    return (base is not None, base if base is not None else label.name, groupable)


def _sorted_ids(headers: Sequence[ThreadHeader]) -> list[str]:
    """Distinct thread IDs, newest first."""
    newest: dict[str, ThreadHeader] = {}
    for h in headers:
        if h.id not in newest or h.last_date > newest[h.id].last_date:
            newest[h.id] = h
    return [h.id for h in sorted(newest.values(), key=lambda h: (-h.last_date.timestamp(), h.id))]


def build_sections(
    headers: Sequence[ThreadHeader],
    labels: Sequence[GmailLabel],
    settings: GroupingSettings,
    actions: Sequence[ActionDef],
) -> list[Section]:
    """Uncategorized first (always), then each base label's section and its ``?`` section, empty ones hidden.

    An email with the ignored label is in the Ignored section only, which comes last."""
    from app.domain.actions import resolve_actions  # local import: actions needs only the models

    views = {label.id: (label, *to_label_view(label, settings)) for label in labels}
    order = {name.casefold(): i for i, name in reversed(list(enumerate(settings.label_order)))}
    by_thread = _sorted_ids(headers)
    header_by_id = {h.id: h for h in headers}

    members: dict[str, list[str]] = {}  # label id -> thread ids, newest first
    uncategorized: list[str] = []
    ignored_ids = {label.id for label in labels if label.type == "user" and is_ignored(label.name)}
    ignored: list[str] = []
    for thread_id in by_thread:
        if ignored_ids & header_by_id[thread_id].label_ids:
            ignored.append(thread_id)
            continue
        groups = [
            lid
            for lid in sorted(header_by_id[thread_id].label_ids)
            if lid in views and views[lid][3]  # groupable
        ]
        if not groups:
            uncategorized.append(thread_id)
        for lid in groups:
            members.setdefault(lid, []).append(thread_id)

    # One slot per base name (ignoring case): the base label and/or its AI label.
    slots: dict[str, list[GmailLabel]] = {}
    for lid in members:
        label, _, base, _ = views[lid]
        slots.setdefault(base.casefold(), []).append(label)

    def slot_key(folded: str) -> tuple[int, int, str]:
        return (0, order[folded], "") if folded in order else (1, 0, folded)

    sections = [
        Section(
            key=UNCATEGORIZED_KEY,
            kind="uncategorized",
            label_id=None,
            title=UNCATEGORIZED_TITLE,
            thread_ids=tuple(uncategorized),
        )
    ]
    for folded in sorted(slots, key=slot_key):
        # Base section before its AI section.
        for label in sorted(slots[folded], key=lambda lb: (views[lb.id][1], lb.name.casefold())):
            _, is_ai, base, _ = views[label.id]
            sections.append(
                Section(
                    key=label.id,
                    kind="ai" if is_ai else "base",
                    label_id=label.id,
                    title=label.name,
                    thread_ids=tuple(members[label.id]),
                    base_name=base,
                )
            )
    if ignored:
        sections.append(
            Section(
                key=IGNORED_KEY,
                kind="ignored",
                label_id=min(ignored_ids),
                title=IGNORED_TITLE,
                thread_ids=tuple(ignored),
            )
        )
    return [replace(s, action_ids=tuple(a.id for a in resolve_actions(s, actions, settings))) for s in sections]


def chips_for(header: ThreadHeader, labels: Sequence[GmailLabel], settings: GroupingSettings) -> list[str]:
    """Names of the thread's user labels that are not groups (for example ``priority:high``), sorted."""
    names = [
        label.name
        for label in labels
        if label.id in header.label_ids
        and label.type == "user"
        and not is_ignored(label.name)  # the Ignored section already says so
        and not is_groupable(label, settings)
    ]
    return sorted(names, key=lambda n: (n.casefold(), n))


def move_labels(
    header: ThreadHeader,
    target_label_id: str | None,
    labels: Sequence[GmailLabel],
    settings: GroupingSettings,
) -> tuple[list[str], list[str]]:
    """``(add, remove)`` label IDs that move a thread to one group: every other groupable label goes.

    ``None`` moves it to Uncategorized: nothing is added and every groupable label goes. Priority and other
    non-group labels are never touched, except that moving an ignored email stops ignoring it."""
    remove = sorted(
        label.id
        for label in labels
        if label.id in header.label_ids
        and label.id != target_label_id
        and (is_groupable(label, settings) or (label.type == "user" and is_ignored(label.name)))
    )
    return ([] if target_label_id is None else [target_label_id]), remove
