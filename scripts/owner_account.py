#!/usr/bin/env python3
"""The owner's sign-in, set from the owner's computer. Prints no password and no address.

  .venv/bin/python scripts/owner_account.py email                  asks for the address and stores it
  .venv/bin/python scripts/owner_account.py temporary-password     makes a new password that has to be changed
  .venv/bin/python scripts/owner_account.py check                  does the Keychain's temporary password match?
  .venv/bin/python scripts/owner_account.py link-google            asks for your Google address; then sign in with Google
  .venv/bin/python scripts/owner_account.py unlink-google          Google sign-in no longer opens the owner's account

The database address comes from DATABASE_URL or the Keychain item ``winnowbox-neon-url``. The temporary password
goes to the Keychain item ``winnowbox-temp-password`` first and its hash to the database second, so it can't be
lost. The email may also come from standard input (a pipe). Sessions that are open stay open for ``email`` and end
for ``temporary-password``.

``link-google`` is the only way the owner's account gets a Google sign-in. It opens a window of 30 minutes: the
next "Continue with Google" by that verified Google address links it and signs in. The app never links an account
because the addresses match, so without this command a Google account with the owner's address opens nothing.
"""

from __future__ import annotations

import argparse
import os
import secrets
import sys
from datetime import UTC, datetime, timedelta
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))  # set_secrets
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))  # app

import psycopg
from set_secrets import keychain_read, keychain_save

from app.core.auth import hash_password, normalize_email, verify_password
from app.core.db import OWNER_ID

DATABASE_ITEM = "winnowbox-neon-url"
TEMPORARY_ITEM = "winnowbox-temp-password"
GOOGLE_LINK_FOR = timedelta(minutes=30)


def _update(conn: psycopg.Connection, sql: str, params: tuple[object, ...]) -> None:
    if conn.execute(sql, params).rowcount != 1:  # type: ignore[arg-type]
        raise SystemExit("The owner's account isn't in this database. Is it up to date?")


def set_email(conn: psycopg.Connection) -> None:
    raw = input("The owner's email address: ") if sys.stdin.isatty() else sys.stdin.readline()
    email = normalize_email(raw)
    if email is None:
        raise SystemExit("That isn't an email address.")
    _update(conn, "update users set email = %s where id = %s", (email, OWNER_ID))
    print("Saved the owner's address.")


def set_temporary_password(conn: psycopg.Connection) -> None:
    password = secrets.token_urlsafe(15)
    keychain_save(TEMPORARY_ITEM, password)
    _update(
        conn,
        "update users set password_hash = %s, must_change_password = true where id = %s",
        (hash_password(password), OWNER_ID),
    )
    conn.execute("delete from sessions where user_id = %s", (OWNER_ID,))
    print(f"Saved a temporary password in the Keychain ({TEMPORARY_ITEM}).")


def link_google(conn: psycopg.Connection) -> None:
    raw = input("Your Google address (the one you will sign in with): ") if sys.stdin.isatty() else sys.stdin.readline()
    email = normalize_email(raw)
    if email is None:
        raise SystemExit("That isn't an email address.")
    _update(
        conn,
        "update users set google_sub = null, google_link_email = %s, google_link_until = %s where id = %s",
        (email, datetime.now(UTC) + GOOGLE_LINK_FOR, OWNER_ID),
    )
    minutes = int(GOOGLE_LINK_FOR.total_seconds() // 60)
    print(f'Ready. Choose "Continue with Google" on the sign-in page within {minutes} minutes, with that address.')


def unlink_google(conn: psycopg.Connection) -> None:
    _update(
        conn,
        "update users set google_sub = null, google_link_email = null, google_link_until = null where id = %s",
        (OWNER_ID,),
    )
    print("Google sign-in no longer opens the owner's account.")


def check(conn: psycopg.Connection) -> bool:
    row = conn.execute("select password_hash, must_change_password from users where id = %s", (OWNER_ID,)).fetchone()
    password = keychain_read(TEMPORARY_ITEM)
    ok = bool(row and row[0] and password and verify_password(password, row[0]))
    print("The temporary password matches." if ok else "The temporary password does NOT match.")
    if row and ok:
        print("It has to be changed at the next sign-in." if row[1] else "It doesn't have to be changed.")
    return ok


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="The owner's sign-in.")
    parser.add_argument("what", choices=["email", "temporary-password", "check", "link-google", "unlink-google"])
    what = parser.parse_args(argv).what
    dsn = os.environ.get("DATABASE_URL") or keychain_read(DATABASE_ITEM)
    if not dsn:
        raise SystemExit(f"No database address: set DATABASE_URL or the Keychain item {DATABASE_ITEM}.")
    with psycopg.connect(dsn, connect_timeout=15) as conn:
        if what == "email":
            set_email(conn)
        elif what == "temporary-password":
            set_temporary_password(conn)
        elif what == "link-google":
            link_google(conn)
        elif what == "unlink-google":
            unlink_google(conn)
        elif not check(conn):
            return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
