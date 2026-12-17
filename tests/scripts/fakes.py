"""Stand-ins for `gcloud`, `security` and `curl` for the script tests. Nothing here touches Google, the Keychain or the network.

``install(tmp_path)`` writes small Python programs named ``gcloud``, ``security`` and ``curl`` into a folder that the
test puts first on ``PATH``. They keep their state in JSON files under ``FAKE_STATE`` and log every call's arguments
(and the size, not the text, of standard input) so tests can check that no secret was ever an argument.
"""

from __future__ import annotations

import json
import os
import stat
import sys
from dataclasses import dataclass
from pathlib import Path
from typing import Any

PROJECT = "test-project"

GCLOUD = r"""#!{python}
import json, os, sys
state = os.environ["FAKE_STATE"]
args = sys.argv[1:]
stdin = None if sys.stdin.isatty() else sys.stdin.read()
with open(os.path.join(state, "calls.jsonl"), "a") as log:
    log.write(json.dumps({{"tool": "gcloud", "args": args, "stdin_chars": None if stdin is None else len(stdin)}}) + "\n")

def load():
    try:
        return json.load(open(os.path.join(state, "secrets.json")))
    except FileNotFoundError:
        return {{}}

def save(data):
    json.dump(data, open(os.path.join(state, "secrets.json"), "w"))

def flag(name):
    return args[args.index(name) + 1]

def fail(text="boom"):
    sys.stderr.write("ERROR: (gcloud) " + text + "\n")
    sys.exit(1)

def marker(name):
    return os.path.exists(os.path.join(state, name))

if args[:2] == ["secrets", "versions"]:
    verb = args[2]
    if marker("fail_" + verb):
        fail("simulated failure of " + verb)
    data = load()
    if verb == "list":
        name = args[3]
        out = [{{"name": "projects/p/secrets/%s/versions/%d" % (name, v["n"]), "state": v["state"]}} for v in data.get(name, [])]
        print(json.dumps(out))
    elif verb == "add":
        name = args[3]
        versions = data.setdefault(name, [])
        n = max([v["n"] for v in versions], default=0) + 1
        versions.append({{"n": n, "state": "ENABLED", "data": stdin}})
        save(data)
        print("projects/p/secrets/%s/versions/%d" % (name, n))
    elif verb == "access":
        name = flag("--secret")
        n = args[3]
        versions = data.get(name, [])
        found = [v for v in versions if v["state"] == "ENABLED" and (n == "latest" or v["n"] == int(n))]
        if not found:
            fail("version not found or not enabled")
        found = found[-1]
        if marker("corrupt") and found["n"] >= 2:
            sys.stdout.write('{{"garbled": true}}')
        else:
            sys.stdout.write(found["data"])
    elif verb in ("disable", "destroy"):
        name = flag("--secret")
        for v in data.get(name, []):
            if v["n"] == int(args[3]):
                v["state"] = "DISABLED" if verb == "disable" else "DESTROYED"
                v["data"] = None if verb == "destroy" else v["data"]
        save(data)
    else:
        fail("unknown versions command")
    sys.exit(0)

if args[:2] == ["run", "deploy"]:
    sys.exit(0)
if args[:3] == ["run", "services", "describe"]:
    print(open(os.path.join(state, "service_url")).read().strip())
    sys.exit(0)
if args[:3] == ["run", "services", "update"]:
    sys.exit(0)
fail("unexpected command " + " ".join(args[:3]))
"""

SECURITY = r"""#!{python}
import json, os, shlex, sys
state = os.environ["FAKE_STATE"]
args = sys.argv[1:]
stdin = None if sys.stdin.isatty() else sys.stdin.read()
with open(os.path.join(state, "calls.jsonl"), "a") as log:
    log.write(json.dumps({{"tool": "security", "args": args, "stdin_chars": None if stdin is None else len(stdin)}}) + "\n")
path = os.path.join(state, "keychain.json")
try:
    items = json.load(open(path))
except FileNotFoundError:
    items = {{}}

def service_of(words):
    return words[words.index("-s") + 1]

if args[:1] == ["find-generic-password"]:
    service = service_of(args)
    if service in items and "-w" in args:
        print(items[service])
        sys.exit(0)
    sys.exit(44)
if args[:1] == ["delete-generic-password"]:
    items.pop(service_of(args), None)
    json.dump(items, open(path, "w"))
    sys.exit(0)
if args == ["-i"]:
    for line in (stdin or "").splitlines():
        words = shlex.split(line)
        if words[:1] == ["add-generic-password"]:
            items[service_of(words)] = words[words.index("-w") + 1]
    json.dump(items, open(path, "w"))
    sys.exit(0)
sys.exit(2)
"""

CURL = r"""#!{python}
import json, os, sys
state = os.environ["FAKE_STATE"]
args = sys.argv[1:]
url = args[-1]
with open(os.path.join(state, "calls.jsonl"), "a") as log:
    log.write(json.dumps({{"tool": "curl", "args": args, "stdin_chars": None}}) + "\n")
route = "/" + url.split("/", 3)[3] if url.count("/") >= 3 else "/"
codes = json.load(open(os.path.join(state, "curl_codes.json")))
if "--write-out" in args:
    sys.stdout.write(str(codes.get(route, 401 if route == "/api/inbox" else 200)))
else:
    sys.stdout.write(codes.get("body", '<html><div id="root"></div></html>'))
"""


@dataclass
class Fakes:
    """The fake tools' folder and state. ``env`` is what to run a script with."""

    root: Path
    state: Path

    @property
    def env(self) -> dict[str, str]:
        return {**os.environ, "PATH": f"{self.root}{os.pathsep}{os.environ['PATH']}", "FAKE_STATE": str(self.state)}

    def calls(self, tool: str | None = None) -> list[list[str]]:
        """Argument lists of every call, in order, optionally only for one tool."""
        path = self.state / "calls.jsonl"
        if not path.exists():
            return []
        rows = [json.loads(line) for line in path.read_text().splitlines()]
        return [row["args"] for row in rows if tool is None or row["tool"] == tool]

    def all_argv_text(self) -> str:
        return "\n".join(" ".join(args) for args in self.calls())

    # secrets
    def secret_versions(self, name: str) -> list[dict[str, Any]]:
        path = self.state / "secrets.json"
        return list(json.loads(path.read_text()).get(name, [])) if path.exists() else []

    def put_secret(self, name: str, value: dict[str, Any] | str) -> None:
        data = json.loads((self.state / "secrets.json").read_text()) if (self.state / "secrets.json").exists() else {}
        text = value if isinstance(value, str) else json.dumps(value)
        versions = data.setdefault(name, [])
        versions.append({"n": max([v["n"] for v in versions], default=0) + 1, "state": "ENABLED", "data": text})
        (self.state / "secrets.json").write_text(json.dumps(data))

    def live(self, name: str) -> dict[str, Any]:
        """The newest enabled version's JSON."""
        enabled = [v for v in self.secret_versions(name) if v["state"] == "ENABLED"]
        value: dict[str, Any] = json.loads(enabled[-1]["data"])
        return value

    def states(self, name: str) -> list[str]:
        return [v["state"] for v in self.secret_versions(name)]

    # keychain
    @property
    def keychain(self) -> dict[str, str]:
        path = self.state / "keychain.json"
        return dict(json.loads(path.read_text())) if path.exists() else {}

    def put_keychain(self, service: str, value: str) -> None:
        items = self.keychain
        items[service] = value
        (self.state / "keychain.json").write_text(json.dumps(items))

    def mark(self, name: str) -> None:
        (self.state / name).write_text("")

    def set_curl_codes(self, codes: dict[str, Any]) -> None:
        (self.state / "curl_codes.json").write_text(json.dumps(codes))

    def set_service_url(self, url: str) -> None:
        (self.state / "service_url").write_text(url)


def install(tmp_path: Path) -> Fakes:
    root = tmp_path / "fakebin"
    state = tmp_path / "fakestate"
    root.mkdir()
    state.mkdir()
    for name, source in (("gcloud", GCLOUD), ("security", SECURITY), ("curl", CURL)):
        target = root / name
        target.write_text(source.format(python=sys.executable))
        target.chmod(target.stat().st_mode | stat.S_IXUSR | stat.S_IXGRP | stat.S_IXOTH)
    fakes = Fakes(root, state)
    fakes.set_curl_codes({})
    return fakes
