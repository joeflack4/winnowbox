"""Safe updates of one Secret Manager secret through the `gcloud` command line (used by set_secrets.py and
gmail_connect.py).

Rules this module keeps:

* A value goes to gcloud only through standard input (`--data-file=-`), never as an argument, a file or output.
* A new version is read back and compared before anything older is touched.
* Older versions are disabled, then destroyed, only after that check passes (destroyed ones leave the free
  allowance of six active versions). If the check fails, the new version is disabled and the old one stays live.
* Error messages carry gcloud's first error line, never a value.
"""

from __future__ import annotations

import contextlib
import json
import subprocess
from collections.abc import Mapping
from typing import Any


class SecretError(RuntimeError):
    """Something went wrong talking to Secret Manager. The message never holds a secret value."""


def gcloud(args: list[str], *, stdin: str | None = None) -> str:
    """Run `gcloud` with the given arguments; return its standard output. Raises SecretError on failure."""
    try:
        done = subprocess.run(["gcloud", *args], input=stdin, capture_output=True, text=True, check=False)
    except FileNotFoundError as exc:
        raise SecretError("gcloud is not installed or not on the PATH.") from exc
    if done.returncode != 0:
        lines = [line for line in done.stderr.strip().splitlines() if line.strip()]
        raise SecretError(f"gcloud {' '.join(args[:3])} failed: {lines[-1] if lines else 'no message'}")
    return done.stdout


def _versions(project: str, secret: str) -> list[tuple[int, str]]:
    """(number, state) of every version that is not destroyed, oldest first."""
    out = gcloud(["secrets", "versions", "list", secret, "--project", project, "--format", "json"])
    found: list[tuple[int, str]] = []
    for item in json.loads(out or "[]"):
        state = str(item.get("state", "")).upper()
        if state in ("ENABLED", "DISABLED"):
            found.append((int(str(item["name"]).rsplit("/", 1)[-1]), state))
    return sorted(found)


def _access(project: str, secret: str, version: int) -> str:
    return gcloud(["secrets", "versions", "access", str(version), "--secret", secret, "--project", project])


def read_current(project: str, secret: str) -> dict[str, Any]:
    """The newest enabled version as a JSON object, or {} if the secret has none (or holds an empty object)."""
    enabled = [number for number, state in _versions(project, secret) if state == "ENABLED"]
    if not enabled:
        return {}
    text = _access(project, secret, enabled[-1]).strip()
    if not text:
        return {}
    try:
        value = json.loads(text)
    except json.JSONDecodeError as exc:
        raise SecretError(f"{secret} does not hold JSON. Fix it by hand; nothing was changed.") from exc
    if not isinstance(value, dict):
        raise SecretError(f"{secret} does not hold a JSON object. Nothing was changed.")
    return value


def write_secret(
    project: str,
    secret: str,
    updates: Mapping[str, Any],
    *,
    replace: bool = False,
    keep_old: bool = False,
) -> list[str]:
    """Store `updates` in `secret`: merged into the current fields (so others are kept), or alone if `replace`.

    Adds the new version, reads it back and checks it, then disables and (unless `keep_old`) destroys the older
    versions. Returns the names of the fields the new version holds. Raises SecretError; the old version stays live
    on any failure before the check passes.
    """
    current: dict[str, Any] = {} if replace else read_current(project, secret)
    merged = {**current, **updates}
    before = _versions(project, secret)
    payload = json.dumps(merged, sort_keys=True, separators=(",", ":"))
    out = gcloud(
        ["secrets", "versions", "add", secret, "--project", project, "--data-file=-", "--format", "value(name)"],
        stdin=payload,
    )
    try:
        new_version = int(out.strip().rsplit("/", 1)[-1])
    except ValueError as exc:
        raise SecretError(f"Could not tell which version of {secret} was created. Check it by hand.") from exc
    try:
        confirmed = json.loads(_access(project, secret, new_version)) == merged
    except (SecretError, json.JSONDecodeError):
        confirmed = False
    if not confirmed:
        with contextlib.suppress(SecretError):
            gcloud(["secrets", "versions", "disable", str(new_version), "--secret", secret, "--project", project])
        raise SecretError(f"The new version of {secret} could not be confirmed. It was disabled; the old one is live.")
    for number, state in before:
        if number >= new_version:
            continue
        base = ["--secret", secret, "--project", project]
        if state == "ENABLED":
            gcloud(["secrets", "versions", "disable", str(number), *base])
        if not keep_old:
            gcloud(["secrets", "versions", "destroy", str(number), *base, "--quiet"])
    return sorted(merged)


def ensure_secret(project: str, secret: str) -> bool:
    """Give a secret that has no enabled version a first one, `{}`. Returns True if it added it."""
    if any(state == "ENABLED" for _, state in _versions(project, secret)):
        return False
    gcloud(["secrets", "versions", "add", secret, "--project", project, "--data-file=-"], stdin="{}")
    return True
