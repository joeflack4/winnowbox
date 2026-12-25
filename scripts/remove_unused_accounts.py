#!/usr/bin/env python3
"""List accounts that were never used, and remove them when asked. SWITCHED OFF: nothing runs this by itself.

  .venv/bin/python scripts/remove_unused_accounts.py                    lists them; changes nothing
  .venv/bin/python scripts/remove_unused_accounts.py --months 12        the same, with a longer wait (default 6)
  .venv/bin/python scripts/remove_unused_accounts.py --months 12 --delete     removes them, for good

``--delete`` first prints the list and the database's host, and removes only after the number of accounts has been
typed. Without a terminal it refuses, unless ``--yes-delete-N`` is given, N being that number.

"Never used" means older than that, no sign-in in that time, and no trace of anything done: no runs, no changes to
the sample mailbox, features, settings, actions, skills, pipeline steps or rules, and no payment record. The owner's account is never listed, nor one the owner switched off. The
database address is the OWNER's: from DATABASE_OWNER_URL, DATABASE_URL or the Keychain item ``winnowbox-neon-url``.
The app's separate logins (docs/runbooks/separate-db-logins.md) can't do this.
"""

from __future__ import annotations

import argparse
import asyncio
import os
import re
import sys
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parent))  # set_secrets
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))  # app

from psycopg.conninfo import conninfo_to_dict
from set_secrets import keychain_read

from app.core.account_data import UNUSED_MONTHS_LEAST, remove_unused_accounts
from app.core.db import Database

DATABASE_ITEM = "winnowbox-neon-url"


def _print(rows: list[dict[str, Any]]) -> None:
    for row in rows:
        print(f"{row['created_at']:%Y-%m-%d}  {row['email']}")


def _plural(n: int) -> str:
    return f"{n} account{'' if n == 1 else 's'}"


def main(argv: list[str] | None = None) -> int:
    argv = sys.argv[1:] if argv is None else argv
    agreed = [int(m.group(1)) for a in argv if (m := re.fullmatch(r"--yes-delete-(\d+)", a))]
    parser = argparse.ArgumentParser(description="Accounts that were never used. Lists them unless --delete.")
    parser.add_argument("--months", type=int, default=6, help=f"at least {UNUSED_MONTHS_LEAST} (default 6)")
    parser.add_argument("--delete", action="store_true", help="remove them; this can't be undone")
    args = parser.parse_args([a for a in argv if not re.fullmatch(r"--yes-delete-\d+", a)])
    if args.months < UNUSED_MONTHS_LEAST:
        parser.error(f"--months must be at least {UNUSED_MONTHS_LEAST}")
    dsn = os.environ.get("DATABASE_OWNER_URL") or os.environ.get("DATABASE_URL") or keychain_read(DATABASE_ITEM)
    if not dsn:
        raise SystemExit(f"No database address: set DATABASE_URL or the Keychain item {DATABASE_ITEM}.")
    db, now = Database(dsn), datetime.now(UTC)
    found = asyncio.run(remove_unused_accounts(db, now=now, months=args.months))
    _print(found)
    print(f"{_plural(len(found))} unused for {args.months} months.")
    if not found:
        return 0
    if not args.delete:
        print("Nothing was changed. Add --delete to remove them.")
        return 0
    print(f"Database host: {conninfo_to_dict(dsn).get('host') or 'this computer'}")
    if agreed:
        sure = agreed == [len(found)]
    elif sys.stdin.isatty():
        sure = input(f"Type {len(found)} to remove them for good: ").strip() == str(len(found))
    else:
        sure = False
    if not sure:
        print(f"Nothing was changed. The number to type, or to give as --yes-delete-N, is {len(found)}.")
        return 1
    removed = asyncio.run(
        remove_unused_accounts(db, now=now, months=args.months, delete=True, only=[r["id"] for r in found])
    )
    print(f"Removed {_plural(len(removed))}.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
