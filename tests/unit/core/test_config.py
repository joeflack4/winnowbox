"""Config: environment parsing, mode rules, and that secrets never leak into errors or reprs."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from app.core.config import ConfigError, load_config

CORE = {
    "database_url": "postgresql://user:db-pass-123@db.example.com/app",
    "password_hash": "scrypt$16$8$1$c2FsdA$aGFzaA",
    "session_key": "s" * 40,
    "agent_token_hash": "a" * 64,
}
GMAIL = {
    "client_id": "id-1",
    "client_secret": "client-secret-xyz",
    "refresh_token": "refresh-xyz",
    "address": "owner@example.com",
}
CLAUDE = {"fire_url": "https://claude.example.com/fire", "fire_token": "fire-token-xyz"}


def env(**extra: str) -> dict[str, str]:
    base = {"WINNOWBOX_CORE": json.dumps(CORE)}
    base.update(extra)
    return base


def test_defaults_and_core_secret() -> None:
    c = load_config(env())
    assert (c.gmail_mode, c.runner_mode, c.runner_delivery) == ("demo", "demo", "callback")
    assert c.database_url == CORE["database_url"]
    assert c.core.session_key == CORE["session_key"]
    assert c.gmail_secrets is None and c.claude_secrets is None
    assert (c.inbox_max_threads, c.run_timeout_minutes, c.runner_max_fires_per_hour) == (300, 20, 600)
    assert c.test_hooks is False
    assert c.public_base_url == "http://localhost:8000"


def test_database_url_env_wins_over_secret() -> None:
    assert load_config(env(DATABASE_URL="postgresql://other/db")).database_url == "postgresql://other/db"


def test_database_url_is_required() -> None:
    with pytest.raises(ConfigError, match="DATABASE_URL"):
        load_config({})


def test_empty_secrets_mean_not_connected() -> None:
    c = load_config(env(WINNOWBOX_GMAIL="{}", WINNOWBOX_CLAUDE="{}"))
    assert c.gmail_secrets is None and c.claude_secrets is None


def test_gmail_and_claude_secrets_parse() -> None:
    c = load_config(
        env(
            WINNOWBOX_GMAIL=json.dumps(GMAIL),
            WINNOWBOX_CLAUDE=json.dumps(CLAUDE),
            GMAIL_MODE="real",
            RUNNER_MODE="routine",
            PUBLIC_BASE_URL="https://app.example.com/",
        )
    )
    assert c.gmail_secrets is not None and c.gmail_secrets.address == "owner@example.com"
    assert c.claude_secrets is not None and c.claude_secrets.fire_url.endswith("/fire")
    assert c.public_base_url == "https://app.example.com"
    assert c.origin == "https://app.example.com"
    assert c.secure_cookies


def test_secret_from_file(tmp_path: Path) -> None:
    f = tmp_path / "core.json"
    f.write_text(json.dumps(CORE))
    assert load_config({"WINNOWBOX_CORE_FILE": str(f)}).core.agent_token_hash == "a" * 64
    # The variable itself wins over the file.
    other = dict(CORE, agent_token_hash="b" * 64)
    assert (
        load_config({"WINNOWBOX_CORE": json.dumps(other), "WINNOWBOX_CORE_FILE": str(f)}).core.agent_token_hash
        == "b" * 64
    )


def test_unreadable_file_names_the_setting_not_the_path(tmp_path: Path) -> None:
    with pytest.raises(ConfigError) as e:
        load_config({"WINNOWBOX_CORE_FILE": str(tmp_path / "missing-secret.json")})
    assert "WINNOWBOX_CORE_FILE" in str(e.value) and "missing-secret" not in str(e.value)


def test_partial_gmail_secret_is_refused_by_key_name() -> None:
    with pytest.raises(ConfigError) as e:
        load_config(env(WINNOWBOX_GMAIL=json.dumps({"client_id": "x", "client_secret": "supersecretvalue"})))
    assert "refresh_token" in str(e.value) and "supersecretvalue" not in str(e.value)


def test_bad_json_does_not_echo_the_value() -> None:
    with pytest.raises(ConfigError) as e:
        load_config({"WINNOWBOX_CORE": '{"database_url": "postgresql://u:topsecret@h/d" oops'})
    assert "topsecret" not in str(e.value) and "WINNOWBOX_CORE" in str(e.value)
    assert e.value.__cause__ is None and e.value.__suppress_context__


def test_non_object_json_is_refused() -> None:
    with pytest.raises(ConfigError, match="JSON object"):
        load_config({"WINNOWBOX_CORE": '["a"]'})


def test_short_session_key_is_refused_without_the_value() -> None:
    with pytest.raises(ConfigError) as e:
        load_config(env(WINNOWBOX_CORE=json.dumps(dict(CORE, session_key="short-key"))))
    assert "short-key" not in str(e.value)


def test_validation_errors_do_not_echo_values() -> None:
    with pytest.raises(ConfigError) as e:
        load_config(env(GMAIL_MODE="sneaky-value"))
    assert "sneaky-value" not in str(e.value) and "gmail_mode" in str(e.value)
    with pytest.raises(ConfigError) as e2:
        load_config(env(INBOX_MAX_THREADS="lots-and-lots"))
    assert "lots-and-lots" not in str(e2.value)


def test_reprs_hide_secrets() -> None:
    c = load_config(env(WINNOWBOX_GMAIL=json.dumps(GMAIL), WINNOWBOX_CLAUDE=json.dumps(CLAUDE)))
    text = " ".join([repr(c), str(c), repr(c.core), repr(c.gmail_secrets), repr(c.claude_secrets)])
    for secret in (
        "db-pass-123",
        CORE["session_key"],
        "a" * 64,
        "client-secret-xyz",
        "refresh-xyz",
        "fire-token-xyz",
        "owner@example.com",
    ):
        assert secret not in text


def test_test_hooks_parsing() -> None:
    assert load_config(env(TEST_HOOKS="1")).test_hooks is True
    assert load_config(env(TEST_HOOKS="0")).test_hooks is False
    assert load_config(env(TEST_HOOKS="")).test_hooks is False
    with pytest.raises(ConfigError, match="TEST_HOOKS"):
        load_config(env(TEST_HOOKS="maybe"))


def test_test_hooks_with_real_gmail_refuses_to_start() -> None:
    with pytest.raises(ConfigError, match="TEST_HOOKS"):
        load_config(
            env(TEST_HOOKS="1", GMAIL_MODE="real", RUNNER_MODE="disabled", PUBLIC_BASE_URL="https://app.example.com")
        )


def test_real_gmail_with_demo_runner_refuses_to_start() -> None:
    with pytest.raises(ConfigError, match="RUNNER_MODE=demo"):
        load_config(env(GMAIL_MODE="real", RUNNER_MODE="demo", PUBLIC_BASE_URL="https://app.example.com"))


def test_real_gmail_with_each_other_runner_starts_even_without_secrets() -> None:
    for mode in ("disabled", "routine", "local"):
        c = load_config(env(GMAIL_MODE="real", RUNNER_MODE=mode, PUBLIC_BASE_URL="https://app.example.com"))
        assert c.gmail_secrets is None  # "Gmail is not connected" is a runtime state, not a start-up error


def test_demo_with_each_runner_mode_starts() -> None:
    for mode in ("demo", "disabled", "routine", "local"):
        assert load_config(env(RUNNER_MODE=mode, PUBLIC_BASE_URL="http://localhost:9")).runner_mode == mode


def test_public_url_required_when_it_matters() -> None:
    with pytest.raises(ConfigError, match="PUBLIC_BASE_URL"):
        load_config(env(GMAIL_MODE="real", RUNNER_MODE="disabled"))
    with pytest.raises(ConfigError, match="PUBLIC_BASE_URL"):
        load_config(env(RUNNER_MODE="routine"))


@pytest.mark.parametrize(
    "url", ["http://localhost:8000", "http://127.0.0.1:3000", "http://[::1]:8000", "http://app.localhost"]
)
def test_http_allowed_for_local_hosts(url: str) -> None:
    c = load_config(env(PUBLIC_BASE_URL=url))
    assert not c.secure_cookies and c.origin == url


@pytest.mark.parametrize("url", ["http://app.example.com", "ftp://localhost", "localhost:8000", "https://"])
def test_http_refused_for_other_hosts_and_bad_schemes(url: str) -> None:
    with pytest.raises(ConfigError, match="PUBLIC_BASE_URL"):
        load_config(env(PUBLIC_BASE_URL=url))


def test_cloud_run_requires_https() -> None:
    with pytest.raises(ConfigError, match="https"):
        load_config(env(K_SERVICE="winnowbox"))  # default localhost http would give the weak cookie
    assert load_config(env(K_SERVICE="winnowbox", PUBLIC_BASE_URL="https://app.example.com")).secure_cookies


def test_environment_is_not_read_when_a_mapping_is_given(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("GMAIL_MODE", "real")
    monkeypatch.setenv("TEST_HOOKS", "1")
    assert load_config(env()).gmail_mode == "demo"
