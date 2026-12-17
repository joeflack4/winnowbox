"""Keeping ``labels_cache`` right after a label is created, renamed or deleted (real mode only).

In real mode the inbox is built from the cache, so a label Gmail just created must be cached before
the next answer is built, or its threads would drop into Uncategorized. Demo mode reads the fake.
"""

from __future__ import annotations

import logging
from typing import Any

from psycopg import AsyncConnection

from app.core.config import Config
from app.core.stores import cached_classify_labels, get_grouping_settings
from app.domain.classify import classify_label_names
from app.gmail.base import GmailClient, GmailError

logger = logging.getLogger("winnowbox.labelcache")


async def refresh_label_cache(conn: AsyncConnection[Any], gmail: GmailClient, config: Config) -> None:
    """Replace ``labels_cache`` with Gmail's current list. Errors are logged by type and swallowed:
    the change already happened, and the next sync repairs the cache."""
    if config.gmail_mode == "demo":
        return
    try:
        labels = await gmail.list_labels()
        await conn.execute("delete from labels_cache")
        for label in labels:
            await conn.execute(
                "insert into labels_cache (id, name, type) values (%s, %s, %s)", (label.id, label.name, label.type)
            )
        await conn.commit()
    except (GmailError, OSError) as exc:
        logger.warning("label cache not refreshed: %s", type(exc).__name__)
        await conn.rollback()


async def classify_labels(conn: AsyncConnection[Any], gmail: GmailClient | None, config: Config) -> list[str]:
    """The labels Claude may choose when classifying. Demo: the fake mailbox's labels. Real: ``labels_cache``
    (no Gmail call). Only reads: it never ends the caller's transaction."""
    if config.gmail_mode == "demo" and gmail is not None:
        names = classify_label_names(await gmail.list_labels(), await get_grouping_settings(conn))
    else:
        names = await cached_classify_labels(conn)
    return names
