"""Stores: settings, actions, classification rules, skills and steps."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from uuid import uuid4

import pytest

from app.api.schemas import (
    ActionInput,
    ActionPatch,
    ClassificationInput,
    VisibilityAll,
    VisibilityLabelPrefix,
    VisibilityUncategorized,
)
from app.api.schemas import Category as CategoryIn
from app.core.errors import ApiError
from app.core.stores import (
    create_action,
    delete_action,
    get_action,
    get_classification_rules,
    get_grouping_settings,
    list_actions,
    list_skills,
    mark_classification_synced,
    put_classification_rules,
    reorder_actions,
    update_action,
    update_grouping_settings,
    upsert_skills,
)

from .conftest import Conn

T0 = datetime(2031, 5, 5, 12, 0, tzinfo=UTC)


def new_input(**kw: object) -> ActionInput:
    data: dict[str, object] = {
        "label": "Mine", "icon": "star", "skill": "my-skill", "extra_prompt": "be brief",
        "input_mode": "last_message", "visibility": VisibilityAll(type="all"), "draft": False,
    }  # fmt: skip
    data.update(kw)
    return ActionInput(**data)


# ---------------------------------------------------------------- grouping settings


async def test_settings_partial_update_keeps_the_rest(conn: Conn) -> None:
    before = await get_grouping_settings(conn)
    after = await update_grouping_settings(conn, label_order=["news", "job", "news"])
    assert after.label_order == ("news", "job")  # duplicates dropped, order kept
    assert after.non_group_names == before.non_group_names and after.ai_prefix == "?"
    after = await update_grouping_settings(conn, non_group_prefixes=["priority:", "zz:"], non_group_names=[])
    assert (
        after.non_group_prefixes == ("priority:", "zz:")
        and after.non_group_names == ()
        and after.label_order == ("news", "job")
    )
    assert await update_grouping_settings(conn) == after


async def test_settings_fall_back_to_defaults_when_rows_are_missing(conn: Conn) -> None:
    await conn.execute("delete from settings")
    s = await get_grouping_settings(conn)
    assert s.non_group_prefixes == ("priority:",) and s.ai_prefix == "?"


# ---------------------------------------------------------------- actions


async def test_list_is_forced_first_then_position(conn: Conn) -> None:
    actions = await list_actions(conn)
    assert [a.forced for a in actions] == [True] * 4 + [False] * 8
    assert [a.position for a in actions[4:]] == sorted(a.position for a in actions[4:])


async def test_create_appends_an_owner_action(conn: Conn) -> None:
    a = await create_action(conn, new_input(visibility=VisibilityLabelPrefix(type="label_prefix", prefix="job")))
    assert (a.key, a.kind, a.handler, a.locked, a.forced, a.deleted) == (None, "skill", None, False, False, False)
    assert (a.visibility.type, a.visibility.prefix) == ("label_prefix", "job")
    assert a.position == 9 and a.skill == "my-skill" and a.extra_prompt == "be brief" and a.input_mode == "last_message"
    assert (await list_actions(conn))[-1].id == a.id
    assert (await get_action(conn, a.id)) == a


async def test_create_draft_without_skill(conn: Conn) -> None:
    a = await create_action(
        conn, new_input(skill=None, draft=True, visibility=VisibilityUncategorized(type="uncategorized"))
    )
    assert a.draft and a.skill is None and a.visibility.type == "uncategorized"


async def test_get_unknown_action_is_none(conn: Conn) -> None:
    assert await get_action(conn, uuid4()) is None


async def test_update_only_the_given_fields(conn: Conn) -> None:
    a = await create_action(conn, new_input())
    b = await update_action(conn, a.id, ActionPatch(label="Renamed", draft=True))
    assert (b.label, b.draft, b.icon, b.skill, b.extra_prompt) == ("Renamed", True, "star", "my-skill", "be brief")
    c = await update_action(
        conn, a.id, ActionPatch(visibility=VisibilityUncategorized(type="uncategorized"), input_mode="full_thread")
    )
    assert (c.visibility.type, c.input_mode, c.label) == ("uncategorized", "full_thread", "Renamed")
    assert await update_action(conn, a.id, ActionPatch()) == c


async def test_update_can_clear_the_skill_with_an_explicit_null(conn: Conn) -> None:
    a = await create_action(conn, new_input())
    assert (await update_action(conn, a.id, ActionPatch(skill=None))).skill is None
    again = await create_action(conn, new_input())
    assert (await update_action(conn, again.id, ActionPatch(label="x"))).skill == "my-skill"  # omitted is not null


async def test_seeded_unlocked_action_can_be_edited_and_drafts_published(conn: Conn) -> None:
    by = {a.key: a for a in await list_actions(conn)}
    edited = await update_action(conn, by["update-workflowy"].id, ActionPatch(draft=False, extra_prompt="p"))
    assert not edited.draft and edited.extra_prompt == "p" and edited.key == "update-workflowy"


async def test_locked_actions_cannot_be_edited_or_deleted(conn: Conn) -> None:
    for a in [a for a in await list_actions(conn) if a.locked]:
        for call in (update_action(conn, a.id, ActionPatch(label="x")), delete_action(conn, a.id)):
            with pytest.raises(ApiError) as e:
                await call
            assert (e.value.status_code, e.value.code) == (403, "action_locked")
    assert all(not a.deleted for a in await list_actions(conn, include_deleted=True))


async def test_missing_or_deleted_actions_are_404(conn: Conn) -> None:
    for call in (update_action(conn, uuid4(), ActionPatch(label="x")), delete_action(conn, uuid4())):
        with pytest.raises(ApiError) as e:
            await call
        assert (e.value.status_code, e.value.code) == (404, "not_found")
    a = await create_action(conn, new_input())
    await delete_action(conn, a.id)
    for call in (update_action(conn, a.id, ActionPatch(label="x")), delete_action(conn, a.id)):
        with pytest.raises(ApiError) as e:
            await call
        assert e.value.code == "not_found"


async def test_delete_is_soft(conn: Conn) -> None:
    a = await create_action(conn, new_input())
    await delete_action(conn, a.id)
    assert a.id not in [x.id for x in await list_actions(conn)]
    gone = next(x for x in await list_actions(conn, include_deleted=True) if x.id == a.id)
    assert gone.deleted
    got = await get_action(conn, a.id)
    assert got is not None and got.deleted


async def test_reorder(conn: Conn) -> None:
    owners = [a for a in await list_actions(conn) if not a.forced]
    new_order = [a.id for a in reversed(owners)]
    result = await reorder_actions(conn, new_order)
    assert [a.id for a in result if not a.forced] == new_order
    assert [a.position for a in result if not a.forced] == list(range(1, 9))
    assert [a.forced for a in result] == [True] * 4 + [False] * 8


async def test_reorder_rejects_anything_but_the_exact_set(conn: Conn) -> None:
    actions = await list_actions(conn)
    owners = [a.id for a in actions if not a.forced]
    forced = [a.id for a in actions if a.forced]
    bad_lists = [
        owners[:-1],
        [*owners, owners[0]],
        [*owners[:-1], uuid4()],
        [*owners, forced[0]],
        [],
        owners[:-1] + owners[:1],
    ]
    for ids in bad_lists:
        with pytest.raises(ApiError) as e:
            await reorder_actions(conn, ids)
        assert (e.value.status_code, e.value.code) == (422, "validation_error")
    after = [a.id for a in await list_actions(conn) if not a.forced]
    assert after == owners  # nothing moved


async def test_reorder_ignores_deleted_actions(conn: Conn) -> None:
    a = await create_action(conn, new_input())
    await delete_action(conn, a.id)
    owners = [x.id for x in await list_actions(conn) if not x.forced]
    assert len(await reorder_actions(conn, owners)) == 12


# ---------------------------------------------------------------- classification rules


def rules_input(**kw: object) -> ClassificationInput:
    data: dict[str, object] = {
        "general": "be careful",
        "categories": [CategoryIn(label="news", description="d", keywords=["a", "b"], examples=["e"])],
        "archive_done": True,
        "allow_new_labels": False,
    }
    data.update(kw)
    return ClassificationInput(**data)


async def test_rules_default_row(conn: Conn) -> None:
    r = await get_classification_rules(conn)
    assert (r.version, r.skill_synced_version, r.general, r.categories, r.archive_done, r.allow_new_labels) == (
        1,
        0,
        "",
        (),
        True,
        False,
    )


async def test_version_rises_only_when_something_changed(conn: Conn) -> None:
    r = await put_classification_rules(conn, rules_input())
    assert r.version == 2 and r.general == "be careful"
    assert (r.categories[0].label, r.categories[0].keywords, r.categories[0].examples) == ("news", ("a", "b"), ("e",))
    assert (await put_classification_rules(conn, rules_input())).version == 2  # unchanged
    assert (await put_classification_rules(conn, rules_input(general="other"))).version == 3
    assert (await put_classification_rules(conn, rules_input(general="other", archive_done=False))).version == 4
    assert (
        await put_classification_rules(conn, rules_input(general="other", archive_done=False, allow_new_labels=True))
    ).version == 5
    changed = rules_input(
        general="other",
        archive_done=False,
        allow_new_labels=True,
        categories=[CategoryIn(label="job", description="", keywords=[], examples=[])],
    )
    assert (await put_classification_rules(conn, changed)).version == 6
    assert (await get_classification_rules(conn)).version == 6


async def test_mark_synced_follows_the_version(conn: Conn) -> None:
    await put_classification_rules(conn, rules_input())
    r = await mark_classification_synced(conn)
    assert (r.version, r.skill_synced_version) == (2, 2)
    r = await put_classification_rules(conn, rules_input(general="newer"))
    assert (r.version, r.skill_synced_version) == (3, 2)  # out of date again


async def test_rules_edit_with_no_row_creates_it_first(conn: Conn) -> None:
    await conn.execute("delete from classification_rules")
    assert (await put_classification_rules(conn, rules_input())).version == 2  # created at 1, then changed


# ---------------------------------------------------------------- skills and steps


async def test_skills_sources_and_refresh_time(conn: Conn) -> None:
    await upsert_skills(conn, [("beta", "b"), ("Alpha", "a")], source="runner", now=T0)
    skills, refreshed = await list_skills(conn)
    names = [s.name for s in skills]
    assert names == sorted(names, key=str.lower)
    by = {s.name: s for s in skills}
    assert (by["Alpha"].source, by["Alpha"].description) == ("runner", "a")
    assert refreshed == T0


async def test_runner_wins_but_seed_and_typed_never_overwrite(conn: Conn) -> None:
    await upsert_skills(conn, [("classify-emails", "from the account")], source="runner", now=T0)
    await upsert_skills(conn, [("classify-emails", "typed over it")], source="typed", now=T0 + timedelta(hours=1))
    await upsert_skills(conn, [("classify-emails", "seed over it")], source="seed", now=T0 + timedelta(hours=1))
    skills, refreshed = await list_skills(conn)
    row = next(s for s in skills if s.name == "classify-emails")
    assert (row.source, row.description) == ("runner", "from the account") and refreshed == T0
    await upsert_skills(conn, [("new-typed", "")], source="typed", now=T0)
    await upsert_skills(conn, [("new-typed", "x")], source="typed", now=T0)
    skills, _ = await list_skills(conn)
    assert next(s for s in skills if s.name == "new-typed").description == ""
    await upsert_skills(conn, [("classify-emails", "refreshed")], source="runner", now=T0 + timedelta(hours=2))
    skills, refreshed = await list_skills(conn)
    assert next(
        s for s in skills if s.name == "classify-emails"
    ).description == "refreshed" and refreshed == T0 + timedelta(hours=2)
