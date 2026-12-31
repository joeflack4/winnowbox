# ruff: noqa: S608  (the queries are put together from constants of this module only)
"""Everything kept about one account: giving a person a copy of it, deleting it, and finding accounts nobody used.

**A new table with a ``user_id``, or a new column in one of these tables,** must be added to ``EXPORTED`` or to
``LEFT_OUT``, and its foreign key must be ``on delete cascade``. ``tests/api/test_account_data.py`` fails otherwise.

``remove_unused_accounts`` is switched off: nothing in the app calls it. Only ``scripts/remove_unused_accounts.py``
does, when somebody runs it (docs/SETUP.md, "Accounts nobody used").
"""

from __future__ import annotations

from collections.abc import Sequence
from datetime import datetime, timedelta
from typing import Any
from uuid import UUID

from app.core.alerts import DELETED_SIGNUP
from app.core.auth import SIGNUP_OVERALL_WINDOW, confirm_key, email_key, session_cache
from app.core.config import Config
from app.core.db import OWNER_ID, Database
from app.core.errors import ApiError

__all__ = [
    "EXPORTED",
    "LEFT_OUT",
    "UNUSED_MONTHS_LEAST",
    "delete_account",
    "export_account",
    "remove_unused_accounts",
]

#: The columns a person gets a copy of, for every table that holds something of theirs. ``users`` is the account.
EXPORTED: dict[str, tuple[str, ...]] = {
    "users": ("id", "email", "is_owner", "must_change_password", "features", "created_at", "google_sub",
              "google_link_email", "google_link_until", "disabled_at", "last_sign_in_at"),
    "sessions": ("created_at", "expires_at"),
    "known_devices": ("seen_at",),
    "settings": ("key", "value", "updated_at"),
    "actions": ("id", "seed_key", "label", "icon", "kind", "handler", "skill", "extra_prompt", "input_mode",
                "visibility", "runner", "locked", "draft", "together", "position", "created_at", "updated_at", "deleted_at"),
    "skills": ("name", "description", "source", "seen_at"),
    "pipeline_steps": ("position", "key", "label", "skill"),
    "classification_rules": ("id", "version", "skill_synced_version", "general", "categories", "archive_done",
                             "allow_new_labels", "updated_at"),
    "runs": ("id", "action_id", "kind", "status", "thread_ids", "thread_subjects", "args", "session_url", "result",
             "error_code", "fired_at", "created_at", "updated_at", "finished_at", "started_at", "not_before", "attempts",
             "apart", "ai"),
    "run_threads": ("run_id", "thread_id", "action_id", "active"),
    "idempotency_keys": ("key", "route", "status", "response_code", "created_at"),
    "sync_state": ("id", "history_id", "full_synced_at", "synced_at", "complete", "phase", "total", "done",
                   "pending_thread_ids", "target_history_id", "started_at", "lease_until"),
    "labels_cache": ("id", "name", "type"),
    "threads_cache": ("id", "subject", "sender", "last_date", "last_message_id", "last_from_owner", "label_ids",
                      "history_id", "marker", "counterpart", "sender_kind"),
    "fresh_start_runs": ("id", "scope", "depth", "requested", "phase", "pause_reason", "labels", "input_tokens",
                         "output_tokens", "created_at", "finished_at", "header_label", "ai"),
    "fresh_start_approvals": ("id", "run_id", "created_at"),
    "fresh_start_batches": ("id", "run_id", "emails", "units", "day", "state"),
    "fresh_start_emails": ("id", "run_id", "position", "thread_id", "message_id", "sender", "sender_key", "subject",
                           "sent_at", "status", "label", "confidence", "pass1_done", "pass2_needed", "pass2_done",
                           "batch_id", "claimed_at", "suspicious", "by_header", "approval_id", "added_label_id",
                           "archived", "picked", "turned_down", "decided_at", "learned"),
    "fresh_start_usage": ("emails",),
    "sample_mailboxes": ("state", "updated_at"),
    "gmail_connections": ("connected_at",),
    "gmail_connect_states": ("expires_at",),
    "ai_connections": ("provider", "last4", "model", "state", "confirmed_at", "created_at", "updated_at"),
    "ai_choice": ("mode", "provider", "classify", "updated_at"),
    "ai_oauth_states": ("expires_at",),
    "local_ai_jobs": ("kind", "created_at", "expires_at"),
    "ai_agreements": ("version", "agreed_at"),
    "ai_spend": ("day", "micro_usd"),
    "ai_spend_holds": ("day", "micro_usd", "expires_at"),
    "payment_customers": ("mode", "customer_id", "created_at"),
    "subscriptions": ("id", "customer_id", "status", "plan", "ends_at", "period_ends_at", "updated_at"),
}  # fmt: skip

#: ``account_switches`` (who switched an account off or on, and when) is the owner's record and is not exported. It
#: holds ids and no address, and stays when the account is deleted (migration 0011).

#: Never given out: secrets, their hashes, and handles that only the server uses. ``user_id`` is in every table.
LEFT_OUT: dict[str, tuple[str, ...]] = {
    "users": ("password_hash",),
    "sessions": ("token_hash",),
    "known_devices": ("device_hash",),
    "runs": ("nonce_hash",),
    "idempotency_keys": ("request_hash", "response"),  # an answer can hold a checkout or portal address
    "sync_state": ("mailbox_hash",),
    "fresh_start_runs": ("lease_token", "lease_until"),
    "payment_customers": ("open_checkout_id",),
    "gmail_connections": ("id", "sealed", "mailbox_hash"),
    "gmail_connect_states": ("state_hash", "verifier"),
    "ai_connections": ("sealed",),  # the person's API key
    "ai_oauth_states": ("state_hash", "verifier"),
    "local_ai_jobs": ("id", "run_id", "data", "attempts"),
    "ai_spend_holds": ("id", "shared"),
}

#: Tables the role of a request can't read. They are read by the auth connection, always for one person's id.
_SYSTEM_TABLES = ("users", "sessions", "known_devices")


async def export_account(db: Database, user_id: UUID) -> dict[str, list[dict[str, Any]]]:
    """Every stored row of one account, by table. Only the database: nothing is read from Gmail."""
    out: dict[str, list[dict[str, Any]]] = {}
    async with db.auth() as conn:
        cur = await conn.execute("select 1 from users where id = %s and disabled_at is null", (user_id,))
        if await cur.fetchone() is None:  # switched off, or gone: a session remembered for a moment gets nothing
            raise ApiError(401, "unauthorized", "Sign in required")
        for table in _SYSTEM_TABLES:
            key = "id" if table == "users" else "user_id"
            cur = await conn.execute(f"select {', '.join(EXPORTED[table])} from {table} where {key} = %s", (user_id,))
            out[table] = list(await cur.fetchall())
    async with db.connection(user_id) as conn:  # row-level security, and the where as well
        for table, columns in EXPORTED.items():
            if table not in _SYSTEM_TABLES:
                cur = await conn.execute(f"select {', '.join(columns)} from {table} where user_id = %s", (user_id,))
                out[table] = list(await cur.fetchall())
    return out


async def delete_account(
    db: Database, config: Config, user_id: UUID, *, checked_hash: str | None, now: datetime
) -> None:
    """Delete an account and, by the database's cascades, every row that belongs to it, sessions included.

    Never the owner's: refused here and again in the statement. ``checked_hash`` is what ``confirm_identity``
    checked, so an account whose password has changed meanwhile stays."""
    if user_id == OWNER_ID:
        raise ApiError(403, "account_protected", "The owner's account can't be deleted")
    async with db.auth() as conn:
        # With separate logins the auth login may not delete from users: a database function with the same
        # conditions does it (scripts/db_logins.sql). Keep the two in step.
        cur = await conn.execute(
            "select email, created_at from winnowbox_delete_account(%s, %s)"
            if db.split
            else "delete from users where id = %s and not is_owner and disabled_at is null "
            "and password_hash is not distinct from %s "
            "returning email, created_at",
            (user_id, checked_hash),
        )
        row = await cur.fetchone()
        if row is None:
            raise ApiError(403, "invalid_credentials", "The account changed meanwhile. Try again.")
        # Not tied to the account by a key: the wrong sign-ins counted for its address.
        await conn.execute(
            "delete from login_failures where email_hash = any(%s)",
            ([email_key(config, row["email"]), confirm_key(config, row["email"])],),
        )
        if row["created_at"] > now - SIGNUP_OVERALL_WINDOW:  # deleting doesn't make room for another sign-up today
            await conn.execute(
                "insert into signup_attempts (addr_hash, attempted_at) values (%s, %s)",
                (DELETED_SIGNUP, row["created_at"]),
            )
    session_cache(db).drop_user(user_id)


# ---------------------------------------------------------------- accounts nobody used (switched off)

#: Fewer would be unsafe: a sign-in is remembered for 90 days, so a shorter wait could miss that somebody came.
UNUSED_MONTHS_LEAST = 3

#: No sign-in since ``before`` and no trace of anything done. When in doubt an account is kept.
#: ``seeded`` is when the account's first settings were written (with its built-in actions, in one transaction):
#: anything written later, even the same day, was a change or a later version of the app at a sign-in.
_SEEDED = "(select min(a.created_at) from actions a where a.user_id = u.id and a.seed_key is not null)"
_UNUSED = f"""
  not u.is_owner and u.id <> %(owner)s and u.created_at < %(before)s
  and u.disabled_at is null and (u.last_sign_in_at is null or u.last_sign_in_at < %(before)s)
  and not exists (select 1 from sessions x where x.user_id = u.id and x.expires_at > %(now)s)
  and not exists (select 1 from known_devices x where x.user_id = u.id and x.seen_at >= %(before)s)
  and not exists (select 1 from runs x where x.user_id = u.id)
  and not exists (select 1 from fresh_start_runs x where x.user_id = u.id)
  and not exists (select 1 from fresh_start_usage x where x.user_id = u.id and x.emails > 0)
  and not exists (select 1 from gmail_connections x where x.user_id = u.id)
  and not exists (select 1 from ai_connections x where x.user_id = u.id)
  and not exists (select 1 from ai_choice x where x.user_id = u.id)
  and not exists (select 1 from ai_agreements x where x.user_id = u.id)
  and not exists (select 1 from ai_spend x where x.user_id = u.id)
  and not exists (select 1 from sample_mailboxes x where x.user_id = u.id)
  and not exists (select 1 from payment_customers x where x.user_id = u.id)
  and not exists (select 1 from idempotency_keys x where x.user_id = u.id)
  and not exists (select 1 from pipeline_steps x where x.user_id = u.id)
  and not exists (select 1 from actions x where x.user_id = u.id
                  and (x.seed_key is null or x.deleted_at is not null or x.updated_at > x.created_at))
  and not exists (select 1 from classification_rules x where x.user_id = u.id
                  and (x.version > 1 or x.skill_synced_version > 0 or x.updated_at > {_SEEDED}))
  and not exists (select 1 from skills x where x.user_id = u.id and (x.source <> 'seed' or x.seen_at > {_SEEDED}))
  and not exists (select 1 from settings x where x.user_id = u.id
                  and (x.key = 'features_changed' or x.updated_at > {_SEEDED}))
"""


async def remove_unused_accounts(
    db: Database, *, now: datetime, months: int, delete: bool = False, only: Sequence[UUID] | None = None
) -> list[dict[str, Any]]:
    """The accounts nobody used for ``months``, oldest first. Only with ``delete`` are they removed, and with
    ``only`` none but those (the ones somebody has just looked at)."""
    if months < UNUSED_MONTHS_LEAST:
        raise ValueError(f"months must be at least {UNUSED_MONTHS_LEAST}")
    args: dict[str, Any] = {"owner": OWNER_ID, "now": now, "before": now - timedelta(days=30 * months)}
    where = _UNUSED
    if only is not None:
        where += " and u.id = any(%(only)s)"
        args["only"] = list(only)
    async with db.system() as conn:
        if delete:
            sql = f"delete from users u where {where} returning u.id, u.email, u.created_at"
        else:
            await conn.execute("set transaction read only")
            sql = f"select u.id, u.email, u.created_at from users u where {where}"
        cur = await conn.execute(sql, args)
        rows = list(await cur.fetchall())
    return sorted(rows, key=lambda r: (r["created_at"], r["id"]))
