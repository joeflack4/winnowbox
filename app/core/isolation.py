"""Start-up check that people really are kept apart. The app refuses to start when it fails."""

from __future__ import annotations

from typing import Any
from uuid import uuid4

from psycopg import AsyncConnection

from app.core.db import ADMIN_ROLE, APP_ROLE, BILLING_ROLE, Database

__all__ = ["IsolationError", "verify_isolation", "verify_logins"]

#: What the auth login may reach by itself.
SIGN_IN_TABLES = frozenset(
    {"users", "sessions", "known_devices", "login_failures", "signup_attempts", "google_sign_in_states"}
)


class IsolationError(RuntimeError):
    """The database would let one person see another's rows. Names tables only."""


async def _tables(conn: AsyncConnection[dict[str, Any]]) -> list[dict[str, Any]]:
    cur = await conn.execute(
        "select c.oid::regclass::text as name, c.relrowsecurity as protected, "
        "  has_table_privilege(%(role)s, c.oid, 'select, insert, update, delete, truncate') as reachable, "
        "  exists (select 1 from pg_attribute a where a.attrelid = c.oid and a.attname = 'user_id' "
        "    and not a.attisdropped) as personal, "
        # The policies that separate logins add for one other role each (scripts/db_logins.sql) are not the app's.
        "  (select count(*) from pg_policy p where p.polrelid = c.oid and not exists (select 1 from pg_roles r "
        "    where p.polroles = array[r.oid] and (p.polname, r.rolname) in "
        "      (('billing_only', %(billing)s), ('admin_only', %(admin)s)))) as policies "
        "from pg_class c join pg_namespace n on n.oid = c.relnamespace "
        "where n.nspname = 'public' and c.relkind in ('r', 'p', 'v', 'm')",
        {"role": APP_ROLE, "billing": BILLING_ROLE, "admin": ADMIN_ROLE},
    )
    return list(await cur.fetchall())


async def verify_isolation(db: Database) -> None:
    """Raise ``IsolationError`` unless every table the app role can reach is protected and a stranger sees nothing."""
    async with db.request_login() as conn:  # the catalog is readable by every login
        cur = await conn.execute(
            "select rolsuper or rolbypassrls as bypass from pg_roles where rolname = %s", (APP_ROLE,)
        )
        role = await cur.fetchone()
        if role is None or role["bypass"]:
            raise IsolationError("the app role is missing or ignores row-level security")
        reachable = [t for t in await _tables(conn) if t["reachable"]]
    bad = [t["name"] for t in reachable if not (t["protected"] and t["personal"] and t["policies"] == 1)]
    if bad or not reachable:
        raise IsolationError(f"tables without row-level security: {', '.join(sorted(bad)) or 'all'}")
    async with db.connection(uuid4()) as conn:
        cur = await conn.execute("select current_user as who")
        row = await cur.fetchone()
        if row is None or row["who"] != APP_ROLE:
            raise IsolationError("requests don't run as the app role")
        for table in reachable:
            cur = await conn.execute(f"select 1 from {table['name']} limit 1")  # noqa: S608
            if await cur.fetchone() is not None:
                raise IsolationError(f"a stranger can read {table['name']}")


async def _check_login(
    conn: AsyncConnection[dict[str, Any]], *, what: str, roles: set[str], tables: frozenset[str]
) -> str:
    """One login's limits: no special rights, no role beyond ``roles``, nothing to reach beyond ``tables``."""
    cur = await conn.execute(
        "select current_user as who, rolsuper or rolbypassrls or rolcreaterole or rolcreatedb or rolreplication "
        "as powerful, has_schema_privilege('public', 'create') as creates from pg_roles where rolname = current_user"
    )
    me = await cur.fetchone()
    if me is None or me["powerful"] or me["creates"]:
        raise IsolationError(f"the {what} login has rights it must not have")
    cur = await conn.execute(
        "select rolname from pg_roles where rolname <> current_user and pg_has_role(oid, 'member')"
    )
    extra = sorted({row["rolname"] for row in await cur.fetchall()} - roles)
    if extra:
        raise IsolationError(f"the {what} login is a member of: {', '.join(extra)}")
    cur = await conn.execute(
        "select c.relname as name from pg_class c join pg_namespace n on n.oid = c.relnamespace "
        "where n.nspname = 'public' and c.relkind in ('r', 'p', 'v', 'm') and (c.relowner = current_user::regrole "
        "  or has_table_privilege(c.oid, 'delete, truncate, references, trigger') "
        "  or has_any_column_privilege(c.oid, 'select, insert, update'))"
    )
    more = sorted({row["name"] for row in await cur.fetchall()} - tables)
    if more:
        raise IsolationError(f"the {what} login can reach: {', '.join(more)}")
    return str(me["who"])


async def verify_logins(db: Database, *, billing: bool) -> None:
    """With separate logins: raise ``IsolationError`` when either one can do more than it should, for example when the
    owner's address was put in its place. ``billing``: payments are on, so the auth login needs the billing role."""
    async with db.request_login() as conn:
        request = await _check_login(conn, what="request", roles={APP_ROLE}, tables=frozenset({"schema_migrations"}))
    async with db.auth() as conn:
        auth = await _check_login(conn, what="auth", roles={BILLING_ROLE, ADMIN_ROLE}, tables=SIGN_IN_TABLES)
        cur = await conn.execute(
            "select 1 from pg_roles where rolname = %s and pg_has_role(oid, 'member')", (ADMIN_ROLE,)
        )
        if await cur.fetchone() is None:
            raise IsolationError("the auth login lacks the admin role: run scripts/db_logins.sql again")
        cur = await conn.execute("select to_regprocedure('winnowbox_delete_account(uuid,text)') is null as missing")
        row = await cur.fetchone()
        if row is None or row["missing"]:
            raise IsolationError("account deletion isn't set up: run scripts/db_logins.sql again")
        if billing:
            cur = await conn.execute(
                "select 1 from pg_roles where rolname = %s and pg_has_role(oid, 'member')", (BILLING_ROLE,)
            )
            if await cur.fetchone() is None:
                raise IsolationError("payments are on: run scripts/db_logins.sql with -v billing=1")
    if request == auth:
        raise IsolationError("the request and auth logins must be two different logins")
