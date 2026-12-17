#!/usr/bin/env python3
"""The local runner: the fallback that runs Winnowbox jobs on your own Mac or PC (guide sections 4.3, 14.2).

With `RUNNER_MODE=local` the app leaves skill jobs queued. This script asks the app for one job
(`GET /api/agent/jobs/next`), runs `claude -p` with the prompt from `docs/runner/ROUTINE_PROMPT.md`
and the job on standard input, then posts the result (`POST /api/agent/runs/{id}/result`).

    python3 scripts/local_runner.py --base-url https://your-app.example.com            # loop
    python3 scripts/local_runner.py --base-url https://your-app.example.com --once     # one job
    python3 scripts/local_runner.py --base-url https://your-app.example.com --dry-run  # show, change nothing

Rules this script keeps:

* Standard library only.
* The agent token comes from the environment variable WINNOWBOX_AGENT_TOKEN or the macOS Keychain item
  `winnowbox-agent-token`. It is sent only in an Authorization header to the app. It is never an argument,
  never printed, and never passed on to `claude`.
* The address must be https (http only for localhost). Redirects are never followed.
* The job (it may hold email text) goes to `claude` through standard input, never as an argument. Nothing the
  job or `claude` says is printed or logged; only run IDs, statuses and counts.
* `claude` runs in an empty folder with the fewest tools that can work: Skill, Read and read-only Gmail tools,
  no shell, no file writes, no web, no sending. `--permission-mode dontAsk` denies the rest.
* The session has no network and no token here. It prints the report as its last line; this script checks it
  and posts it to the app host it was started with, never to a host named in the job.
* `--dry-run` makes no request and starts nothing.

Exit codes: 0 done (or no job), 1 a job failed or the app could not be reached, 2 bad usage or setup,
3 the app refused the token.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
import re
import subprocess
import sys
import tempfile
import time
import urllib.error
import urllib.request
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import Any, NamedTuple
from urllib.parse import urlsplit

ROOT = Path(__file__).resolve().parent.parent
PROMPT_FILE = ROOT / "docs" / "runner" / "ROUTINE_PROMPT.md"
KEYCHAIN_ITEM = "winnowbox-agent-token"
TOKEN_ENV = "WINNOWBOX_AGENT_TOKEN"  # noqa: S105  (a variable name, not a secret)
URL_ENV = "WINNOWBOX_URL"
LOCAL_MARKER = "WINNOWBOX LOCAL RUN"
HOST_PLACEHOLDER = "<APP_HOST>"
LOCALHOSTS = frozenset({"localhost", "127.0.0.1", "::1"})
HTTP_TIMEOUT = 30.0
MAX_OUTPUT_CHARS = 1_000_000
MAX_JOB_CHARS = 200_000
STATUSES = frozenset({"completed", "failed", "needs_input", "skill_not_found"})
REPORT_KEYS = frozenset({"status", "result", "question", "postings", "message"})
RUN_ID = re.compile(r"^[A-Za-z0-9_\-]{1,64}$")
KINDS = frozenset({"skill", "list_skills", "propose_skill_update"})

#: Built-in tools the local session may use, and the read-only Gmail connector tools. The connector tool names
#: are the usual ones for the claude.ai Gmail connector; change them with --allow-tool if yours differ.
DEFAULT_TOOLS: tuple[str, ...] = (
    "Skill",
    "Read",
    "mcp__claude_ai_Gmail__get_thread",
    "mcp__claude_ai_Gmail__get_message",
    "mcp__claude_ai_Gmail__list_labels",
)
#: Always denied unless the owner allows one by name.
DENIED_TOOLS: tuple[str, ...] = (
    "Bash",
    "Write",
    "Edit",
    "NotebookEdit",
    "WebFetch",
    "WebSearch",
    "mcp__claude_ai_Gmail__send_message",
    "mcp__claude_ai_Gmail__reply",
    "mcp__claude_ai_Gmail__forward",
    "mcp__claude_ai_Gmail__trash_thread",
    "mcp__claude_ai_Gmail__trash_message",
    "mcp__claude_ai_Gmail__delete_label",
    "mcp__claude_ai_Gmail__delete_draft",
    "mcp__claude_ai_Gmail__unlabel_thread",
    "mcp__claude_ai_Gmail__unlabel_message",
    "mcp__claude_ai_Gmail__update_message_labels",
)


class RunnerError(Exception):
    """A problem to report to the owner. The message never holds a token or email text."""

    def __init__(self, message: str, code: int = 1) -> None:
        super().__init__(message)
        self.code = code


# ---------------------------------------------------------------- settings


def normalize_base_url(url: str) -> str:
    """The app's address as ``scheme://host[:port]``. https only; http only for localhost, 127.0.0.1 and ::1.

    No user name, path, query or fragment is accepted."""
    try:
        parts = urlsplit(url.strip())
        _ = parts.port
    except ValueError:
        raise RunnerError("The app address is not a valid URL.", 2) from None
    host = (parts.hostname or "").lower()
    if not host:
        raise RunnerError("The app address needs a host name, for example https://winnowbox.example.com.", 2)
    if parts.scheme == "http" and host in LOCALHOSTS:
        pass
    elif parts.scheme != "https":
        raise RunnerError("The app address must start with https:// (http:// only for localhost).", 2)
    if parts.username or parts.password or parts.query or parts.fragment or parts.path not in ("", "/"):
        raise RunnerError("Give the app address as just scheme and host, for example https://winnowbox.example.com.", 2)
    return f"{parts.scheme}://{parts.netloc.lower()}"


def load_prompt(path: Path, base_url: str) -> str:
    """The text between the ``~~~~`` lines inside the PROMPT START/END comments of ROUTINE_PROMPT.md, with the
    host placeholder filled in."""
    try:
        text = path.read_text(encoding="utf-8")
    except OSError:
        raise RunnerError(f"Cannot read the prompt file {path.name}.", 2) from None
    match = re.search(r"<!-- PROMPT START -->\s*~~~~[a-z]*\n(.*?)\n~~~~\s*<!-- PROMPT END -->", text, re.DOTALL)
    if match is None:
        raise RunnerError(f"{path.name} has no prompt block.", 2)
    prompt = match.group(1)
    if prompt.count(HOST_PLACEHOLDER) != 1:
        raise RunnerError(f"{path.name} must hold {HOST_PLACEHOLDER} exactly once.", 2)
    return prompt.replace(HOST_PLACEHOLDER, urlsplit(base_url).netloc)


def get_token(env: Mapping[str, str], *, platform: str = sys.platform) -> str:
    """The agent token from the environment, else the macOS Keychain. Never an argument of this program."""
    token = env.get(TOKEN_ENV, "").strip()
    if token:
        return token
    if platform == "darwin":
        try:
            done = subprocess.run(
                ["security", "find-generic-password", "-s", KEYCHAIN_ITEM, "-w"],
                capture_output=True,
                text=True,
                check=False,
                timeout=30,
            )
        except (OSError, subprocess.TimeoutExpired):
            done = None
        if done is not None and done.returncode == 0 and done.stdout.strip():
            return done.stdout.strip()
    raise RunnerError(
        f"No agent token. Set {TOKEN_ENV}, or on a Mac keep it in the Keychain item {KEYCHAIN_ITEM} "
        "(scripts/set_secrets.py does that).",
        2,
    )


class Settings(NamedTuple):
    """What one run of the loop needs."""

    base_url: str
    prompt: str
    claude: str
    timeout: float
    extra_tools: tuple[str, ...] = ()
    max_turns: int = 40


def claude_tools(extra: Sequence[str]) -> tuple[list[str], list[str], list[str]]:
    """(built-in tools for --tools, all allowed tools, denied tools), least privilege plus what the owner added."""
    allowed = list(dict.fromkeys([*DEFAULT_TOOLS, *extra]))
    builtin = [t for t in allowed if not t.startswith("mcp__")]
    denied = [t for t in DENIED_TOOLS if t not in allowed]
    return builtin, allowed, denied


def claude_argv(settings: Settings) -> list[str]:
    """The command line. The prompt is public text; the job is never here (it goes on standard input)."""
    builtin, allowed, denied = claude_tools(settings.extra_tools)
    return [
        settings.claude,
        "-p",
        settings.prompt,
        "--tools",
        ",".join(builtin),
        "--allowedTools",
        ",".join(allowed),
        "--disallowedTools",
        ",".join(denied),
        "--permission-mode",
        "dontAsk",
        "--max-turns",
        str(settings.max_turns),
        "--no-session-persistence",
        "--output-format",
        "text",
    ]


# ---------------------------------------------------------------- talking to the app


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    """A redirect would carry the Authorization header to another host. Refuse them all."""

    def redirect_request(self, *args: Any, **kwargs: Any) -> None:
        return None


def http(method: str, url: str, token: str, body: bytes | None = None) -> tuple[int, bytes]:
    """One request with the bearer token. Returns (status, body). Raises RunnerError if the host cannot be reached."""
    request = urllib.request.Request(url, data=body, method=method)  # noqa: S310  (scheme checked by normalize_base_url)
    request.add_header("Authorization", f"Bearer {token}")
    request.add_header("Accept", "application/json")
    if body is not None:
        request.add_header("Content-Type", "application/json")
    opener = urllib.request.build_opener(_NoRedirect)
    try:
        with opener.open(request, timeout=HTTP_TIMEOUT) as response:
            return int(response.status), response.read(MAX_JOB_CHARS * 4)
    except urllib.error.HTTPError as error:
        return int(error.code), error.read(4096)
    except (urllib.error.URLError, OSError, TimeoutError):
        raise RunnerError("Could not reach the app.") from None


def fetch_job(base_url: str, token: str) -> dict[str, Any] | None:
    """The next queued job spec, or None when there is none. This marks that run as running on the server."""
    status, body = http("GET", f"{base_url}/api/agent/jobs/next", token)
    if status == 204:
        return None
    if status == 401:
        raise RunnerError("The app refused the agent token.", 3)
    if status != 200:
        raise RunnerError(f"The app answered {status} to the job request.")
    try:
        job = json.loads(body)
    except ValueError:
        raise RunnerError("The job was not valid JSON.") from None
    return validate_job(job, base_url)


def validate_job(job: Any, base_url: str) -> dict[str, Any]:
    """Check what the session will be given. The callback host must be the app host this script was started with."""
    if not isinstance(job, dict) or job.get("winnowbox_job") != 1:
        raise RunnerError("The job is not a Winnowbox job spec.")
    run_id = job.get("run_id")
    if not isinstance(run_id, str) or not RUN_ID.match(run_id):
        raise RunnerError("The job has no usable run ID.")
    if job.get("kind") not in KINDS or not isinstance(job.get("nonce"), str) or not job["nonce"]:
        raise RunnerError(f"The job for {run_id} is malformed.")
    callback = job.get("callback_url")
    if not isinstance(callback, str) or urlsplit(callback).netloc.lower() != urlsplit(base_url).netloc:
        raise RunnerError(f"The job for {run_id} names another host to report to. Refused.")
    return job


def build_report(output: str, nonce: str) -> dict[str, Any]:
    """The body to post, from the last non-empty line of the session's output. Falls back to a plain failure.

    Only the known keys are kept; the server checks the rest. Nothing from the output is printed."""
    lines = [line for line in output[-MAX_OUTPUT_CHARS:].splitlines() if line.strip()]
    report: Any = None
    if lines:
        try:
            report = json.loads(lines[-1])
        except ValueError:
            report = None
    if not isinstance(report, dict) or report.get("status") not in STATUSES:
        return failure_report(nonce, "The session did not give a usable report")
    body = {k: v for k, v in report.items() if k in REPORT_KEYS}
    body["nonce"] = nonce
    return body


def failure_report(nonce: str, message: str) -> dict[str, Any]:
    return {"nonce": nonce, "status": "failed", "message": message}


def post_report(base_url: str, token: str, run_id: str, body: dict[str, Any]) -> int:
    """POST the report to the app host chosen at start. Returns the HTTP status."""
    payload = json.dumps(body, separators=(",", ":")).encode("utf-8")
    status, _ = http("POST", f"{base_url}/api/agent/runs/{run_id}/result", token, payload)
    return status


# ---------------------------------------------------------------- running claude


def run_claude(settings: Settings, job: dict[str, Any], nonce: str) -> dict[str, Any]:
    """Run one session and return the body to post. A timeout, a missing program or a failure gives a failed body."""
    stdin = f"{LOCAL_MARKER}\n{json.dumps(job, ensure_ascii=False)}\n"
    env = {k: v for k, v in os.environ.items() if k != TOKEN_ENV}
    try:
        with tempfile.TemporaryDirectory(prefix="winnowbox-local-") as workdir:
            done = subprocess.run(
                claude_argv(settings),
                input=stdin,
                capture_output=True,
                text=True,
                check=False,
                timeout=settings.timeout,
                cwd=workdir,
                env=env,
            )
    except subprocess.TimeoutExpired:
        return failure_report(nonce, "The local session timed out")
    except OSError:
        return failure_report(nonce, "Could not start claude on this computer")
    if done.returncode != 0:
        return failure_report(nonce, "The local session ended with an error")
    return build_report(done.stdout, nonce)


def process_one(settings: Settings, token: str) -> str | None:
    """Fetch, run and report one job. Returns a one-line summary, or None when the queue was empty."""
    job = fetch_job(settings.base_url, token)
    if job is None:
        return None
    run_id = str(job["run_id"])
    nonce = str(job["nonce"])
    body = run_claude(settings, job, nonce)
    status = post_report(settings.base_url, token, run_id, body)
    if status != 204:
        raise RunnerError(f"{run_id}: the app answered {status} to the report.")
    return f"{run_id}: reported {body['status']}"


# ---------------------------------------------------------------- command line


def dry_run(settings: Settings, token_source: str) -> None:
    """Say what a real run would do. No request is made, nothing is started, no email text exists to show."""
    argv = claude_argv(settings)
    digest = hashlib.sha256(settings.prompt.encode("utf-8")).hexdigest()[:12]
    shown = [
        f"<prompt: {len(settings.prompt)} characters, sha256 {digest}>" if a == settings.prompt else a for a in argv
    ]
    print("Dry run: nothing is fetched, started or posted.")
    print(f"App: {settings.base_url}")
    print(f"Would ask:   GET {settings.base_url}/api/agent/jobs/next")
    print("Would run:   " + " ".join(shown))
    print(
        f"Job goes to claude on standard input, after the line {LOCAL_MARKER!r}. Time limit: {settings.timeout:.0f}s."
    )
    print(f"Would post:  POST {settings.base_url}/api/agent/runs/<run id>/result  (the last line the session prints)")
    print(f"Agent token: found ({token_source}); it is only sent to the app, never to claude.")


def parse_args(argv: Sequence[str] | None) -> argparse.Namespace:
    parser = argparse.ArgumentParser(description="Run queued Winnowbox jobs with claude -p on this computer.")
    parser.add_argument("--base-url", default=os.environ.get(URL_ENV, ""), help=f"the app's address (or set {URL_ENV})")
    parser.add_argument("--once", action="store_true", help="handle at most one job, then exit")
    parser.add_argument("--dry-run", action="store_true", help="show what would happen; make no request")
    parser.add_argument(
        "--timeout", type=float, default=900.0, help="seconds one claude session may take (default 900)"
    )
    parser.add_argument("--interval", type=float, default=30.0, help="seconds between checks when idle (default 30)")
    parser.add_argument("--claude", default="claude", help="the claude program (default: claude on PATH)")
    parser.add_argument(
        "--prompt-file", type=Path, default=PROMPT_FILE, help="the prompt file (default: ROUTINE_PROMPT.md)"
    )
    parser.add_argument(
        "--allow-tool", action="append", default=[], metavar="TOOL", help="also let claude use this tool (repeatable)"
    )
    return parser.parse_args(argv)


def main(argv: Sequence[str] | None = None) -> int:
    args = parse_args(argv)
    try:
        if not args.base_url:
            raise RunnerError(f"Give the app's address with --base-url or {URL_ENV}.", 2)
        if args.timeout <= 0 or args.interval <= 0:
            raise RunnerError("--timeout and --interval must be positive.", 2)
        base_url = normalize_base_url(args.base_url)
        settings = Settings(
            base_url=base_url,
            prompt=load_prompt(args.prompt_file, base_url),
            claude=args.claude,
            timeout=args.timeout,
            extra_tools=tuple(args.allow_tool),
        )
        token = get_token(os.environ)
        if args.dry_run:
            dry_run(settings, "environment" if os.environ.get(TOKEN_ENV, "").strip() else "Keychain")
            return 0
        while True:
            summary = process_one(settings, token)
            if summary is not None:
                print(summary, flush=True)
            if args.once:
                if summary is None:
                    print("No job waiting.")
                return 0
            if summary is None:
                time.sleep(args.interval)
    except RunnerError as error:
        print(f"local_runner: {error}", file=sys.stderr)
        return error.code
    except KeyboardInterrupt:
        return 0


if __name__ == "__main__":
    sys.exit(main())
