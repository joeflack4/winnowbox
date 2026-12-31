"""Start-up and shutdown, called by ``app/main.py``'s lifespan.

``startup`` loads the config (refusing bad mode combinations), migrates, seeds, purges old rows
and builds the Gmail client and the runner. It sets ``app.state.{config, pool, gmail, runner,
clock}``. The Gmail and runner factories belong to other packages and are imported lazily; a
missing module leaves that adapter ``None``.
"""

from __future__ import annotations

import asyncio
import contextlib
import importlib
import importlib.util
import logging
import secrets
from datetime import datetime, timedelta
from typing import Any

import psycopg
from fastapi import FastAPI
from psycopg import AsyncConnection

from app.ai.accounts import AiAccounts
from app.billing.service import Billing
from app.billing.stripe import BillingApi, StandInApi, StripeApi
from app.core import clock
from app.core.auth import KNOWN_DEVICE_FOR, prepare_owner
from app.core.config import Config, config_for, load_config
from app.core.db import OWNER_ID, Database
from app.core.idempotency import purge_old_keys
from app.core.isolation import verify_isolation, verify_logins
from app.core.migrate import migrate, pending
from app.core.retention import delete_expired_runs
from app.core.seed import seed
from app.gmail.connections import GmailConnections
from app.gmail.owner_mailbox import OwnerMailbox
from app.gmail.tenants import SampleMailboxes
from app.help import pages as help_pages
from app.help.limits import Limiter
from app.help.service import HelpService
from app.runner.disabled import DisabledRunner

__all__ = ["purge_expired", "purge_sign_in", "shutdown", "startup"]

logger = logging.getLogger("winnowbox.lifecycle")

#: What holds nothing about anybody's email: what the hosted AI cost, and the alerts to the owner.
LOG_RETENTION = timedelta(days=90)
LOGIN_FAILURE_RETENTION = timedelta(days=1)


def _factory(module: str, name: str) -> Any | None:
    """The function ``module.name`` if the module exists (it belongs to another package), else ``None``."""
    if importlib.util.find_spec(module) is None:
        return None
    return getattr(importlib.import_module(module), name, None)


async def purge_expired(conn: AsyncConnection[Any], *, now: datetime) -> None:
    """Delete idempotency keys older than 48 hours, runs started more than 30 days ago (app/core/retention.py) and
    old sign-in records, for everybody (a system connection).

    With separate logins, the first part is done by the database function ``winnowbox_purge`` instead
    (scripts/db_logins.sql): keep the two in step."""
    await purge_old_keys(conn, now=now)
    await delete_expired_runs(conn)  # by the database's clock, whatever ``now`` is
    # The hosted AI's figures (app/ai/hosted.py), also of people who ask nothing more.
    kept_since = (now - LOG_RETENTION).date()
    await conn.execute("delete from ai_spend where day < %s", (kept_since,))
    await conn.execute("delete from ai_spend_holds where day < %s", (kept_since,))
    await conn.execute("delete from ai_spend_everyone where day < %s", (kept_since,))
    await conn.execute("delete from gmail_connect_states where expires_at < %s", (now,))
    await conn.execute("delete from ai_oauth_states where expires_at < %s", (now,))
    await conn.execute("delete from local_ai_jobs where expires_at < %s", (now,))
    await conn.execute("delete from owner_alerts where sent_at < %s", (now - LOG_RETENTION,))
    await purge_sign_in(conn, now=now)


async def purge_sign_in(conn: AsyncConnection[Any], *, now: datetime) -> None:
    """The sign-in part of ``purge_expired``, which the auth login may do. Commits."""
    await conn.execute("delete from login_failures where failed_at < %s", (now - LOGIN_FAILURE_RETENTION,))
    await conn.execute("delete from sessions where expires_at < %s", (now,))
    await conn.execute("delete from signup_attempts where attempted_at < %s", (now - LOGIN_FAILURE_RETENTION,))
    await conn.execute("delete from known_devices where seen_at < %s", (now - KNOWN_DEVICE_FOR,))
    await conn.execute("delete from google_sign_in_states where expires_at < %s", (now,))
    await conn.commit()


def _make_help(config: Config) -> HelpService | None:
    """The help assistant, with both its settings only. It gets nothing of the app: not the database or a mailbox.

    Without a session key there is none either: people's ids for the service are made with it. Whatever else is wrong
    leaves it off and never stops the app, whose work is the mail."""
    if not (config.help_url and config.help_app_key and config.core.session_key):
        return None
    try:
        documents = help_pages.build(help_pages.ROOT)
        service = HelpService(config.help_url, config.help_app_key, documents)
        service.start_sync()  # in the background: the app doesn't wait for another service to start
    except Exception as error:  # the type only: a message could hold the address or the key
        logger.error("help: the help assistant couldn't start (%s), so it is off", type(error).__name__)
        return None
    return service


def _make_billing(config: Config, db: Database) -> Billing:
    api: BillingApi | None = None
    secret = ""
    if config.payments_mode == "standin":
        api, secret = StandInApi(config.origin), secrets.token_hex(32)
    elif config.stripe_secrets is not None:
        api, secret = StripeApi(config.stripe_secrets.secret_key), config.stripe_secrets.webhook_secret
    return Billing(db, config.payments_mode, api, secret, config.origin)


def _database(config: Config) -> Database:
    if config.request_database_url is None:
        return Database(config.database_url)
    return Database(
        config.request_database_url,
        auth_dsn=config.auth_database_url,
        owner_dsn=config.database_url or None,  # only ever set together with test hooks
    )


async def _check_split(db: Database, config: Config) -> None:
    """Start-up with separate logins: no migrating here (the deploy step did it), only checks and the purge."""
    async with db.request_login() as conn:
        try:
            missing = await pending(conn)
        except psycopg.errors.InsufficientPrivilege:
            raise RuntimeError("the database logins aren't set up: run scripts/db_logins.sql") from None
        if missing:
            raise RuntimeError(
                f"the database needs migrating ({', '.join(missing)}): run python -m app.core.migrate as the owner"
            )
    await verify_logins(db, billing=config.payments_mode != "off")
    async with db.request_login() as conn:
        await conn.execute("select winnowbox_purge()")
    async with db.auth() as conn:
        await purge_sign_in(conn, now=clock.now())


#: A job for a model on somebody's computer lives 20 minutes at most. Start-up alone would leave a dead one in the
#: database for as long as the server stays up.
PURGE_EVERY = 15 * 60.0


async def purge_now(db: Database) -> None:
    """Start-up's clearing of old rows, again, with whichever login the running app has."""
    if db.split:
        async with db.request_login() as conn:
            await conn.execute("select winnowbox_purge()")
        async with db.auth() as conn:
            await purge_sign_in(conn, now=clock.now())
    else:
        async with db.system() as conn:
            await purge_expired(conn, now=clock.now())


async def _purge_regularly(db: Database) -> None:
    while True:
        await asyncio.sleep(PURGE_EVERY)
        try:
            await purge_now(db)
        except Exception as exc:  # the next turn tries again
            logger.warning("clearing old rows failed: %s", type(exc).__name__)


async def startup(app: FastAPI) -> None:
    """Load config, migrate, seed, build the adapters and put them on ``app.state``."""
    config: Config = load_config()
    db = _database(config)
    if db.split:
        await _check_split(db, config)
    else:
        async with db.system() as conn:
            await migrate(conn)
            await purge_expired(conn, now=clock.now())
    await verify_isolation(db)
    await prepare_owner(db, config)
    async with db.connection(OWNER_ID) as conn:
        await seed(conn)
    owner_mailbox = OwnerMailbox(db, config)
    await owner_mailbox.start()  # another address than before: the mailbox is held until the owner answers

    make_gmail = _factory("app.gmail.sync", "make_gmail_client")
    make_runner = _factory("app.runner.service", "make_runner")
    app.state.config = config
    app.state.pool = db
    app.state.owner_mailbox = owner_mailbox
    app.state.gmail = make_gmail(config, config.gmail_secrets) if make_gmail and owner_mailbox.usable else None
    app.state.runner = make_runner(config, config.claude_secrets) if make_runner else None
    app.state.samples = SampleMailboxes(db)  # for everyone but the owner, whatever the deployed modes are
    app.state.gmail_connections = GmailConnections(db, config) if config.gmail_connect_secrets else None
    app.state.ai = AiAccounts(config)  # people's own AI accounts, and who answers for each (app/ai)
    app.state.no_runner = DisabledRunner()  # for connected mailboxes: no runner reads them
    app.state.sample_runner = make_runner(config_for(config, is_owner=False), None) if make_runner else None
    app.state.billing = _make_billing(config, db)
    app.state.help = _make_help(config)
    app.state.help_limiter = Limiter()
    app.state.clock = clock.now
    app.state.purge_task = asyncio.create_task(_purge_regularly(db))
    logger.info("started: gmail=%s runner=%s", config.gmail_mode, config.runner_mode)


async def shutdown(app: FastAPI) -> None:
    """Close the database (nothing is held open) and drop the adapters."""
    purge_task: asyncio.Task[None] | None = getattr(app.state, "purge_task", None)
    if purge_task is not None:
        purge_task.cancel()
        with contextlib.suppress(asyncio.CancelledError):
            await purge_task
    help_service: HelpService | None = getattr(app.state, "help", None)
    if help_service is not None:
        await help_service.close()
    app.state.help = None
    db: Database | None = getattr(app.state, "pool", None)
    if db is not None:
        await db.close()
    gmail = getattr(app.state, "gmail", None)
    aclose = getattr(gmail, "aclose", None)  # RealGmail owns an HTTP client; FakeGmail has nothing to close
    if aclose is not None:
        try:
            await aclose()
        except Exception:
            logger.warning("closing the Gmail client failed")
    connections: GmailConnections | None = getattr(app.state, "gmail_connections", None)
    if connections is not None:
        try:
            await connections.aclose()
        except Exception:
            logger.warning("closing the connected mailboxes failed")
    app.state.gmail = None
    app.state.runner = None
