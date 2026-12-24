"""Start-up: config, migrate, seed, purge, adapters, error handlers; and the refusals."""

from __future__ import annotations

import json
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app.core.config import ConfigError
from app.core.db import OWNER_ID
from app.core.errors import ApiError
from app.core.lifecycle import purge_expired
from app.core.migrate import MIGRATIONS_DIR
from app.main import create_app
from tests.pgfixtures import system_connect

T0 = datetime(2031, 5, 5, 12, 0, tzinfo=UTC)


def set_env(monkeypatch: pytest.MonkeyPatch, dsn: str, **extra: str) -> None:
    for name in (
        "GMAIL_MODE",
        "RUNNER_MODE",
        "TEST_HOOKS",
        "PUBLIC_BASE_URL",
        "K_SERVICE",
        "WINNOWBOX_GMAIL",
        "WINNOWBOX_CLAUDE",
    ):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setenv("DATABASE_URL", dsn)
    monkeypatch.setenv("WINNOWBOX_CORE", json.dumps({"session_key": "k" * 40}))
    for k, v in extra.items():
        monkeypatch.setenv(k, v)


@pytest.fixture
def web_dist(tmp_path: Path) -> Path:
    (tmp_path / "index.html").write_text("<!doctype html><title>x</title>")
    return tmp_path


def test_startup_migrates_seeds_and_sets_state(fresh_db: str, monkeypatch: pytest.MonkeyPatch, web_dist: Path) -> None:
    set_env(monkeypatch, fresh_db)
    app = create_app(web_dist=web_dist)

    @app.get("/api/_core_probe")
    async def probe() -> None:
        raise ApiError(409, "label_exists", "already there")

    app.router.routes.insert(0, app.router.routes.pop())  # before the single-page-app catch-all

    with TestClient(app) as client:
        for name in ("config", "pool", "gmail", "runner", "clock"):
            assert hasattr(app.state, name), name
        assert app.state.config.gmail_mode == "demo"
        assert app.state.clock().tzinfo is not None
        r = client.get("/api/_core_probe")  # the handler installed during start-up applies
        assert r.status_code == 409 and r.json() == {"error": {"code": "label_exists", "message": "already there"}}
        assert client.get("/api/health").json() == {"ok": True}
    assert app.state.gmail is None and app.state.runner is None  # after shutdown

    import psycopg

    with psycopg.connect(fresh_db) as c:
        assert c.execute("select count(*) from actions").fetchone() == (10,)  # Archive and Delete are fixed buttons
        assert c.execute("select count(*) from schema_migrations").fetchone() == (
            len(list(MIGRATIONS_DIR.glob("*.sql"))),
        )


def test_a_second_start_changes_nothing(fresh_db: str, monkeypatch: pytest.MonkeyPatch, web_dist: Path) -> None:
    set_env(monkeypatch, fresh_db)
    import psycopg

    with TestClient(create_app(web_dist=web_dist)):
        pass
    with psycopg.connect(fresh_db) as c:
        c.execute("update actions set label = 'Edited' where seed_key = 'reply'")
        c.execute("update actions set deleted_at = now() where seed_key = 'forward'")
    with TestClient(create_app(web_dist=web_dist)):
        pass
    with psycopg.connect(fresh_db) as c:
        assert c.execute("select label from actions where seed_key = 'reply'").fetchone() == ("Edited",)
        assert c.execute("select count(*) from actions where deleted_at is not null").fetchone() == (1,)
        assert c.execute("select count(*) from actions").fetchone() == (10,)


def test_real_gmail_with_demo_runner_refuses_to_start(
    fresh_db: str, monkeypatch: pytest.MonkeyPatch, web_dist: Path
) -> None:
    set_env(monkeypatch, fresh_db, GMAIL_MODE="real", RUNNER_MODE="demo", PUBLIC_BASE_URL="https://app.example.com")
    with pytest.raises(ConfigError, match="RUNNER_MODE=demo"), TestClient(create_app(web_dist=web_dist)):
        pass


def test_test_hooks_with_real_gmail_refuses_to_start(
    fresh_db: str, monkeypatch: pytest.MonkeyPatch, web_dist: Path
) -> None:
    set_env(
        monkeypatch,
        fresh_db,
        GMAIL_MODE="real",
        RUNNER_MODE="disabled",
        TEST_HOOKS="1",
        PUBLIC_BASE_URL="https://app.example.com",
    )
    with pytest.raises(RuntimeError, match="TEST_HOOKS"):  # raised by create_app, and by load_config as well
        create_app(web_dist=web_dist)


def test_real_gmail_without_secret_starts_not_connected(
    fresh_db: str, monkeypatch: pytest.MonkeyPatch, web_dist: Path
) -> None:
    set_env(monkeypatch, fresh_db, GMAIL_MODE="real", RUNNER_MODE="disabled", PUBLIC_BASE_URL="https://app.example.com")
    with TestClient(create_app(web_dist=web_dist)) as client:
        assert client.app.state.config.gmail_secrets is None  # type: ignore[attr-defined]


async def test_purge_expired(dsn: str) -> None:
    conn = await system_connect(dsn)  # it cleans up for everybody
    await conn.execute("select set_config('app.user_id', %s, false)", (str(OWNER_ID),))
    await conn.execute(
        "insert into idempotency_keys (key, route, request_hash, status, created_at) values (gen_random_uuid(), 'r', 'h', 'done', %s)",
        (T0 - timedelta(hours=60),),
    )
    await conn.execute(
        "insert into runs (id, kind, status, nonce_hash, finished_at) values ('run_old', 'skill', 'completed', 'h', %s)",
        (T0 - timedelta(days=91),),
    )
    await conn.execute(
        "insert into runs (id, kind, status, nonce_hash, finished_at) values ('run_new', 'skill', 'completed', 'h', %s)",
        (T0 - timedelta(days=89),),
    )
    await conn.execute("insert into runs (id, kind, status, nonce_hash) values ('run_live', 'skill', 'running', 'h')")
    await conn.execute(
        "insert into login_failures (addr_hash, failed_at) values ('a', %s), ('b', %s)",
        (T0 - timedelta(days=2), T0 - timedelta(minutes=5)),
    )
    await conn.commit()
    await purge_expired(conn, now=T0)
    cur = await conn.execute("select id from runs order by id")
    assert [r["id"] for r in await cur.fetchall()] == ["run_live", "run_new"]
    cur = await conn.execute(
        "select (select count(*) from idempotency_keys) as k, (select count(*) from login_failures) as f"
    )
    assert await cur.fetchone() == {"k": 0, "f": 1}
    await conn.close()
