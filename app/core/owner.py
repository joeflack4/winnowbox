"""The owner's view of the accounts, and switching one off or on. Only ``app/api/owner.py`` calls this.

Switching off ends the account's sessions and blocks sign-in (``app/core/auth.py`` checks ``disabled_at``). No data
is deleted. Every switch is recorded in ``account_switches``.
"""

from __future__ import annotations

from datetime import datetime
from typing import Any
from uuid import UUID

from app.core.auth import session_cache
from app.core.db import Database
from app.core.errors import ApiError

__all__ = ["MAX_LISTED", "list_accounts", "set_enabled"]

#: The newest accounts shown. The owner's own is always among them.
MAX_LISTED = 1000

#: Named one by one, so that no hash, token or Google id can ever be listed.
_SELECT = (
    "select u.id, u.email, u.is_owner, u.features, u.created_at, u.last_sign_in_at, "
    "u.disabled_at is null as enabled, coalesce(f.emails, 0) as fresh_start_used "
    "from users u left join fresh_start_usage f on f.user_id = u.id"
)


async def list_accounts(db: Database) -> tuple[list[dict[str, Any]], int]:
    """The accounts (the owner first, then newest first) and how many there are in all."""
    async with db.system() as conn:
        cur = await conn.execute("select count(*) as n from users")
        row = await cur.fetchone()
        cur = await conn.execute(f"{_SELECT} order by u.is_owner desc, u.created_at desc, u.id limit %s", (MAX_LISTED,))
        return list(await cur.fetchall()), row["n"] if row else 0


async def set_enabled(db: Database, *, account_id: UUID, enabled: bool, by: UUID, now: datetime) -> dict[str, Any]:
    """Switch an account on or off and return it. Asking for what it already is records nothing."""
    async with db.system() as conn:
        # The lock makes a sign-in or password change of this account that is under way finish first, so that
        # the session it makes is removed below.
        cur = await conn.execute(
            "select is_owner, disabled_at is null as enabled from users where id = %s for update", (account_id,)
        )
        account = await cur.fetchone()
        if account is None:
            raise ApiError(404, "not_found", "No such account")
        if account["is_owner"] and not enabled:
            raise ApiError(422, "validation_error", "The owner's account can't be switched off")
        if account["enabled"] != enabled:
            await conn.execute(
                "update users set disabled_at = %s where id = %s", (None if enabled else now, account_id)
            )
            await conn.execute(
                "insert into account_switches (account_id, by_account_id, enabled, switched_at) "
                "values (%s, %s, %s, %s)",
                (account_id, by, enabled, now),
            )
        if not enabled:
            await conn.execute("delete from sessions where user_id = %s", (account_id,))
        cur = await conn.execute(f"{_SELECT} where u.id = %s", (account_id,))
        row = await cur.fetchone()
    session_cache(db).drop_user(account_id)
    assert row is not None
    return row
