# ruff: noqa: S608
# (SQL text is built only from constant column lists and fixed field names; values are always bound parameters.)
"""Reads and writes of settings, actions, classification rules, skills and pipeline steps.

Each function takes the request's connection and never commits (the one-commit-per-request
rule). Concurrent edits are serialised with row locks or single statements, so two requests
cannot lose each other's update.
"""

from __future__ import annotations

from collections.abc import Sequence
from datetime import datetime
from typing import Any
from uuid import UUID

from psycopg import AsyncConnection
from psycopg.types.json import Jsonb

from app.api.schemas import ActionInput, ActionPatch, ClassificationInput, PipelineStep, SkillInfo
from app.core.config import Config
from app.core.db import OWNER_ID
from app.core.errors import ApiError
from app.core.seed import FORCED_HANDLERS
from app.domain.models import (
    MAX_CONCURRENT_RUNS,
    MAX_FIRES_PER_HOUR,
    MAX_ROW_BUTTONS,
    MIN_CONCURRENT_RUNS,
    MIN_FIRES_PER_HOUR,
    MIN_ROW_BUTTONS,
    ActionDef,
    Category,
    ClassificationRules,
    GroupingSettings,
    Visibility,
)
from app.gmail.base import GmailClient

__all__ = [
    "create_action",
    "delete_action",
    "get_action",
    "get_classification_rules",
    "get_fire_cap",
    "get_grouping_settings",
    "get_help_assistant",
    "list_actions",
    "list_pipeline_steps",
    "list_skills",
    "mark_classification_synced",
    "put_classification_rules",
    "reorder_actions",
    "set_help_assistant",
    "update_action",
    "upsert_skills",
]

_FORCED = list(FORCED_HANDLERS)
MAX_ACTIONS = 500
SAMPLE_FIRES_PER_HOUR = 60
#: Runs a sample account may have in flight at once.
SAMPLE_CONCURRENT_RUNS = 5

# ---------------------------------------------------------------- grouping settings

_SETTING_KEYS = ("label_order", "non_group_prefixes", "non_group_names", "ai_prefix", "row_buttons")


def _unique(values: Sequence[str]) -> list[str]:
    return list(dict.fromkeys(values))


def _row_buttons(value: Any, default: int) -> int:
    """The stored button count, or the default when it is missing or not a whole number from 1 to 10."""
    if isinstance(value, int) and not isinstance(value, bool) and MIN_ROW_BUTTONS <= value <= MAX_ROW_BUTTONS:
        return value
    return default


async def get_fire_cap(conn: AsyncConnection[Any], config: Config) -> int:
    """Claude runs allowed per hour: the owner's saved setting, else ``RUNNER_MAX_FIRES_PER_HOUR`` (default 600)."""
    if getattr(conn, "user_id", OWNER_ID) != OWNER_ID:
        return SAMPLE_FIRES_PER_HOUR  # sample runs are kept in the database everyone shares
    cur = await conn.execute("select value from settings where key = 'runner_max_fires_per_hour'")
    row = await cur.fetchone()
    value = row["value"] if row else None
    if isinstance(value, int) and not isinstance(value, bool) and MIN_FIRES_PER_HOUR <= value <= MAX_FIRES_PER_HOUR:
        return value
    return config.runner_max_fires_per_hour


async def get_concurrency_cap(conn: AsyncConnection[Any], config: Config) -> int:
    """Claude runs in flight at once: the owner's saved setting, else ``RUNNER_MAX_CONCURRENT_RUNS`` (default 5)."""
    if getattr(conn, "user_id", OWNER_ID) != OWNER_ID:
        return SAMPLE_CONCURRENT_RUNS  # like the hourly cap: fixed for sample accounts
    cur = await conn.execute("select value from settings where key = 'runner_max_concurrent_runs'")
    row = await cur.fetchone()
    value = row["value"] if row else None
    if isinstance(value, int) and not isinstance(value, bool) and MIN_CONCURRENT_RUNS <= value <= MAX_CONCURRENT_RUNS:
        return value
    return config.runner_max_concurrent_runs


async def get_grouping_settings(conn: AsyncConnection[Any]) -> GroupingSettings:
    """The grouping settings; a missing key falls back to the seeded default."""
    cur = await conn.execute("select key, value from settings where key = any(%s)", (list(_SETTING_KEYS),))
    values = {row["key"]: row["value"] for row in await cur.fetchall()}
    default = GroupingSettings()
    return GroupingSettings(
        label_order=tuple(values.get("label_order", default.label_order)),
        non_group_prefixes=tuple(values.get("non_group_prefixes", default.non_group_prefixes)),
        non_group_names=tuple(values.get("non_group_names", default.non_group_names)),
        ai_prefix=str(values.get("ai_prefix", default.ai_prefix)),
        row_buttons=_row_buttons(values.get("row_buttons"), default.row_buttons),
    )


async def update_grouping_settings(
    conn: AsyncConnection[Any],
    *,
    label_order: Sequence[str] | None = None,
    non_group_prefixes: Sequence[str] | None = None,
    non_group_names: Sequence[str] | None = None,
    row_buttons: int | None = None,
    runner_max_fires_per_hour: int | None = None,
    runner_max_concurrent_runs: int | None = None,
) -> GroupingSettings:
    """Replace whichever lists are given (duplicates dropped, order kept); ``ai_prefix`` is not editable.

    ``row_buttons`` must be a whole number from 1 to 10 (``ApiError`` 422 otherwise)."""
    if row_buttons is not None:
        if isinstance(row_buttons, bool) or not MIN_ROW_BUTTONS <= row_buttons <= MAX_ROW_BUTTONS:
            raise ApiError(
                422,
                "validation_error",
                f"Buttons on each row: a whole number from {MIN_ROW_BUTTONS} to {MAX_ROW_BUTTONS}",
            )
        await conn.execute(
            "insert into settings (key, value) values ('row_buttons', %s) "
            "on conflict (user_id, key) do update set value = excluded.value, updated_at = now()",
            (Jsonb(row_buttons),),
        )
    if runner_max_fires_per_hour is not None:
        if (
            isinstance(runner_max_fires_per_hour, bool)
            or not MIN_FIRES_PER_HOUR <= runner_max_fires_per_hour <= MAX_FIRES_PER_HOUR
        ):
            raise ApiError(
                422,
                "validation_error",
                f"Claude runs per hour: a whole number from {MIN_FIRES_PER_HOUR} to {MAX_FIRES_PER_HOUR}",
            )
        await conn.execute(
            "insert into settings (key, value) values ('runner_max_fires_per_hour', %s) "
            "on conflict (user_id, key) do update set value = excluded.value, updated_at = now()",
            (Jsonb(runner_max_fires_per_hour),),
        )
    if runner_max_concurrent_runs is not None:
        if (
            isinstance(runner_max_concurrent_runs, bool)
            or not MIN_CONCURRENT_RUNS <= runner_max_concurrent_runs <= MAX_CONCURRENT_RUNS
        ):
            raise ApiError(
                422,
                "validation_error",
                f"Claude runs at once: a whole number from {MIN_CONCURRENT_RUNS} to {MAX_CONCURRENT_RUNS}",
            )
        await conn.execute(
            "insert into settings (key, value) values ('runner_max_concurrent_runs', %s) "
            "on conflict (user_id, key) do update set value = excluded.value, updated_at = now()",
            (Jsonb(runner_max_concurrent_runs),),
        )
    for key, value in (
        ("label_order", label_order),
        ("non_group_prefixes", non_group_prefixes),
        ("non_group_names", non_group_names),
    ):
        if value is not None:
            await conn.execute(
                "insert into settings (key, value) values (%s, %s) "
                "on conflict (user_id, key) do update set value = excluded.value, updated_at = now()",
                (key, Jsonb(_unique(value))),
            )
    return await get_grouping_settings(conn)


async def get_help_assistant(conn: AsyncConnection[Any]) -> bool:
    """Whether this person sees the help assistant's robot: yes, until they switch it off."""
    cur = await conn.execute("select value from settings where key = 'help_assistant'")
    row = await cur.fetchone()
    return row is None or row["value"] is not False


async def set_help_assistant(conn: AsyncConnection[Any], on: bool) -> None:
    await conn.execute(
        "insert into settings (key, value) values ('help_assistant', %s) "
        "on conflict (user_id, key) do update set value = excluded.value, updated_at = now()",
        (Jsonb(on),),
    )


# ---------------------------------------------------------------- actions

_ACTION_COLUMNS = (
    "id, seed_key, label, icon, kind, handler, skill, extra_prompt, input_mode, visibility, runner, "
    "locked, draft, position, deleted_at, together"
)


def _action_from_row(row: dict[str, Any]) -> ActionDef:
    handler = row["handler"]
    return ActionDef(
        id=row["id"],
        key=row["seed_key"],
        label=row["label"],
        icon=row["icon"],
        kind=row["kind"],
        handler=handler,
        skill=row["skill"],
        extra_prompt=row["extra_prompt"],
        input_mode=row["input_mode"],
        visibility=Visibility.from_json(row["visibility"]),
        locked=row["locked"],
        draft=row["draft"],
        forced=handler in FORCED_HANDLERS,
        position=row["position"],
        deleted=row["deleted_at"] is not None,
        runner=row["runner"],
        together=row["together"],
    )


def _not_found() -> ApiError:
    return ApiError(404, "not_found", "No such action")


async def list_actions(conn: AsyncConnection[Any], *, include_deleted: bool = False) -> list[ActionDef]:
    """Forced actions first, then the owner's order."""
    cur = await conn.execute(
        f"select {_ACTION_COLUMNS} from actions "
        f"{'' if include_deleted else 'where deleted_at is null'} "
        "order by (coalesce(handler, '') = any(%s)) desc, position, created_at, id",
        (_FORCED,),
    )
    return [_action_from_row(r) for r in await cur.fetchall()]


async def get_action(conn: AsyncConnection[Any], action_id: UUID) -> ActionDef | None:
    """One action, deleted ones included (check ``deleted``); ``None`` when the ID is unknown."""
    cur = await conn.execute(f"select {_ACTION_COLUMNS} from actions where id = %s", (action_id,))
    row = await cur.fetchone()
    return None if row is None else _action_from_row(row)


async def create_action(conn: AsyncConnection[Any], data: ActionInput) -> ActionDef:
    """Add an owner-made skill action at the end of the owner's order. Never locked, never forced."""
    cur = await conn.execute("select count(*) as n from actions")
    row = await cur.fetchone()
    if row and row["n"] >= MAX_ACTIONS:
        raise ApiError(422, "validation_error", f"There can be at most {MAX_ACTIONS} actions, deleted ones included")
    cur = await conn.execute(
        "insert into actions (label, icon, kind, skill, extra_prompt, input_mode, visibility, draft, together, position) "
        "values (%s, %s, 'skill', %s, %s, %s, %s, %s, %s, "
        "(select coalesce(max(position), 0) + 1 from actions where coalesce(handler, '') <> all(%s))) "
        f"returning {_ACTION_COLUMNS}",
        (
            data.label,
            data.icon,
            data.skill,
            data.extra_prompt,
            data.input_mode,
            Jsonb(data.visibility.model_dump(exclude_none=True)),
            data.draft,
            data.together,
            _FORCED,
        ),
    )
    row = await cur.fetchone()
    assert row is not None
    return _action_from_row(row)


async def _lock_action(conn: AsyncConnection[Any], action_id: UUID) -> ActionDef:
    cur = await conn.execute(f"select {_ACTION_COLUMNS} from actions where id = %s for update", (action_id,))
    row = await cur.fetchone()
    if row is None or row["deleted_at"] is not None:
        raise _not_found()
    return _action_from_row(row)


async def update_action(conn: AsyncConnection[Any], action_id: UUID, patch: ActionPatch) -> ActionDef:
    """Change the fields in ``patch.model_fields_set``. Locked actions: 403 ``action_locked``."""
    current = await _lock_action(conn, action_id)
    if current.locked:
        raise ApiError(403, "action_locked", "This action is built in and cannot be edited")
    sets: list[str] = []
    params: list[Any] = []
    for name in ("label", "icon", "extra_prompt", "input_mode", "draft", "together"):
        value = getattr(patch, name)
        if name in patch.model_fields_set and value is not None:
            sets.append(f"{name} = %s")
            params.append(value)
    if "skill" in patch.model_fields_set:  # may be cleared with an explicit null
        sets.append("skill = %s")
        params.append(patch.skill)
    if "visibility" in patch.model_fields_set and patch.visibility is not None:
        sets.append("visibility = %s")
        params.append(Jsonb(patch.visibility.model_dump(exclude_none=True)))
    if not sets:
        return current
    cur = await conn.execute(
        f"update actions set {', '.join(sets)}, updated_at = now() where id = %s returning {_ACTION_COLUMNS}",
        (*params, action_id),
    )
    row = await cur.fetchone()
    assert row is not None
    return _action_from_row(row)


async def delete_action(conn: AsyncConnection[Any], action_id: UUID) -> None:
    """Soft delete (``deleted_at``), so a seeded action is not brought back. Locked: 403 ``action_locked``."""
    current = await _lock_action(conn, action_id)
    if current.locked:
        raise ApiError(403, "action_locked", "This action is built in and cannot be deleted")
    await conn.execute("update actions set deleted_at = now(), updated_at = now() where id = %s", (action_id,))


async def reorder_actions(conn: AsyncConnection[Any], ids: Sequence[UUID]) -> list[ActionDef]:
    """Set the owner's order. ``ids`` must be exactly the non-forced, non-deleted actions, each once."""
    cur = await conn.execute(
        "select id from actions where deleted_at is null and coalesce(handler, '') <> all(%s) for update", (_FORCED,)
    )
    expected = {row["id"] for row in await cur.fetchall()}
    if len(set(ids)) != len(ids) or set(ids) != expected:
        raise ApiError(422, "validation_error", "The order must list every action that is not always-first, once each")
    for position, action_id in enumerate(ids, start=1):
        await conn.execute("update actions set position = %s, updated_at = now() where id = %s", (position, action_id))
    return await list_actions(conn)


# ---------------------------------------------------------------- classification rules


def _rules_from_row(row: dict[str, Any]) -> ClassificationRules:
    return ClassificationRules(
        version=row["version"],
        skill_synced_version=row["skill_synced_version"],
        general=row["general"],
        categories=tuple(
            Category(
                label=c["label"],
                description=c.get("description", ""),
                keywords=tuple(c.get("keywords", ())),
                examples=tuple(c.get("examples", ())),
            )
            for c in row["categories"]
        ),
        archive_done=row["archive_done"],
        allow_new_labels=row["allow_new_labels"],
    )


_RULES_COLUMNS = "version, skill_synced_version, general, categories, archive_done, allow_new_labels"


async def get_classification_rules(conn: AsyncConnection[Any]) -> ClassificationRules:
    """The single rules row, created with defaults if the seed has not run."""
    await conn.execute("insert into classification_rules (id) values (true) on conflict (user_id) do nothing")
    cur = await conn.execute(f"select {_RULES_COLUMNS} from classification_rules where id")
    row = await cur.fetchone()
    assert row is not None
    return _rules_from_row(row)


async def put_classification_rules(conn: AsyncConnection[Any], data: ClassificationInput) -> ClassificationRules:
    """Save the rules. ``version`` goes up by one only when something changed (one atomic statement)."""
    await conn.execute("insert into classification_rules (id) values (true) on conflict (user_id) do nothing")
    categories = [c.model_dump() for c in data.categories]
    cur = await conn.execute(
        "update classification_rules set "
        "version = version + case when (general, categories, archive_done, allow_new_labels) "
        "  is distinct from (%(general)s, %(categories)s::jsonb, %(archive)s, %(allow)s) then 1 else 0 end, "
        "updated_at = case when (general, categories, archive_done, allow_new_labels) "
        "  is distinct from (%(general)s, %(categories)s::jsonb, %(archive)s, %(allow)s) then now() else updated_at end, "
        "general = %(general)s, categories = %(categories)s::jsonb, archive_done = %(archive)s, allow_new_labels = %(allow)s "
        f"where id returning {_RULES_COLUMNS}",
        {
            "general": data.general,
            "categories": Jsonb(categories),
            "archive": data.archive_done,
            "allow": data.allow_new_labels,
        },
    )
    row = await cur.fetchone()
    assert row is not None
    return _rules_from_row(row)


async def mark_classification_synced(conn: AsyncConnection[Any]) -> ClassificationRules:
    """Record that the account skill now matches the saved rules (``skill_synced_version = version``)."""
    await conn.execute("insert into classification_rules (id) values (true) on conflict (user_id) do nothing")
    cur = await conn.execute(
        f"update classification_rules set skill_synced_version = version where id returning {_RULES_COLUMNS}"
    )
    row = await cur.fetchone()
    assert row is not None
    return _rules_from_row(row)


# ---------------------------------------------------------------- skills and pipeline steps


async def list_skills(conn: AsyncConnection[Any]) -> tuple[list[SkillInfo], datetime | None]:
    """Known skills by name, and when the runner last reported its list (``None`` if it never did)."""
    cur = await conn.execute("select name, description, source from skills order by lower(name), name")
    skills = [SkillInfo(name=r["name"], description=r["description"], source=r["source"]) for r in await cur.fetchall()]
    cur = await conn.execute("select max(seen_at) as refreshed from skills where source = 'runner'")
    row = await cur.fetchone()
    assert row is not None
    return skills, row["refreshed"]


async def upsert_skills(
    conn: AsyncConnection[Any], skills: Sequence[tuple[str, str]], *, source: str, now: datetime
) -> None:
    """Add or refresh ``(name, description)`` pairs.

    ``runner`` always wins (it is the account's real list). ``seed`` and ``typed`` never change a
    row that exists.
    """
    for name, description in skills:
        if source == "runner":
            await conn.execute(
                "insert into skills (name, description, source, seen_at) values (%s, %s, 'runner', %s) "
                "on conflict (user_id, name) do update set description = excluded.description, source = 'runner', seen_at = excluded.seen_at",
                (name, description, now),
            )
        else:
            await conn.execute(
                "insert into skills (name, description, source, seen_at) values (%s, %s, %s, %s) on conflict (user_id, name) do nothing",
                (name, description, source, now),
            )


async def list_pipeline_steps(conn: AsyncConnection[Any]) -> list[PipelineStep]:
    """The job pipeline's steps in order."""
    cur = await conn.execute("select position, key, label, skill from pipeline_steps order by position")
    return [PipelineStep(**row) for row in await cur.fetchall()]


async def cached_classify_labels(conn: AsyncConnection[Any], gmail: GmailClient | None = None) -> list[str]:
    """The labels Claude may choose, as last synced (real mode). With nothing synced in this process yet, Gmail is
    asked, when ``gmail`` is given. Does not commit."""
    from app.domain.classify import classify_label_names
    from app.gmail.headerstore import store_for

    settings = await get_grouping_settings(conn)
    labels = await (await store_for(conn)).labels()
    if not labels and gmail is not None:
        labels = await gmail.list_labels()
    return classify_label_names(labels, settings)
