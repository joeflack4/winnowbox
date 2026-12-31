"""Migrations apply once; seeding never overwrites or resurrects."""

from __future__ import annotations

import asyncio
import shutil
from pathlib import Path
from typing import Any

import pytest

from app.core import seed as seed_module
from app.core.migrate import MIGRATIONS_DIR, migrate
from app.core.seed import ACTION_SEEDS, FORCED_HANDLERS, ActionSeed, seed
from app.core.stores import get_grouping_settings, list_actions, list_pipeline_steps, list_skills
from tests.pgfixtures import system_connect

from .conftest import Conn, connect

TABLES = ("settings", "actions", "skills", "pipeline_steps", "classification_rules")


async def snapshot(conn: Conn) -> dict[str, list[dict[str, Any]]]:
    out: dict[str, list[dict[str, Any]]] = {}
    for t in TABLES:
        cur = await conn.execute(f"select * from {t} order by 1")
        out[t] = await cur.fetchall()
    return out


# ---------------------------------------------------------------- migrate


async def test_migrations_apply_once(fresh_db: str) -> None:
    c = await system_connect(fresh_db)
    try:
        assert await migrate(c) == [
            "0001_init.sql",
            "0002_thread_counterpart.sql",
            "0003_fixed_row_buttons.sql",
            "0004_run_thread_subjects.sql",
            "0005_exclude_hierarchified_to_archive.sql",
            "0006_accounts.sql",
            "0007_fresh_start.sql",
            "0008_billing.sql",
            "0009_google.sql",
            "0010_owner_and_signups.sql",
            "0011_keep_switch_records.sql",
            "0014_fresh_start_suspicious.sql",
            "0015_fresh_start_more_ways.sql",
            "0016_run_queue.sql",
            "0017_no_mail_on_server.sql",
            "0018_help_daily.sql",
            "0019_gmail_connections.sql",
            "0020_skill_daily.sql",
            "0021_action_together.sql",
            "0022_ai_accounts.sql",
            "0023_hosted_ai.sql",
            "0024_local_ai_jobs.sql",
            "0025_classify_ai.sql",
            "0026_runs_kept_30_days.sql",
        ]
        assert await migrate(c) == []
        cur = await c.execute("select name from schema_migrations")
        assert [r["name"] for r in await cur.fetchall()] == [
            "0001_init.sql",
            "0002_thread_counterpart.sql",
            "0003_fixed_row_buttons.sql",
            "0004_run_thread_subjects.sql",
            "0005_exclude_hierarchified_to_archive.sql",
            "0006_accounts.sql",
            "0007_fresh_start.sql",
            "0008_billing.sql",
            "0009_google.sql",
            "0010_owner_and_signups.sql",
            "0011_keep_switch_records.sql",
            "0014_fresh_start_suspicious.sql",
            "0015_fresh_start_more_ways.sql",
            "0016_run_queue.sql",
            "0017_no_mail_on_server.sql",
            "0018_help_daily.sql",
            "0019_gmail_connections.sql",
            "0020_skill_daily.sql",
            "0021_action_together.sql",
            "0022_ai_accounts.sql",
            "0023_hosted_ai.sql",
            "0024_local_ai_jobs.sql",
            "0025_classify_ai.sql",
            "0026_runs_kept_30_days.sql",
        ]
    finally:
        await c.close()


async def test_a_later_file_is_applied_alone(fresh_db: str, tmp_path: Path) -> None:
    (tmp_path / "0001_a.sql").write_text("create table a (id int);")
    c = await system_connect(fresh_db)
    try:
        assert await migrate(c, directory=tmp_path) == ["0001_a.sql"]
        (tmp_path / "0002_b.sql").write_text("create table b (id int); insert into b values (1);")
        assert await migrate(c, directory=tmp_path) == ["0002_b.sql"]
    finally:
        await c.close()


async def test_a_failing_file_rolls_back_and_is_not_recorded(fresh_db: str, tmp_path: Path) -> None:
    (tmp_path / "0001_a.sql").write_text("create table a (id int);")
    (tmp_path / "0002_bad.sql").write_text("create table b (id int); select 1/0;")
    c = await system_connect(fresh_db)
    try:
        with pytest.raises(Exception, match="zero"):
            await migrate(c, directory=tmp_path)
        cur = await c.execute("select name from schema_migrations order by name")
        assert [r["name"] for r in await cur.fetchall()] == ["0001_a.sql"]
        cur = await c.execute("select to_regclass('b') as b")
        assert (await cur.fetchone()) == {"b": None}
        # The lock was released: another connection can migrate.
        c2 = await system_connect(fresh_db)
        try:
            (tmp_path / "0002_bad.sql").write_text("create table b (id int);")
            assert await migrate(c2, directory=tmp_path) == ["0002_bad.sql"]
        finally:
            await c2.close()
    finally:
        await c.close()


async def test_two_instances_migrating_at_once_apply_each_file_once(fresh_db: str) -> None:
    conns = [await system_connect(fresh_db) for _ in range(4)]
    try:
        results = await asyncio.gather(*(migrate(c) for c in conns))
        assert sorted(name for r in results for name in r) == [
            "0001_init.sql",
            "0002_thread_counterpart.sql",
            "0003_fixed_row_buttons.sql",
            "0004_run_thread_subjects.sql",
            "0005_exclude_hierarchified_to_archive.sql",
            "0006_accounts.sql",
            "0007_fresh_start.sql",
            "0008_billing.sql",
            "0009_google.sql",
            "0010_owner_and_signups.sql",
            "0011_keep_switch_records.sql",
            "0014_fresh_start_suspicious.sql",
            "0015_fresh_start_more_ways.sql",
            "0016_run_queue.sql",
            "0017_no_mail_on_server.sql",
            "0018_help_daily.sql",
            "0019_gmail_connections.sql",
            "0020_skill_daily.sql",
            "0021_action_together.sql",
            "0022_ai_accounts.sql",
            "0023_hosted_ai.sql",
            "0024_local_ai_jobs.sql",
            "0025_classify_ai.sql",
            "0026_runs_kept_30_days.sql",
        ]
        cur = await conns[0].execute("select count(*) as n from schema_migrations")
        assert await cur.fetchone() == {"n": 24}
    finally:
        for c in conns:
            await c.close()


# ---------------------------------------------------------------- seed contents


async def test_seeded_actions_match_the_guide(conn: Conn) -> None:
    actions = await list_actions(conn)
    keys = [a.key for a in actions]
    assert keys == [
        "confirm-classification",
        "classify-emails",
        "apply-to-jobs",
        "classify-all",
        "list-job-postings",
        "organize-hierarchy",
        "reply",
        "forward",
        "update-workflowy",
        "propose-workflowy-update",
    ]  # fmt: skip  (Archive and Delete are fixed row buttons, not seeded actions)
    by = {a.key: a for a in actions}
    assert [a.key for a in actions if a.forced] == keys[:4]
    assert [by[k].position for k in keys[4:]] == list(range(1, 7))
    assert {k for k, a in by.items() if a.locked} == {
        "confirm-classification", "classify-emails", "apply-to-jobs", "classify-all",
        "organize-hierarchy", "reply", "forward",
    }  # fmt: skip
    assert not by["list-job-postings"].locked
    assert {k for k, a in by.items() if a.draft} == {"update-workflowy", "propose-workflowy-update"}


async def test_both_workflowy_actions_are_drafts_and_unlocked(conn: Conn) -> None:
    by = {a.key: a for a in await list_actions(conn)}
    for key in ("update-workflowy", "propose-workflowy-update"):
        assert by[key].draft and not by[key].locked and not by[key].forced
    assert by["update-workflowy"].skill == "update-workflowy"
    assert by["propose-workflowy-update"].skill is None


async def test_forced_actions_visibility_skills_and_handlers(conn: Conn) -> None:
    by = {a.key: a for a in await list_actions(conn)}
    assert by["confirm-classification"].kind == "builtin" and by["confirm-classification"].skill is None
    assert by["confirm-classification"].visibility.type == "ai"
    assert by["classify-emails"].skill == "classify-emails" and by["classify-emails"].visibility.type == "uncategorized"
    assert by["apply-to-jobs"].skill == "apply-to-jobs-in-email"
    assert (by["apply-to-jobs"].visibility.type, by["apply-to-jobs"].visibility.prefix) == ("label_prefix", "job")
    assert by["classify-all"].skill == "classify-all-emails" and by["classify-all"].visibility.type == "top_bar"
    assert by["organize-hierarchy"].skill == "personal-skills:organize-hierarchy"
    assert by["list-job-postings"].skill == "list-job-postings-from-email"
    assert tuple(a.handler for a in list(by.values())[:4]) == FORCED_HANDLERS


async def test_seeded_settings_skills_steps_and_rules(conn: Conn) -> None:
    s = await get_grouping_settings(conn)
    assert s.non_group_prefixes == ("priority:",) and s.label_order == () and s.ai_prefix == "?"
    assert s.non_group_names == (
        "priority:very-high", "priority:high", "priority:mid-high", "priority:mid", "priority:mid-low", "priority:low",
        "hierarchified-to-archive",
    )  # fmt: skip
    skills, refreshed = await list_skills(conn)
    names = {k.name for k in skills}
    assert {"classify-emails", "classify-all-emails", "list-job-postings-from-email", "apply-to-jobs-in-email",
            "personal-skills:organize-hierarchy", "update-workflowy"} <= names  # fmt: skip
    assert refreshed is None and {k.source for k in skills} == {"seed"}
    steps = await list_pipeline_steps(conn)
    assert [p.position for p in steps] == [1, 2, 3, 4, 5, 6]
    assert [p.skill for p in steps][1:] == [
        "job-hunt-demo-project-plans", "implement-job-hunt-demos", "deploy-job-hunt-demos",
        "create-screenshots-or-mockups", "record-demo-video",
    ]  # fmt: skip
    cur = await conn.execute(
        "select version, skill_synced_version, archive_done, allow_new_labels from classification_rules"
    )
    assert await cur.fetchall() == [
        {"version": 1, "skill_synced_version": 0, "archive_done": True, "allow_new_labels": False}
    ]


# ---------------------------------------------------------------- seed never overwrites or resurrects


async def test_seeding_twice_changes_nothing(conn: Conn) -> None:
    before = await snapshot(conn)
    await seed(conn)
    await seed(conn)
    assert await snapshot(conn) == before


async def test_edited_seeded_rows_are_kept(conn: Conn) -> None:
    await conn.execute(
        "update actions set label = 'My list', icon = 'star', extra_prompt = 'x', position = 99 where seed_key = 'list-job-postings'"
    )
    await conn.execute("update settings set value = '[\"news\"]' where key = 'label_order'")
    await conn.execute("update settings set value = '[]' where key = 'non_group_names'")
    await conn.execute("update classification_rules set general = 'mine', version = 5")
    await conn.execute("update pipeline_steps set label = 'Mine' where position = 1")
    await conn.execute("update skills set description = 'kept' where name = 'classify-emails'")
    await conn.commit()
    await seed(conn)
    cur = await conn.execute(
        "select label, icon, extra_prompt, position from actions where seed_key = 'list-job-postings'"
    )
    assert await cur.fetchone() == {"label": "My list", "icon": "star", "extra_prompt": "x", "position": 99}
    s = await get_grouping_settings(conn)
    assert s.label_order == ("news",) and s.non_group_names == ()
    cur = await conn.execute("select general, version from classification_rules")
    assert await cur.fetchone() == {"general": "mine", "version": 5}
    assert (await list_pipeline_steps(conn))[0].label == "Mine"
    skills, _ = await list_skills(conn)
    assert next(k for k in skills if k.name == "classify-emails").description == "kept"


async def test_a_deleted_seeded_action_is_not_resurrected(conn: Conn) -> None:
    await conn.execute("update actions set deleted_at = now() where seed_key = 'list-job-postings'")
    await conn.commit()
    await seed(conn)
    assert "list-job-postings" not in [a.key for a in await list_actions(conn)]
    assert "list-job-postings" in [a.key for a in await list_actions(conn, include_deleted=True)]
    cur = await conn.execute("select count(*) as n from actions where seed_key = 'list-job-postings'")
    assert await cur.fetchone() == {"n": 1}


async def test_a_new_seed_in_a_later_release_goes_to_the_end(conn: Conn, monkeypatch: pytest.MonkeyPatch) -> None:
    new = ActionSeed("later-seed", "Later", "star", "skill", None, "later-skill", "ref", {"type": "all"}, False, False)
    monkeypatch.setattr(seed_module, "ACTION_SEEDS", (*ACTION_SEEDS, new))
    await conn.execute("update actions set position = 40 where seed_key = 'forward'")
    await conn.commit()
    await seed(conn)
    actions = await list_actions(conn)
    assert actions[-1].key == "later-seed" and actions[-1].position == 41
    await seed(conn)
    assert [a.key for a in await list_actions(conn)].count("later-seed") == 1


async def test_seeding_does_not_reorder_after_the_owner_reorders(conn: Conn) -> None:
    await conn.execute("update actions set position = 100 - position where seed_key in ('archive', 'trash', 'reply')")
    await conn.commit()
    before = [(a.key, a.position) for a in await list_actions(conn)]
    await seed(conn)
    assert [(a.key, a.position) for a in await list_actions(conn)] == before


async def test_concurrent_seeding_creates_no_duplicates(fresh_db: str) -> None:
    conns = [await connect(fresh_db) for _ in range(4)]
    try:
        async with await system_connect(fresh_db) as system:
            await migrate(system)
        await asyncio.gather(*(seed(c) for c in conns))
        cur = await conns[0].execute("select count(*) as n, count(distinct seed_key) as d from actions")
        row = await cur.fetchone()
        assert row is not None and row["n"] == row["d"] == len(ACTION_SEEDS)
    finally:
        for c in conns:
            await c.close()


async def test_a_database_that_has_the_later_classify_migration_still_gets_local_jobs(
    fresh_db: str, tmp_path: Path
) -> None:
    for path in MIGRATIONS_DIR.glob("*.sql"):
        if path.name != "0024_local_ai_jobs.sql":
            shutil.copy(path, tmp_path)
    async with await system_connect(fresh_db) as c:
        assert "0025_classify_ai.sql" in await migrate(c, directory=tmp_path)
        assert await migrate(c) == ["0024_local_ai_jobs.sql"]
