"""scripts/gmail_connect.py against a fake Google and a fake gcloud (guide section 5.3)."""

from __future__ import annotations

import builtins
import contextlib
import json
import threading
import urllib.request
import webbrowser
from collections.abc import Iterator
from pathlib import Path
from types import ModuleType

import pytest

from tests.scripts import fake_google
from tests.scripts.conftest import load_script
from tests.scripts.fake_google import ADDRESS, CLIENT_ID, CLIENT_SECRET, REFRESH_TOKEN, FakeGoogle
from tests.scripts.fakes import Fakes


@pytest.fixture
def google() -> Iterator[FakeGoogle]:
    with FakeGoogle() as server:
        yield server


@pytest.fixture
def client_file(tmp_path: Path) -> Path:
    path = tmp_path / "client_file.json"
    path.write_text(json.dumps({"installed": {"client_id": CLIENT_ID, "client_secret": CLIENT_SECRET}}))
    return path


class Browser:
    """Stands in for the user's browser: opens the consent URL and follows the redirects, in a thread."""

    def __init__(self) -> None:
        self.opened: list[str] = []
        self.threads: list[threading.Thread] = []

    def open(self, url: str) -> bool:
        self.opened.append(url)

        def go() -> None:
            with contextlib.suppress(Exception):  # the script may already have stopped listening
                urllib.request.urlopen(url, timeout=10).read()  # noqa: S310

        thread = threading.Thread(target=go, daemon=True)
        thread.start()
        self.threads.append(thread)
        return True


@pytest.fixture
def mod(google: FakeGoogle, fakes: Fakes, monkeypatch: pytest.MonkeyPatch) -> ModuleType:
    module = load_script("gmail_connect")
    monkeypatch.setattr(module, "AUTH_URL", f"{google.base}/auth")
    monkeypatch.setattr(module, "TOKEN_URL", f"{google.base}/token")
    monkeypatch.setattr(module, "PROFILE_URL", f"{google.base}/profile")
    return module


@pytest.fixture
def browser(monkeypatch: pytest.MonkeyPatch) -> Browser:
    fake = Browser()
    monkeypatch.setattr(webbrowser, "open", fake.open)
    return fake


def answers(monkeypatch: pytest.MonkeyPatch, *given: str) -> list[str]:
    """Feed input() calls; return the prompts."""
    queue = list(given)
    prompts: list[str] = []

    def fake_input(prompt: str = "") -> str:
        prompts.append(prompt)
        return queue.pop(0)

    monkeypatch.setattr(builtins, "input", fake_input)
    return prompts


def run(mod: ModuleType, client_file: Path, *extra: str) -> int:
    return int(mod.main(["--project", "test-project", "--client-file", str(client_file), *extra]))


def test_connects_and_saves_one_json_value(
    mod: ModuleType,
    google: FakeGoogle,
    fakes: Fakes,
    browser: Browser,
    client_file: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    fakes.put_secret("winnowbox-gmail", {})
    answers(monkeypatch, ADDRESS, "n")
    assert run(mod, client_file) == 0
    assert fakes.live("winnowbox-gmail") == {
        "client_id": CLIENT_ID,
        "client_secret": CLIENT_SECRET,
        "refresh_token": REFRESH_TOKEN,
        "address": ADDRESS,
    }
    seen = capsys.readouterr()
    assert "Saved. Mailbox matches." in seen.out
    # nothing secret on screen, in arguments, or anywhere in the project's temp files
    for value in (REFRESH_TOKEN, fake_google.ACCESS_TOKEN, CLIENT_SECRET, fake_google.CODE, ADDRESS):
        assert value not in seen.out + seen.err + fakes.all_argv_text()
    assert client_file.exists()  # the answer was "n"
    # older versions are disabled then destroyed after the new one was read back
    assert fakes.states("winnowbox-gmail") == ["DESTROYED", "ENABLED"]


def test_the_consent_request_is_loopback_with_state_pkce_and_one_scope(
    mod: ModuleType,
    google: FakeGoogle,
    fakes: Fakes,
    browser: Browser,
    client_file: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    answers(monkeypatch, ADDRESS, "n")
    assert run(mod, client_file) == 0
    (params,) = google.auth_params
    assert params["scope"] == fake_google.SCOPE
    assert params["response_type"] == "code"
    assert params["access_type"] == "offline"
    assert params["prompt"] == "consent"
    assert params["code_challenge_method"] == "S256"
    assert len(params["code_challenge"]) == 43
    assert len(params["state"]) >= 32
    assert params["redirect_uri"].startswith("http://127.0.0.1:")
    assert params["client_id"] == CLIENT_ID
    # the code exchange carried the verifier (the fake checks that it hashes to the challenge) and the same redirect
    (form,) = google.token_forms
    assert len(form["code_verifier"]) >= 43
    assert form["redirect_uri"] == params["redirect_uri"]
    assert form["grant_type"] == "authorization_code"


def test_a_different_mailbox_saves_nothing(
    mod: ModuleType,
    google: FakeGoogle,
    fakes: Fakes,
    browser: Browser,
    client_file: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    google.address = "someone.else@example.com"
    answers(monkeypatch, ADDRESS)
    assert run(mod, client_file) == 1
    seen = capsys.readouterr()
    assert "different mailbox" in seen.err
    assert "someone.else" not in seen.out + seen.err
    assert not any(args[:3] == ["secrets", "versions", "add"] for args in fakes.calls("gcloud"))
    assert fakes.secret_versions("winnowbox-gmail") == []


def test_address_comparison_ignores_case(
    mod: ModuleType,
    google: FakeGoogle,
    fakes: Fakes,
    browser: Browser,
    client_file: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    google.address = "Owner@Example.com"
    answers(monkeypatch, "  OWNER@example.com ", "n")
    assert run(mod, client_file) == 0
    assert fakes.live("winnowbox-gmail")["address"] == "owner@example.com"


def test_a_forged_request_with_the_wrong_state_is_ignored(
    mod: ModuleType,
    google: FakeGoogle,
    fakes: Fakes,
    browser: Browser,
    client_file: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    google.mode = "wrong_state_then_ok"
    answers(monkeypatch, ADDRESS, "n")
    assert run(mod, client_file) == 0
    assert [form["code"] for form in google.token_forms] == [fake_google.CODE]  # the forged code was never used


def test_an_answer_with_the_wrong_state_is_never_used(
    mod: ModuleType,
    google: FakeGoogle,
    fakes: Fakes,
    browser: Browser,
    client_file: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    google.mode = "wrong_state"
    answers(monkeypatch, ADDRESS)
    monkeypatch.setattr(mod, "WAIT_SECONDS", 2)
    code = mod.main(["--project", "test-project", "--client-file", str(client_file)])
    assert code == 1
    assert google.token_forms == []
    assert "Timed out" in capsys.readouterr().err
    assert fakes.secret_versions("winnowbox-gmail") == []


def test_refusing_consent_saves_nothing(
    mod: ModuleType,
    google: FakeGoogle,
    fakes: Fakes,
    browser: Browser,
    client_file: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    google.mode = "denied"
    answers(monkeypatch, ADDRESS)
    assert run(mod, client_file) == 1
    assert "did not grant" in capsys.readouterr().err
    assert google.token_forms == []
    assert fakes.secret_versions("winnowbox-gmail") == []


def test_more_than_the_one_scope_is_refused(
    mod: ModuleType,
    google: FakeGoogle,
    fakes: Fakes,
    browser: Browser,
    client_file: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    google.granted_scope = f"{fake_google.SCOPE} https://www.googleapis.com/auth/gmail.send"
    answers(monkeypatch, ADDRESS)
    assert run(mod, client_file) == 1
    assert fakes.secret_versions("winnowbox-gmail") == []


def test_no_refresh_token_is_an_error_that_says_what_to_do(
    mod: ModuleType,
    google: FakeGoogle,
    fakes: Fakes,
    browser: Browser,
    client_file: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    google.refresh_token = None
    answers(monkeypatch, ADDRESS)
    assert run(mod, client_file) == 1
    assert "no refresh token" in capsys.readouterr().err
    assert fakes.secret_versions("winnowbox-gmail") == []


def test_google_error_text_never_leaks_into_the_message(
    mod: ModuleType,
    google: FakeGoogle,
    fakes: Fakes,
    browser: Browser,
    client_file: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    google.token_error = "invalid_grant"
    answers(monkeypatch, ADDRESS)
    assert run(mod, client_file) == 1
    err = capsys.readouterr().err
    assert "status 400" in err
    assert "invalid_grant" in err
    assert CLIENT_SECRET not in err


def test_gcloud_failure_is_an_error_without_tokens(
    mod: ModuleType,
    google: FakeGoogle,
    fakes: Fakes,
    browser: Browser,
    client_file: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    fakes.mark("fail_add")
    answers(monkeypatch, ADDRESS)
    assert run(mod, client_file) == 1
    seen = capsys.readouterr()
    assert "simulated failure" in seen.err
    assert REFRESH_TOKEN not in seen.out + seen.err
    assert "Saved" not in seen.out


def test_old_versions_are_kept_disabled_with_the_option(
    mod: ModuleType,
    google: FakeGoogle,
    fakes: Fakes,
    browser: Browser,
    client_file: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    fakes.put_secret("winnowbox-gmail", {"refresh_token": "old"})
    answers(monkeypatch, ADDRESS, "n")
    assert run(mod, client_file, "--keep-old-versions") == 0
    assert fakes.states("winnowbox-gmail") == ["DISABLED", "ENABLED"]


def test_offers_to_delete_the_client_file(
    mod: ModuleType,
    google: FakeGoogle,
    fakes: Fakes,
    browser: Browser,
    client_file: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    prompts = answers(monkeypatch, ADDRESS, "y")
    assert run(mod, client_file) == 0
    assert not client_file.exists()
    assert "Delete the downloaded client file" in prompts[-1]


def test_the_client_file_is_not_offered_for_deletion_when_nothing_was_saved(
    mod: ModuleType,
    google: FakeGoogle,
    fakes: Fakes,
    browser: Browser,
    client_file: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    google.address = "other@example.com"
    prompts = answers(monkeypatch, ADDRESS)
    assert run(mod, client_file) == 1
    assert len(prompts) == 1
    assert client_file.exists()


def test_only_a_desktop_client_file_is_accepted(
    mod: ModuleType, fakes: Fakes, tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    web = tmp_path / "web.json"
    web.write_text(json.dumps({"web": {"client_id": "a", "client_secret": "b"}}))
    assert run(mod, web) == 1
    assert "Desktop app" in capsys.readouterr().err
    broken = tmp_path / "broken.json"
    broken.write_text("{not json")
    assert run(mod, broken) == 1


def test_nothing_is_written_to_disk(
    mod: ModuleType,
    google: FakeGoogle,
    fakes: Fakes,
    browser: Browser,
    client_file: Path,
    monkeypatch: pytest.MonkeyPatch,
    tmp_path: Path,
) -> None:
    before = {p for p in tmp_path.rglob("*") if p.is_file()}
    monkeypatch.chdir(tmp_path)
    answers(monkeypatch, ADDRESS, "n")
    assert run(mod, client_file) == 0
    after = {p for p in tmp_path.rglob("*") if p.is_file() and "fakestate" not in p.parts}
    assert after == {p for p in before if "fakestate" not in p.parts}
    for path in after:
        text = path.read_text()
        if path != client_file:
            assert REFRESH_TOKEN not in text


def test_no_browser_is_an_error(
    mod: ModuleType,
    fakes: Fakes,
    client_file: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    monkeypatch.setattr(webbrowser, "open", lambda url: False)
    answers(monkeypatch, ADDRESS)
    assert run(mod, client_file) == 1
    assert "browser" in capsys.readouterr().err


def test_the_scope_is_the_single_gmail_modify(mod: ModuleType) -> None:
    assert mod.SCOPE == "https://www.googleapis.com/auth/gmail.modify"
    assert " " not in mod.SCOPE
