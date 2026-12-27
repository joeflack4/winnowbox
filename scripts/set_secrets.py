#!/usr/bin/env python3
"""Put Winnowbox's secrets into Google Secret Manager. Run it on the Mac that will keep the password, signed in to
gcloud, from the project's virtualenv (it imports the app's own password hashing):

  .venv/bin/python scripts/set_secrets.py --project YOUR_PROJECT              # first time; safe to repeat
  .venv/bin/python scripts/set_secrets.py --project YOUR_PROJECT --new-password
  .venv/bin/python scripts/set_secrets.py --project YOUR_PROJECT --claude     # the Claude routine's fire URL and token
  .venv/bin/python scripts/set_secrets.py --project YOUR_PROJECT --google     # the "Sign in with Google" client
  .venv/bin/python scripts/set_secrets.py --project YOUR_PROJECT --gmail-connect  # the "Connect your Gmail" client
  .venv/bin/python scripts/set_secrets.py --project YOUR_PROJECT --turnstile  # the bot check on sign-up (Cloudflare)

What it does:
* Makes a login password and an agent token (random, 24 and 32 bytes) and keeps both in the Mac's Keychain, as
  `winnowbox-password` and `winnowbox-agent-token`. Google gets only their hashes, in the secret `winnowbox-core`.
* Reads the database connection string from the Keychain item `winnowbox-neon-url`, or asks for it (hidden).
* Changes only the fields it owns and keeps the others (for example the session key). Older secret versions are
  disabled, then destroyed, but only after the new one has been read back and checked.

Values reach gcloud through standard input and reach the Keychain through `security -i` standard input. Nothing
secret is ever an argument (those show in the process list), a file, or output. Only field names are printed.
"""

from __future__ import annotations

import argparse
import getpass
import hmac
import importlib
import re
import secrets
import subprocess
import sys
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parent))  # secret_store
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))  # app

from secret_store import SecretError, ensure_secret, read_current, write_secret

MAC = sys.platform == "darwin"
CORE = "winnowbox-core"
GMAIL = "winnowbox-gmail"
CLAUDE = "winnowbox-claude"
GOOGLE = "winnowbox-google"
GMAIL_CONNECT = "winnowbox-gmail-connect"
TURNSTILE = "winnowbox-turnstile"
TURNSTILE_KEY = re.compile(r"^[A-Za-z0-9_-]{16,100}$")
GOOGLE_CLIENT_ID = re.compile(r"^[0-9]+-[a-z0-9]+\.apps\.googleusercontent\.com$")
KEYCHAIN_PASSWORD = "winnowbox-password"  # noqa: S105
KEYCHAIN_AGENT = "winnowbox-agent-token"
KEYCHAIN_NEON = "winnowbox-neon-url"
SAFE_VALUE = re.compile(r"^[A-Za-z0-9_-]{16,200}$")  # what token_urlsafe makes; safe to put in a quoted command line


def _auth() -> Any:
    return importlib.import_module("app.core.auth")  # late: it needs the project's virtualenv


def hash_agent_token(token: str) -> str:
    """The agent token's stored form (a hex SHA-256), exactly as app/core/auth.py defines it."""
    return str(_auth().hash_agent_token(token))


def agent_hash_matches(token: str, stored: str) -> bool:
    """True if `stored` is the hash of `token` (constant time)."""
    return hmac.compare_digest(hash_agent_token(token).encode(), stored.encode())


def keychain_read(service: str) -> str | None:
    """The Keychain item's value, or None. The value comes back on standard output; only the item's name is an argument."""
    if not MAC:
        return None
    done = subprocess.run(["security", "find-generic-password", "-s", service, "-w"], capture_output=True, text=True)
    value = done.stdout.strip()
    return value if done.returncode == 0 and value else None


def keychain_save(service: str, value: str) -> None:
    """Save the value in the Keychain without it ever being a command-line argument.

    `security add-generic-password -w VALUE` would show VALUE in the process list. Without a value, `-w` asks on the
    terminal. So the command goes to `security -i` (its interactive mode) on standard input instead; the process list
    only ever shows `security -i`. The value is limited to URL-safe characters, so it can't break the quoting.
    """
    if not SAFE_VALUE.match(value):
        raise SecretError("Refusing to save a value with unexpected characters in the Keychain.")
    command = f'add-generic-password -U -s "{service}" -a "{getpass.getuser()}" -w "{value}"\nquit\n'
    subprocess.run(["security", "-i"], input=command, text=True, capture_output=True)
    if keychain_read(service) != value:
        raise SecretError(f"Could not save {service} in the Keychain.")


def keychain_restore(service: str, previous: str | None) -> None:
    """Undo a save after a later step failed: put the old value back, or remove the item."""
    if previous is not None:
        keychain_save(service, previous)
    else:
        subprocess.run(["security", "delete-generic-password", "-s", service], capture_output=True, text=True)


def _save_tracked(service: str, value: str, saved: list[tuple[str, str | None]]) -> None:
    """Save in the Keychain, remembering the old value so a failure further on can put it back."""
    saved.append((service, keychain_read(service)))
    keychain_save(service, value)


def _ensure(service: str, make: int, stored_hash: str | None, matches: Any, show_once: list[str]) -> tuple[str, bool]:
    """Return (value, is_new). Uses the Keychain item if it still matches the stored hash; otherwise makes a new one."""
    kept = keychain_read(service)
    if kept and stored_hash and matches(kept, stored_hash):
        return kept, False
    if kept and not stored_hash:  # item exists but nothing is stored yet: reuse it
        return kept, True
    value = secrets.token_urlsafe(make)
    if not MAC:
        show_once.append(value)
    return value, True


def _read_database_url() -> str:
    url = keychain_read(KEYCHAIN_NEON) or getpass.getpass("Database connection string (it stays hidden): ").strip()
    if not re.match(r"^postgres(ql)?://\S+$", url):
        raise SecretError("That doesn't look like a Postgres connection string. Nothing was changed.")
    return url


def set_core(project: str, *, new_password: bool, show_once: bool, keep_old: bool) -> None:
    """Create or update winnowbox-core."""
    if not MAC and not show_once:
        raise SecretError(
            "The Keychain is for the Mac. On another system add --show-once, which prints the new password and agent "
            "token one time, for your password manager."
        )
    current = read_current(project, CORE)
    shown: list[str] = []
    updates: dict[str, Any] = {}
    # With separate logins (--db-logins) the owner's address must stay out: the app refuses to start with it.
    if not new_password and "request_database_url" not in current:
        updates["database_url"] = _read_database_url()
    saved: list[tuple[str, str | None]] = []
    try:
        if new_password:
            password = secrets.token_urlsafe(24)
            if MAC:
                _save_tracked(KEYCHAIN_PASSWORD, password, saved)
            else:
                shown.append(password)
            updates["password_hash"] = _auth().hash_password(password)
            updates["session_key"] = secrets.token_urlsafe(48)  # signs every browser out
        else:
            auth = _auth()
            password, new = _ensure(KEYCHAIN_PASSWORD, 24, current.get("password_hash"), auth.verify_password, shown)
            if new:
                if MAC and keychain_read(KEYCHAIN_PASSWORD) != password:
                    _save_tracked(KEYCHAIN_PASSWORD, password, saved)
                updates["password_hash"] = auth.hash_password(password)
            token, new = _ensure(KEYCHAIN_AGENT, 32, current.get("agent_token_hash"), agent_hash_matches, shown)
            if new:
                if MAC and keychain_read(KEYCHAIN_AGENT) != token:
                    _save_tracked(KEYCHAIN_AGENT, token, saved)
                updates["agent_token_hash"] = hash_agent_token(token)
            if "session_key" not in current:
                updates["session_key"] = secrets.token_urlsafe(48)
        if all(current.get(key) == value for key, value in updates.items()):
            print(f"{CORE} is already up to date.")
            return
        fields = write_secret(project, CORE, updates, keep_old=keep_old)
        # Cloud Run refuses a deploy that points at a secret with no version, so the two optional ones start as {}.
        for name in (GMAIL, CLAUDE):
            ensure_secret(project, name)
    except BaseException:
        for service, previous in reversed(saved):
            keychain_restore(service, previous)
        raise
    print(f"Saved {CORE} (fields: {', '.join(fields)}).")
    if MAC:
        print(f"The password and agent token are in the Keychain as {KEYCHAIN_PASSWORD} and {KEYCHAIN_AGENT}.")
    for value in shown:
        print("Shown once, save it in your password manager:", value)


def set_db_logins(project: str, *, keep_old: bool) -> None:
    """Separate database logins: store the request and auth addresses, asked hidden, and take the owner's out."""
    values = {}
    for field, what in (("request_database_url", "request"), ("auth_database_url", "auth")):
        url = getpass.getpass(f"Connection string of the {what} login (hidden): ").strip()
        if not re.match(r"^postgres(ql)?://\S+$", url):
            raise SecretError("That doesn't look like a Postgres connection string. Nothing was changed.")
        values[field] = url
    current = read_current(project, CORE)
    kept = {k: v for k, v in current.items() if k != "database_url"}
    fields = write_secret(project, CORE, {**kept, **values}, replace=True, keep_old=keep_old)
    print(f"Saved {CORE} (fields: {', '.join(fields)}).")


def set_one_login(project: str, *, keep_old: bool) -> None:
    """Go back: the owner's address again, and the two separate ones out."""
    url = _read_database_url()
    current = read_current(project, CORE)
    kept = {k: v for k, v in current.items() if k not in ("request_database_url", "auth_database_url")}
    fields = write_secret(project, CORE, {**kept, "database_url": url}, replace=True, keep_old=keep_old)
    print(f"Saved {CORE} (fields: {', '.join(fields)}).")


def set_claude(project: str, *, keep_old: bool) -> None:
    """Store the routine's fire URL and token, asking with hidden input."""
    from app.runner.routine import is_valid_fire_url

    url = getpass.getpass("Routine fire URL (hidden): ").strip()
    if not is_valid_fire_url(url):
        raise SecretError("That isn't a routine fire URL (https://api.anthropic.com/v1/claude_code/routines/ID/fire).")
    token = getpass.getpass("Routine fire token (hidden): ").strip()
    if not token:
        raise SecretError("No token given. Nothing was changed.")
    fields = write_secret(project, CLAUDE, {"fire_url": url, "fire_token": token}, keep_old=keep_old)
    print(f"Saved {CLAUDE} (fields: {', '.join(fields)}).")


def _ask_client(name: str) -> dict[str, Any]:
    client_id = getpass.getpass(f"{name} client ID (hidden): ").strip()
    if not GOOGLE_CLIENT_ID.match(client_id):
        raise SecretError(
            "That isn't an OAuth client ID (NUMBER-LETTERS.apps.googleusercontent.com). Nothing was changed."
        )
    client_secret = getpass.getpass(f"{name} client secret (hidden): ").strip()
    if not client_secret or any(ch.isspace() for ch in client_secret):
        raise SecretError("No client secret given. Nothing was changed.")
    return {"client_id": client_id, "client_secret": client_secret}


def set_google(project: str, *, keep_old: bool) -> None:
    """Store the "Sign in with Google" client's ID and secret, asking with hidden input."""
    fields = write_secret(project, GOOGLE, _ask_client("Google sign-in"), keep_old=keep_old)
    print(f"Saved {GOOGLE} (fields: {', '.join(fields)}).")


def set_gmail_connect(project: str, *, keep_old: bool) -> None:
    """Store the "Connect your Gmail" client, asking with hidden input. The key that people's tokens are encrypted with
    is made the first time and then kept: with another one, everybody would have to connect again."""
    updates = _ask_client("Gmail connection")
    if "token_key" not in read_current(project, GMAIL_CONNECT):
        updates["token_key"] = secrets.token_urlsafe(32)
    fields = write_secret(project, GMAIL_CONNECT, updates, keep_old=keep_old)
    print(f"Saved {GMAIL_CONNECT} (fields: {', '.join(fields)}).")


def set_turnstile(project: str, *, keep_old: bool) -> None:
    """Store the Cloudflare Turnstile widget's two keys, asking with hidden input."""
    site_key = getpass.getpass("Turnstile site key (hidden): ").strip()
    secret_key = getpass.getpass("Turnstile secret key (hidden): ").strip()
    if not (TURNSTILE_KEY.match(site_key) and TURNSTILE_KEY.match(secret_key)) or site_key == secret_key:
        raise SecretError("Those aren't a Turnstile site key and secret key. Nothing was changed.")
    fields = write_secret(project, TURNSTILE, {"site_key": site_key, "secret_key": secret_key}, keep_old=keep_old)
    print(f"Saved {TURNSTILE} (fields: {', '.join(fields)}).")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Put Winnowbox's secrets into Google Secret Manager.")
    parser.add_argument("--project", required=True, help="the Google Cloud project")
    group = parser.add_mutually_exclusive_group()
    group.add_argument(
        "--new-password", action="store_true", help="replace the login password (also signs every browser out)"
    )
    group.add_argument(
        "--claude", action="store_true", help="store the Claude routine's fire URL and token (asked, hidden)"
    )
    group.add_argument(
        "--google", action="store_true", help='store the "Sign in with Google" client ID and secret (asked, hidden)'
    )
    group.add_argument(
        "--db-logins",
        action="store_true",
        help="switch to separate database logins (docs/runbooks/separate-db-logins.md)",
    )
    group.add_argument("--one-login", action="store_true", help="go back to the one database login")
    group.add_argument(
        "--gmail-connect",
        action="store_true",
        help='store the "Connect your Gmail" client ID and secret (asked, hidden)',
    )
    group.add_argument(
        "--turnstile",
        action="store_true",
        help="store the Cloudflare Turnstile site key and secret key (asked, hidden)",
    )
    parser.add_argument(
        "--show-once", action="store_true", help="not a Mac: print the generated password and token one time"
    )
    parser.add_argument(
        "--keep-old-versions", action="store_true", help="disable older secret versions but don't destroy them"
    )
    args = parser.parse_args(argv)
    try:
        if args.claude:
            set_claude(args.project, keep_old=args.keep_old_versions)
        elif args.google:
            set_google(args.project, keep_old=args.keep_old_versions)
        elif args.db_logins:
            set_db_logins(args.project, keep_old=args.keep_old_versions)
        elif args.one_login:
            set_one_login(args.project, keep_old=args.keep_old_versions)
        elif args.gmail_connect:
            set_gmail_connect(args.project, keep_old=args.keep_old_versions)
        elif args.turnstile:
            set_turnstile(args.project, keep_old=args.keep_old_versions)
        else:
            set_core(
                args.project, new_password=args.new_password, show_once=args.show_once, keep_old=args.keep_old_versions
            )
    except SecretError as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    sys.exit(main())
