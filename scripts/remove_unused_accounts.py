#!/usr/bin/env python3
"""List accounts that were never used, and remove them when asked. SWITCHED OFF: nothing runs this by itself.

  .venv/bin/python scripts/remove_unused_accounts.py                    lists them; changes nothing
  .venv/bin/python scripts/remove_unused_accounts.py --months 12        the same, with a longer wait (default 6)
  .venv/bin/python scripts/remove_unused_accounts.py --months 12 --delete     removes them, for good

"Never used" means older than that, no sign-in in that time, and no trace of anything done: no runs, no changes to
the sample mailbox, settings, actions or rules, and no payment record. The owner's account is never listed. The
database address comes from DATABASE_URL or the Keychain item ``winnowbox-neon-url``.
"""

from __future__ import annotations

import argparse
import asyncio
import os
import sys
from datetime import UTC, datetime
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))  # set_secrets
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))  # app

from set_secrets import keychain_read

from app.core.account_data import UNUSED_MONTHS_LEAST, remove_unused_accounts
from app.core.db import Database

DATABASE_ITEM = "winnowbox-neon-url"


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Accounts that were never used. Lists them unless --delete.")
    parser.add_argument("--months", type=int, default=6, help=f"at least {UNUSED_MONTHS_LEAST} (default 6)")
    parser.add_argument("--delete", action="store_true", help="remove them; this can't be undone")
    args = parser.parse_args(argv)
    if args.months < UNUSED_MONTHS_LEAST:
        parser.error(f"--months must be at least {UNUSED_MONTHS_LEAST}")
    dsn = os.environ.get("DATABASE_URL") or keychain_read(DATABASE_ITEM)
    if not dsn:
        raise SystemExit(f"No database address: set DATABASE_URL or the Keychain item {DATABASE_ITEM}.")
    found = asyncio.run(
        remove_unused_accounts(Database(dsn), now=datetime.now(UTC), months=args.months, delete=args.delete)
    )
    for row in found:
        print(f"{row['created_at']:%Y-%m-%d}  {row['email']}")
    what = "Removed" if args.delete else "Would remove"
    print(f"{what} {len(found)} account{'' if len(found) == 1 else 's'} unused for {args.months} months.")
    if found and not args.delete:
        print("Nothing was changed. Add --delete to remove them.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
