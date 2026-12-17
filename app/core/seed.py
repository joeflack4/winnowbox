"""Seeding that never overwrites or resurrects (guide 7.3 and 10.2).

Every seeded row has a stable key. Inserts use ``ON CONFLICT DO NOTHING`` and nothing here ever
updates a row, so an edit survives a restart. A deleted seeded action keeps its row (``deleted_at``
set), so its key still conflicts and it is not brought back. A new seed added in a later release
gets a new key and goes to the end of the order.

What is locked about a built-in action (its handler, where it shows) is the seeded data below plus
``FORCED_HANDLERS`` in code; ``stores`` never needs to overwrite a row to change behaviour.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from psycopg import AsyncConnection
from psycopg.types.json import Jsonb

from app.domain.models import AI_PREFIX, GroupingSettings

__all__ = ["ACTION_SEEDS", "FORCED_HANDLERS", "PIPELINE_STEP_SEEDS", "SETTING_SEEDS", "ActionSeed", "seed"]

SEED_LOCK_KEY = 7_452_031_120

#: Handlers of the four actions outside the owner's order (guide 10.5), in display order.
FORCED_HANDLERS: tuple[str, ...] = ("confirm_classification", "classify", "apply_to_jobs", "classify_all")

_DEFAULT_SETTINGS = GroupingSettings()
SETTING_SEEDS: dict[str, Any] = {
    "label_order": list(_DEFAULT_SETTINGS.label_order),
    "non_group_prefixes": list(_DEFAULT_SETTINGS.non_group_prefixes),
    "non_group_names": list(_DEFAULT_SETTINGS.non_group_names),
    "ai_prefix": AI_PREFIX,
}


@dataclass(frozen=True)
class ActionSeed:
    """One seeded action. ``position`` is used for forced actions; others are appended in list order."""

    key: str
    label: str
    icon: str
    kind: str
    handler: str | None
    skill: str | None
    input_mode: str
    visibility: dict[str, str]
    locked: bool
    draft: bool
    position: int = 0


_ALL = {"type": "all"}

ACTION_SEEDS: tuple[ActionSeed, ...] = (
    # Forced first (positions 1 to 4 within their own group).
    ActionSeed(
        "confirm-classification",
        "Confirm classification",
        "check-check",
        "builtin",
        "confirm_classification",
        None,
        "ref",
        {"type": "ai"},
        True,
        False,
        1,
    ),
    ActionSeed(
        "classify-emails",
        "Classify",
        "tags",
        "skill",
        "classify",
        "classify-emails",
        "last_message",
        {"type": "uncategorized"},
        True,
        False,
        2,
    ),
    ActionSeed(
        "apply-to-jobs",
        "Apply to jobs",
        "briefcase",
        "skill",
        "apply_to_jobs",
        "apply-to-jobs-in-email",
        "full_thread",
        {"type": "label_prefix", "prefix": "job"},
        True,
        False,
        3,
    ),
    ActionSeed(
        "classify-all",
        "Classify all",
        "sparkles",
        "skill",
        "classify_all",
        "classify-all-emails",
        "last_message",
        {"type": "top_bar"},
        True,
        False,
        4,
    ),
    # The owner's order, 1 to 8.
    ActionSeed("archive", "Archive", "archive", "builtin", "archive", None, "ref", _ALL, True, False),
    ActionSeed("trash", "Delete", "trash-2", "builtin", "trash", None, "ref", _ALL, True, False),
    ActionSeed(
        "list-job-postings",
        "List job postings",
        "list-ordered",
        "skill",
        None,
        "list-job-postings-from-email",
        "full_thread",
        {"type": "label_prefix", "prefix": "job"},
        False,
        False,
    ),
    ActionSeed(
        "organize-hierarchy",
        "Organize hierarchy",
        "list-tree",
        "skill",
        "organize_hierarchy",
        "personal-skills:organize-hierarchy",
        "full_thread",
        _ALL,
        True,
        False,
    ),
    ActionSeed("reply", "Reply", "reply", "builtin", "reply", None, "ref", _ALL, True, False),
    ActionSeed("forward", "Forward", "forward", "builtin", "forward", None, "ref", _ALL, True, False),
    ActionSeed(
        "update-workflowy",
        "Update WorkFlowy",
        "list-checks",
        "skill",
        None,
        "update-workflowy",
        "full_thread",
        _ALL,
        False,
        True,
    ),
    ActionSeed(
        "propose-workflowy-update",
        "Propose WorkFlowy update",
        "lightbulb",
        "skill",
        None,
        None,
        "full_thread",
        _ALL,
        False,
        True,
    ),
)

#: (position, key, label, skill). The first step names several skills; ``skill`` is left empty there.
PIPELINE_STEP_SEEDS: tuple[tuple[int, str, str, str | None], ...] = (
    (1, "resume", "Tailored resume, cover letter and fit analysis", None),
    (2, "demo_plans", "Demo plans", "job-hunt-demo-project-plans"),
    (3, "build_demos", "Build the demos", "implement-job-hunt-demos"),
    (4, "deploy_demos", "Deploy the demos", "deploy-job-hunt-demos"),
    (5, "screenshots", "Screenshots", "create-screenshots-or-mockups"),
    (6, "videos", "Videos", "record-demo-video"),
)


async def seed(conn: AsyncConnection[Any]) -> None:
    """Insert every seed that is missing. Safe to call on every start and from several instances at once."""
    await conn.commit()
    await conn.execute("select pg_advisory_xact_lock(%s)", (SEED_LOCK_KEY,))

    for key, value in SETTING_SEEDS.items():
        await conn.execute(
            "insert into settings (key, value) values (%s, %s) on conflict (key) do nothing", (key, Jsonb(value))
        )

    for s in ACTION_SEEDS:
        forced = s.handler in FORCED_HANDLERS
        await conn.execute(
            "insert into actions (seed_key, label, icon, kind, handler, skill, input_mode, visibility, locked, draft, position) "
            "values (%(key)s, %(label)s, %(icon)s, %(kind)s, %(handler)s, %(skill)s, %(mode)s, %(vis)s, %(locked)s, %(draft)s, "
            "case when %(forced)s then %(position)s else "
            "(select coalesce(max(position), 0) + 1 from actions where coalesce(handler, '') <> all(%(forced_handlers)s)) end) "
            "on conflict (seed_key) do nothing",
            {
                "key": s.key,
                "label": s.label,
                "icon": s.icon,
                "kind": s.kind,
                "handler": s.handler,
                "skill": s.skill,
                "mode": s.input_mode,
                "vis": Jsonb(s.visibility),
                "locked": s.locked,
                "draft": s.draft,
                "forced": forced,
                "position": s.position,
                "forced_handlers": list(FORCED_HANDLERS),
            },
        )

    for position, key, label, skill in PIPELINE_STEP_SEEDS:
        await conn.execute(
            "insert into pipeline_steps (position, key, label, skill) values (%s, %s, %s, %s) on conflict do nothing",
            (position, key, label, skill),
        )

    for name in sorted({s.skill for s in ACTION_SEEDS if s.skill}):
        await conn.execute(
            "insert into skills (name, description, source) values (%s, '', 'seed') on conflict (name) do nothing",
            (name,),
        )

    await conn.execute("insert into classification_rules (id) values (true) on conflict (id) do nothing")
    await conn.commit()
