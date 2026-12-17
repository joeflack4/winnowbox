"""scripts/local_runner.py against a local fake app server and a fake `claude` program.

The real `claude` is never run and no live service is contacted. The job holds invented text so the tests can
check that it only ever travels on standard input, and the token only ever in the Authorization header."""

from __future__ import annotations

import json
import stat
import sys
import threading
from collections.abc import Iterator
from dataclasses import dataclass, field
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from types import ModuleType
from typing import Any

import pytest

from tests.scripts.conftest import ROOT, load_script
from tests.scripts.fakes import Fakes

TOKEN = "agent-token-for-tests-0123456789"
SECRET_TEXT = "Dear owner, my private words about the invoice"
NONCE = "nonce-for-tests"
RUN_ID = "run_01JTESTRUN0000000000000000"


@dataclass
class Seen:
    method: str
    path: str
    auth: str | None
    body: bytes


@dataclass
class AppState:
    jobs: list[dict[str, Any]] = field(default_factory=list)
    seen: list[Seen] = field(default_factory=list)
    report_status: int = 204
    jobs_status: int | None = None
    redirect_to: str | None = None


class FakeApp:
    """A tiny stand-in for the agent API on 127.0.0.1."""

    def __init__(self) -> None:
        self.state = AppState()
        state = self.state

        class Handler(BaseHTTPRequestHandler):
            def log_message(self, *args: Any) -> None:
                pass

            def _record(self) -> bytes:
                length = int(self.headers.get("Content-Length") or 0)
                body = self.rfile.read(length) if length else b""
                state.seen.append(Seen(self.command, self.path, self.headers.get("Authorization"), body))
                return body

            def _send(self, status: int, payload: bytes = b"", extra: dict[str, str] | None = None) -> None:
                self.send_response(status)
                for k, v in (extra or {}).items():
                    self.send_header(k, v)
                self.send_header("Content-Length", str(len(payload)))
                self.end_headers()
                self.wfile.write(payload)

            def do_GET(self) -> None:
                self._record()
                if state.redirect_to:
                    self._send(302, extra={"Location": state.redirect_to})
                elif state.jobs_status is not None:
                    self._send(state.jobs_status)
                elif state.jobs:
                    self._send(200, json.dumps(state.jobs.pop(0)).encode(), {"Content-Type": "application/json"})
                else:
                    self._send(204)

            def do_POST(self) -> None:
                self._record()
                self._send(state.report_status)

        self.server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.thread = threading.Thread(target=self.server.serve_forever, kwargs={"poll_interval": 0.02}, daemon=True)

    @property
    def url(self) -> str:
        return f"http://127.0.0.1:{self.server.server_address[1]}"

    def __enter__(self) -> FakeApp:
        self.thread.start()
        return self

    def __exit__(self, *exc: object) -> None:
        self.server.shutdown()
        self.server.server_close()
        self.thread.join(timeout=5)


@pytest.fixture
def app() -> Iterator[FakeApp]:
    with FakeApp() as fake:
        yield fake


@pytest.fixture
def mod() -> ModuleType:
    return load_script("local_runner")


FAKE_CLAUDE = r"""#!{python}
import json, os, sys, time
d = os.environ["FAKE_CLAUDE_DIR"]
cfg = json.load(open(os.path.join(d, "cfg.json")))
stdin = sys.stdin.read()
json.dump(
    {{"argv": sys.argv[1:], "stdin": stdin, "env_keys": sorted(os.environ), "cwd": os.getcwd()}},
    open(os.path.join(d, "call.json"), "w"),
)
if cfg.get("sleep"):
    time.sleep(cfg["sleep"])
sys.stdout.write(cfg.get("stdout", ""))
sys.exit(cfg.get("exit", 0))
"""


@dataclass
class FakeClaude:
    path: Path
    dir: Path

    def configure(self, **cfg: Any) -> None:
        (self.dir / "cfg.json").write_text(json.dumps(cfg))

    def call(self) -> dict[str, Any]:
        data: dict[str, Any] = json.loads((self.dir / "call.json").read_text())
        return data

    @property
    def called(self) -> bool:
        return (self.dir / "call.json").exists()


@pytest.fixture
def claude(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> FakeClaude:
    folder = tmp_path / "fakeclaude"
    folder.mkdir()
    program = folder / "claude"
    program.write_text(FAKE_CLAUDE.format(python=sys.executable))
    program.chmod(program.stat().st_mode | stat.S_IXUSR)
    monkeypatch.setenv("FAKE_CLAUDE_DIR", str(folder))
    fake = FakeClaude(program, folder)
    fake.configure(stdout='thinking...\n{"status": "completed", "result": {"emailed": true}}\n')
    return fake


def job(app: FakeApp, **changes: Any) -> dict[str, Any]:
    spec: dict[str, Any] = {
        "winnowbox_job": 1,
        "run_id": RUN_ID,
        "nonce": NONCE,
        "kind": "skill",
        "skill": "classify-emails",
        "extra_prompt": "",
        "args": {},
        "threads": [{"id": "t1", "subject": SECRET_TEXT, "last_message_from_owner": False, "text": SECRET_TEXT}],
        "rules": None,
        "delivery": "callback",
        "callback_url": f"{app.url}/api/agent/runs/{RUN_ID}/result",
        "limits": {"max_jobs": 10},
    }
    spec.update(changes)
    app.state.jobs.append(spec)
    return spec


@pytest.fixture(autouse=True)
def token_env(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("WINNOWBOX_AGENT_TOKEN", TOKEN)
    monkeypatch.delenv("WINNOWBOX_URL", raising=False)


def run(mod: ModuleType, app: FakeApp, claude: FakeClaude, *extra: str) -> int:
    return int(mod.main(["--base-url", app.url, "--claude", str(claude.path), *extra]))


def posts(app: FakeApp) -> list[Seen]:
    return [s for s in app.state.seen if s.method == "POST"]


# ---------------------------------------------------------------- the happy path


def test_once_fetches_runs_and_posts(
    mod: ModuleType, app: FakeApp, claude: FakeClaude, capsys: pytest.CaptureFixture[str]
) -> None:
    job(app)
    assert run(mod, app, claude, "--once") == 0
    get, post = app.state.seen
    assert (get.method, get.path, get.auth) == ("GET", "/api/agent/jobs/next", f"Bearer {TOKEN}")
    assert (post.path, post.auth) == (f"/api/agent/runs/{RUN_ID}/result", f"Bearer {TOKEN}")
    assert json.loads(post.body) == {"status": "completed", "result": {"emailed": True}, "nonce": NONCE}
    out = capsys.readouterr()
    assert RUN_ID in out.out
    assert TOKEN not in out.out + out.err
    assert SECRET_TEXT not in out.out + out.err


def test_job_goes_by_stdin_and_token_never_to_claude(mod: ModuleType, app: FakeApp, claude: FakeClaude) -> None:
    job(app)
    run(mod, app, claude, "--once")
    call = claude.call()
    assert call["stdin"].startswith("WINNOWBOX LOCAL RUN\n")
    assert SECRET_TEXT in call["stdin"]
    assert SECRET_TEXT not in " ".join(call["argv"])
    assert TOKEN not in " ".join(call["argv"]) + call["stdin"]
    assert "WINNOWBOX_AGENT_TOKEN" not in call["env_keys"]
    assert str(ROOT) not in call["cwd"]  # an empty working folder, not the repository


def test_prompt_has_the_app_host_and_no_placeholder(mod: ModuleType, app: FakeApp, claude: FakeClaude) -> None:
    job(app)
    run(mod, app, claude, "--once")
    prompt = claude.call()["argv"][1]
    assert claude.call()["argv"][0] == "-p"
    assert "<APP_HOST>" not in prompt
    assert f"ALLOWED HOST: {app.url.split('//')[1]}" in prompt


def test_tools_are_the_fewest_that_work(mod: ModuleType, app: FakeApp, claude: FakeClaude) -> None:
    job(app)
    run(mod, app, claude, "--once")
    argv = claude.call()["argv"]

    def value(flag: str) -> list[str]:
        return str(argv[argv.index(flag) + 1]).split(",")

    assert value("--tools") == ["Skill", "Read"]
    assert "Bash" not in value("--allowedTools")
    assert {"Bash", "Write", "Edit", "WebFetch"} <= set(value("--disallowedTools"))
    assert not [t for t in value("--allowedTools") if "send" in t or "reply" in t or "trash" in t]
    assert value("--permission-mode") == ["dontAsk"]
    assert "--no-session-persistence" in argv


def test_allow_tool_adds_a_tool_and_lifts_its_denial(mod: ModuleType, app: FakeApp, claude: FakeClaude) -> None:
    job(app)
    run(mod, app, claude, "--once", "--allow-tool", "WebFetch")
    argv = claude.call()["argv"]
    assert "WebFetch" in argv[argv.index("--allowedTools") + 1].split(",")
    assert "WebFetch" in argv[argv.index("--tools") + 1].split(",")
    assert "WebFetch" not in argv[argv.index("--disallowedTools") + 1].split(",")


def test_no_job_is_fine(mod: ModuleType, app: FakeApp, claude: FakeClaude, capsys: pytest.CaptureFixture[str]) -> None:
    assert run(mod, app, claude, "--once") == 0
    assert not claude.called
    assert posts(app) == []
    assert "No job" in capsys.readouterr().out


def test_report_keys_are_filtered_and_nonce_comes_from_the_job(mod: ModuleType) -> None:
    body = mod.build_report('{"status":"needs_input","question":"Which?","nonce":"evil","extra":1}\n', "good")
    assert body == {"status": "needs_input", "question": "Which?", "nonce": "good"}


# ---------------------------------------------------------------- failures of the session


def test_garbage_output_is_reported_as_failed(mod: ModuleType, app: FakeApp, claude: FakeClaude) -> None:
    claude.configure(stdout=f"I read: {SECRET_TEXT}\nno json here\n")
    job(app)
    assert run(mod, app, claude, "--once") == 0
    (post,) = posts(app)
    body = json.loads(post.body)
    assert body["status"] == "failed"
    assert SECRET_TEXT not in post.body.decode()


def test_unknown_status_is_reported_as_failed(mod: ModuleType, app: FakeApp, claude: FakeClaude) -> None:
    claude.configure(stdout='{"status": "hacked"}\n')
    job(app)
    run(mod, app, claude, "--once")
    assert json.loads(posts(app)[0].body)["status"] == "failed"


def test_claude_exit_error_is_reported_as_failed(mod: ModuleType, app: FakeApp, claude: FakeClaude) -> None:
    claude.configure(stdout='{"status": "completed"}\n', exit=1)
    job(app)
    run(mod, app, claude, "--once")
    assert json.loads(posts(app)[0].body)["status"] == "failed"


def test_timeout_is_reported_as_failed(mod: ModuleType, app: FakeApp, claude: FakeClaude) -> None:
    claude.configure(sleep=30)
    job(app)
    assert run(mod, app, claude, "--once", "--timeout", "0.5") == 0
    body = json.loads(posts(app)[0].body)
    assert body["status"] == "failed"
    assert "timed out" in body["message"]


def test_missing_claude_is_reported_as_failed(mod: ModuleType, app: FakeApp, tmp_path: Path) -> None:
    job(app)
    code = mod.main(["--base-url", app.url, "--claude", str(tmp_path / "nope"), "--once"])
    assert code == 0
    assert json.loads(posts(app)[0].body)["status"] == "failed"


# ---------------------------------------------------------------- the app's answers


def test_bad_token_exits_3(
    mod: ModuleType, app: FakeApp, claude: FakeClaude, capsys: pytest.CaptureFixture[str]
) -> None:
    app.state.jobs_status = 401
    assert run(mod, app, claude, "--once") == 3
    assert TOKEN not in capsys.readouterr().err


def test_report_refused_exits_1(mod: ModuleType, app: FakeApp, claude: FakeClaude) -> None:
    app.state.report_status = 409
    job(app)
    assert run(mod, app, claude, "--once") == 1


def test_job_naming_another_host_is_refused(mod: ModuleType, app: FakeApp, claude: FakeClaude) -> None:
    job(app, callback_url=f"https://evil.example.com/api/agent/runs/{RUN_ID}/result")
    assert run(mod, app, claude, "--once") == 1
    assert not claude.called
    assert posts(app) == []


@pytest.mark.parametrize(
    "change",
    [{"winnowbox_job": 2}, {"run_id": "../x"}, {"kind": "shell"}, {"nonce": ""}],
)
def test_malformed_job_is_not_run(mod: ModuleType, app: FakeApp, claude: FakeClaude, change: dict[str, Any]) -> None:
    job(app, **change)
    assert run(mod, app, claude, "--once") == 1
    assert not claude.called


def test_redirect_is_not_followed(mod: ModuleType, app: FakeApp, claude: FakeClaude) -> None:
    with FakeApp() as other:
        app.state.redirect_to = f"{other.url}/steal"
        assert run(mod, app, claude, "--once") == 1
        assert other.state.seen == []  # the token never went there


def test_unreachable_app_exits_1(mod: ModuleType, claude: FakeClaude) -> None:
    assert mod.main(["--base-url", "http://127.0.0.1:9", "--claude", str(claude.path), "--once"]) == 1


# ---------------------------------------------------------------- dry run


def test_dry_run_makes_no_request_and_starts_nothing(
    mod: ModuleType, app: FakeApp, claude: FakeClaude, capsys: pytest.CaptureFixture[str]
) -> None:
    job(app)
    assert run(mod, app, claude, "--dry-run") == 0
    assert app.state.seen == []
    assert len(app.state.jobs) == 1  # still queued
    assert not claude.called
    shown = capsys.readouterr().out
    assert "Dry run" in shown
    assert "jobs/next" in shown
    assert TOKEN not in shown
    assert SECRET_TEXT not in shown
    assert "ALLOWED HOST" not in shown  # the prompt itself is summarised, not printed


# ---------------------------------------------------------------- address and token rules


@pytest.mark.parametrize(
    "url",
    [
        "http://app.example.com",
        "ftp://app.example.com",
        "app.example.com",
        "https://user:pw@app.example.com",
        "https://app.example.com/some/path",
        "https://app.example.com?x=1",
        "",
    ],
)
def test_bad_addresses_are_refused(mod: ModuleType, url: str) -> None:
    with pytest.raises(mod.RunnerError) as info:
        mod.normalize_base_url(url)
    assert info.value.code == 2


@pytest.mark.parametrize(
    ("url", "expected"),
    [
        ("https://App.Example.com/", "https://app.example.com"),
        ("http://localhost:8080", "http://localhost:8080"),
        ("http://127.0.0.1:1", "http://127.0.0.1:1"),
        ("http://[::1]:8000", "http://[::1]:8000"),
    ],
)
def test_good_addresses(mod: ModuleType, url: str, expected: str) -> None:
    assert mod.normalize_base_url(url) == expected


def test_missing_address_exits_2(mod: ModuleType) -> None:
    assert mod.main([]) == 2


def test_no_token_exits_2(
    mod: ModuleType, app: FakeApp, claude: FakeClaude, monkeypatch: pytest.MonkeyPatch, fakes: Fakes
) -> None:
    monkeypatch.delenv("WINNOWBOX_AGENT_TOKEN")
    monkeypatch.setattr(mod.sys, "platform", "linux")
    assert run(mod, app, claude, "--once") == 2


def test_token_from_keychain_never_in_an_argument(
    mod: ModuleType, fakes: Fakes, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.delenv("WINNOWBOX_AGENT_TOKEN")
    fakes.put_keychain("winnowbox-agent-token", TOKEN)
    assert mod.get_token({}, platform="darwin") == TOKEN
    calls = (fakes.state / "calls.jsonl").read_text()
    assert "find-generic-password" in calls
    assert TOKEN not in calls


def test_token_from_environment_wins(mod: ModuleType) -> None:
    assert mod.get_token({"WINNOWBOX_AGENT_TOKEN": " abc "}, platform="darwin") == "abc"


def test_prompt_is_the_one_in_the_docs(mod: ModuleType) -> None:
    prompt = mod.load_prompt(ROOT / "docs/runner/ROUTINE_PROMPT.md", "https://app.example.com")
    assert "ALLOWED HOST: app.example.com" in prompt
    assert "LOCAL RUN" in prompt


def test_prompt_file_without_one_placeholder_is_refused(mod: ModuleType, tmp_path: Path) -> None:
    bad = tmp_path / "p.md"
    bad.write_text("<!-- PROMPT START -->\n~~~~text\nno placeholder\n~~~~\n<!-- PROMPT END -->\n")
    with pytest.raises(mod.RunnerError):
        mod.load_prompt(bad, "https://app.example.com")
