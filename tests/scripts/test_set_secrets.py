"""scripts/set_secrets.py, with a fake gcloud and a fake `security` (Keychain). No real secret is read or made."""

from __future__ import annotations

import getpass
import hashlib
import json
import sys
from types import ModuleType

import pytest

from app.core.auth import hash_agent_token, hash_password, verify_password
from tests.scripts.conftest import load_script
from tests.scripts.fakes import Fakes

NEON = "postgresql://user:pw-for-tests@db.example.com/winnowbox?sslmode=require"
GOOD_FIRE = "https://api.anthropic.com/v1/claude_code/routines/trig_example123/fire"


@pytest.fixture
def mod(monkeypatch: pytest.MonkeyPatch, fakes: Fakes) -> ModuleType:
    module = load_script("set_secrets")
    monkeypatch.setattr(module, "MAC", True)
    return module


@pytest.fixture
def ready(fakes: Fakes) -> Fakes:
    """The Neon address is in the Keychain, as the owner has it."""
    fakes.put_keychain("winnowbox-neon-url", NEON)
    return fakes


def run(mod: ModuleType, *args: str) -> int:
    return int(mod.main(["--project", "test-project", *args]))


def test_first_run_makes_hashes_and_keeps_plaintext_in_keychain(
    mod: ModuleType, ready: Fakes, capsys: pytest.CaptureFixture[str]
) -> None:
    assert run(mod) == 0
    core = ready.live("winnowbox-core")
    assert set(core) == {"database_url", "password_hash", "agent_token_hash", "session_key"}
    assert core["database_url"] == NEON
    password = ready.keychain["winnowbox-password"]
    token = ready.keychain["winnowbox-agent-token"]
    assert verify_password(password, core["password_hash"])
    assert core["agent_token_hash"] == hash_agent_token(token)
    assert len(core["session_key"]) >= 32
    # 24 random bytes make a 32-character URL-safe password
    assert len(password) == 32
    for value in (password, token):
        assert value not in json.dumps(core)
    # both optional secrets start as {} so that Cloud Run can point at them
    assert ready.live("winnowbox-gmail") == {}
    assert ready.live("winnowbox-claude") == {}
    seen = capsys.readouterr()
    for secret in (password, token, NEON, core["password_hash"], core["agent_token_hash"], core["session_key"]):
        assert secret not in seen.out + seen.err


def test_no_secret_is_ever_an_argument(mod: ModuleType, ready: Fakes) -> None:
    assert run(mod) == 0
    assert run(mod, "--new-password") == 0
    core = ready.live("winnowbox-core")
    secrets_seen = [
        ready.keychain["winnowbox-password"],
        ready.keychain["winnowbox-agent-token"],
        NEON,
        core["password_hash"],
        core["agent_token_hash"],
        core["session_key"],
    ]
    argv = ready.all_argv_text()
    for value in secrets_seen:
        assert value not in argv
    # the Keychain is written through `security -i` (a command on standard input), never `-w VALUE`
    for args in ready.calls("security"):
        assert "add-generic-password" not in args
        assert "-w" not in args or args[0] == "find-generic-password"
    assert ["-i"] in ready.calls("security")
    # and gcloud gets values only on standard input
    assert all("--data-file=-" in args for args in ready.calls("gcloud") if args[:3] == ["secrets", "versions", "add"])


def test_second_run_changes_nothing(mod: ModuleType, ready: Fakes, capsys: pytest.CaptureFixture[str]) -> None:
    assert run(mod) == 0
    before = ready.secret_versions("winnowbox-core")
    keychain = ready.keychain
    assert run(mod) == 0
    assert ready.secret_versions("winnowbox-core") == before
    assert ready.keychain == keychain
    assert "already up to date" in capsys.readouterr().out


def test_other_fields_survive_an_update(mod: ModuleType, ready: Fakes) -> None:
    ready.put_secret("winnowbox-core", {"extra_field": "keep me", "session_key": "k" * 40})
    assert run(mod) == 0
    core = ready.live("winnowbox-core")
    assert core["extra_field"] == "keep me"
    assert core["session_key"] == "k" * 40  # an existing session key is never replaced by a re-run
    assert "password_hash" in core


def test_new_password_replaces_only_login_fields(mod: ModuleType, ready: Fakes) -> None:
    assert run(mod) == 0
    first = ready.live("winnowbox-core")
    old_password = ready.keychain["winnowbox-password"]
    assert run(mod, "--new-password") == 0
    second = ready.live("winnowbox-core")
    new_password = ready.keychain["winnowbox-password"]
    assert new_password != old_password
    assert verify_password(new_password, second["password_hash"])
    assert not verify_password(old_password, second["password_hash"])
    assert second["database_url"] == first["database_url"]
    assert second["agent_token_hash"] == first["agent_token_hash"]
    assert second["session_key"] != first["session_key"]  # every browser is signed out
    # old versions are gone, only the newest is live
    assert ready.states("winnowbox-core").count("ENABLED") == 1
    assert ready.states("winnowbox-core")[:-1] == ["DESTROYED"] * (len(ready.states("winnowbox-core")) - 1)


def test_old_versions_are_disabled_before_they_are_destroyed(mod: ModuleType, ready: Fakes) -> None:
    assert run(mod) == 0
    assert run(mod, "--new-password") == 0
    verbs = [args[2] for args in ready.calls("gcloud") if args[:2] == ["secrets", "versions"]]
    last_add = len(verbs) - 1 - verbs[::-1].index("add")
    after = verbs[last_add:]
    assert after.index("access") < after.index("disable") < after.index("destroy")


def test_keep_old_versions_disables_but_does_not_destroy(mod: ModuleType, ready: Fakes) -> None:
    assert run(mod) == 0
    assert run(mod, "--new-password", "--keep-old-versions") == 0
    assert ready.states("winnowbox-core") == ["DISABLED", "ENABLED"]


def test_unconfirmed_new_version_leaves_the_old_one_live_and_keychain_unchanged(
    mod: ModuleType, ready: Fakes, capsys: pytest.CaptureFixture[str]
) -> None:
    assert run(mod) == 0
    before = ready.live("winnowbox-core")
    keychain = ready.keychain
    ready.mark("corrupt")  # reading the newest version back gives something else
    assert run(mod, "--new-password") == 1
    assert ready.states("winnowbox-core") == ["ENABLED", "DISABLED"]
    assert ready.secret_versions("winnowbox-core")[0]["data"] is not None  # the old one was not destroyed
    assert not any(args[2] == "destroy" for args in ready.calls("gcloud") if args[:2] == ["secrets", "versions"])
    assert json.loads(ready.secret_versions("winnowbox-core")[0]["data"]) == before
    assert ready.keychain == keychain  # the new password was never kept, the old one is back
    assert "could not be confirmed" in capsys.readouterr().err


def test_gcloud_failure_is_reported_without_values(
    mod: ModuleType, ready: Fakes, capsys: pytest.CaptureFixture[str]
) -> None:
    ready.mark("fail_add")
    assert run(mod) == 1
    seen = capsys.readouterr()
    assert "simulated failure" in seen.err
    for value in (NEON, *ready.keychain.values()):
        if value != NEON:  # NEON is the pre-existing Keychain item
            assert value not in seen.out + seen.err
    assert NEON not in seen.out + seen.err
    # a password made for this run was removed from the Keychain again
    assert "winnowbox-password" not in ready.keychain
    assert "winnowbox-agent-token" not in ready.keychain


def test_asks_for_the_database_address_when_the_keychain_has_none(
    mod: ModuleType, fakes: Fakes, monkeypatch: pytest.MonkeyPatch
) -> None:
    asked: list[str] = []

    def fake_getpass(prompt: str = "") -> str:
        asked.append(prompt)
        return NEON

    monkeypatch.setattr(getpass, "getpass", fake_getpass)
    assert run(mod) == 0
    assert len(asked) == 1
    assert fakes.live("winnowbox-core")["database_url"] == NEON
    assert "winnowbox-neon-url" not in fakes.keychain  # the prompt's answer is not kept anywhere


def test_a_bad_database_address_is_refused(mod: ModuleType, fakes: Fakes, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(getpass, "getpass", lambda prompt="": "not a url")
    assert run(mod) == 1
    assert fakes.secret_versions("winnowbox-core") == []


def test_claude_stores_fire_url_and_token_with_hidden_input(
    mod: ModuleType, ready: Fakes, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    assert run(mod) == 0
    answers = iter([GOOD_FIRE, "token-for-tests-123"])
    prompts: list[str] = []

    def fake_getpass(prompt: str = "") -> str:
        prompts.append(prompt)
        return next(answers)

    monkeypatch.setattr(getpass, "getpass", fake_getpass)
    assert run(mod, "--claude") == 0
    assert ready.live("winnowbox-claude") == {"fire_url": GOOD_FIRE, "fire_token": "token-for-tests-123"}
    assert len(prompts) == 2
    seen = capsys.readouterr()
    assert GOOD_FIRE not in seen.out + seen.err
    assert "token-for-tests-123" not in seen.out + seen.err + ready.all_argv_text()


def test_google_stores_the_sign_in_client_with_hidden_input(
    mod: ModuleType, ready: Fakes, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    client_id = "1234567890-abcdefg.apps.googleusercontent.com"
    monkeypatch.setattr(getpass, "getpass", lambda prompt="": "not a client id")
    assert run(mod, "--google") == 1
    assert ready.secret_versions("winnowbox-google") == []
    answers = iter([client_id, "client-secret-for-tests"])
    monkeypatch.setattr(getpass, "getpass", lambda prompt="": next(answers))
    assert run(mod, "--google") == 0
    assert ready.live("winnowbox-google") == {"client_id": client_id, "client_secret": "client-secret-for-tests"}
    seen = capsys.readouterr()
    assert "client-secret-for-tests" not in seen.out + seen.err + ready.all_argv_text()
    assert client_id not in seen.out + seen.err + ready.all_argv_text()


def test_claude_refuses_a_foreign_url(mod: ModuleType, ready: Fakes, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(getpass, "getpass", lambda prompt="": "https://evil.example.com/v1/claude_code/routines/x/fire")
    assert run(mod, "--claude") == 1
    assert ready.secret_versions("winnowbox-claude") == []


def test_claude_update_keeps_the_other_field(mod: ModuleType, ready: Fakes, monkeypatch: pytest.MonkeyPatch) -> None:
    ready.put_secret("winnowbox-claude", {"fire_url": GOOD_FIRE, "fire_token": "old-token-123456", "note": "kept"})
    answers = iter([GOOD_FIRE, "new-token-123456"])
    monkeypatch.setattr(getpass, "getpass", lambda prompt="": next(answers))
    assert run(mod, "--claude") == 0
    live = ready.live("winnowbox-claude")
    assert live["fire_token"] == "new-token-123456"
    assert live["note"] == "kept"


def test_not_a_mac_needs_show_once(
    mod: ModuleType, ready: Fakes, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setattr(mod, "MAC", False)
    monkeypatch.setattr(getpass, "getpass", lambda prompt="": NEON)
    assert run(mod) == 1
    assert "--show-once" in capsys.readouterr().err
    assert ready.secret_versions("winnowbox-core") == []
    assert run(mod, "--show-once") == 0
    shown = capsys.readouterr().out
    core = ready.live("winnowbox-core")
    password = next(w for w in shown.split() if verify_password(w, core["password_hash"]))
    assert password
    assert ready.keychain.get("winnowbox-password") is None


def test_keychain_refuses_awkward_values(mod: ModuleType, fakes: Fakes) -> None:
    for bad in ('abc"def' * 4, "short", "has space in it 123456", "x;y\nz" * 5):
        with pytest.raises(mod.SecretError):
            mod.keychain_save("winnowbox-password", bad)
    assert fakes.calls("security") == []


def test_hashes_use_the_apps_own_functions(mod: ModuleType, fakes: Fakes) -> None:
    assert mod.hash_agent_token("abc") == hashlib.sha256(b"abc").hexdigest() == hash_agent_token("abc")
    assert verify_password("pw", hash_password("pw"))
    assert mod._auth().hash_password.__module__ == "app.core.auth"
    assert "app.core.auth" in sys.modules


def test_separate_database_logins_take_the_owners_address_out_and_back(
    mod: ModuleType, ready: Fakes, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    assert run(mod) == 0
    before = ready.live("winnowbox-core")
    urls = iter(["postgresql://req:pw@db.example.com/w", "postgresql://auth:pw@db.example.com/w"])
    monkeypatch.setattr(getpass, "getpass", lambda prompt="": next(urls))
    assert run(mod, "--db-logins") == 0
    split = ready.live("winnowbox-core")
    assert "database_url" not in split and split["auth_database_url"].startswith("postgresql://auth:")
    assert split["session_key"] == before["session_key"]
    assert run(mod) == 0  # a later run doesn't put the owner's address back
    assert "database_url" not in ready.live("winnowbox-core")
    assert run(mod, "--one-login") == 0
    assert ready.live("winnowbox-core") == before
    assert "pw@" not in capsys.readouterr().out
