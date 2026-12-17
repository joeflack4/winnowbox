"""Start-up and shutdown, called by ``app/main.py``'s lifespan.

``startup`` loads the config (refusing bad mode combinations), migrates, seeds, purges old rows
and builds the Gmail client and the runner. It sets ``app.state.{config, pool, gmail, runner,
clock}``. The Gmail and runner factories belong to other packages and are imported lazily; a
missing module leaves that adapter ``None``.
"""

from __future__ import annotations

import importlib
import importlib.util
import logging
from datetime import datetime, timedelta
from typing import Any

from fastapi import FastAPI
from psycopg import AsyncConnection

from app.core import clock
from app.core.auth import configure_auth
from app.core.config import Config, load_config
from app.core.db import Database
from app.core.idempotency import purge_old_keys
from app.core.migrate import migrate
from app.core.seed import seed

__all__ = ["purge_expired", "shutdown", "startup"]

logger = logging.getLogger("winnowbox.lifecycle")

RUN_RETENTION = timedelta(days=90)
LOGIN_FAILURE_RETENTION = timedelta(days=1)


def _factory(module: str, name: str) -> Any | None:
    """The function ``module.name`` if the module exists (it belongs to another package), else ``None``."""
    if importlib.util.find_spec(module) is None:
        return None
    return getattr(importlib.import_module(module), name, None)


async def purge_expired(conn: AsyncConnection[Any], *, now: datetime) -> None:
    """Delete idempotency keys older than 48 hours, finished runs older than 90 days and old login failures."""
    await purge_old_keys(conn, now=now)
    await conn.execute("delete from runs where finished_at is not null and finished_at < %s", (now - RUN_RETENTION,))
    await conn.execute("delete from login_failures where failed_at < %s", (now - LOGIN_FAILURE_RETENTION,))
    await conn.commit()


async def startup(app: FastAPI) -> None:
    """Load config, migrate, seed, build the adapters and put them on ``app.state``."""
    config: Config = load_config()
    configure_auth(config)
    if config.core.password_hash is None or config.core.session_key is None:
        logger.warning("sign-in is disabled: the core secret has no password_hash or session_key")
    db = Database(config.database_url)
    async with db.connection() as conn:
        await migrate(conn)
        await seed(conn)
        await purge_expired(conn, now=clock.now())

    make_gmail = _factory("app.gmail.sync", "make_gmail_client")
    make_runner = _factory("app.runner.service", "make_runner")
    app.state.config = config
    app.state.pool = db
    app.state.gmail = make_gmail(config, config.gmail_secrets) if make_gmail else None
    app.state.runner = make_runner(config, config.claude_secrets) if make_runner else None
    app.state.clock = clock.now
    logger.info("started: gmail=%s runner=%s", config.gmail_mode, config.runner_mode)


async def shutdown(app: FastAPI) -> None:
    """Close the database (nothing is held open) and drop the adapters."""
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
    app.state.gmail = None
    app.state.runner = None
