"""Alerts to the owner. They go the way errors do: one log entry of severity ERROR, which the alert policy emails
(terraform/monitoring.tf, docs/SETUP.md section 12). No address or other personal detail is ever in the entry.

Each alert is claimed in ``owner_alerts`` first, so it is sent once and not once per request. A failure here is
logged and swallowed: an alert must never break a sign-up or a Fresh Start run.
"""

from __future__ import annotations

import json
import logging
from datetime import date, datetime, timedelta

from app.core.db import Database
from app.core.errors import report_logger

__all__ = ["DELETED_SIGNUP", "SIGNUP_WINDOW", "daily_limit", "hosted_limit", "owner_alert", "signup_jump"]

logger = logging.getLogger("winnowbox.alerts")

SIGNUP_WINDOW = timedelta(hours=1)
#: In ``signup_attempts``, in place of an address: an account made that day and deleted since. It still counts.
DELETED_SIGNUP = "deleted-account"


def owner_alert(message: str, *, path: str = "app/core/alerts.py", function: str) -> None:
    """Send ``message`` to the owner now. Never put a secret or personal detail in it."""
    report_logger.error(
        json.dumps(
            {
                "severity": "ERROR",
                # Lets Error Reporting show an entry that has no stack trace.
                "@type": "type.googleapis.com/google.devtools.clouderrorreporting.v1beta1.ReportedErrorEvent",
                "message": f"Winnowbox owner alert: {message}",
                "context": {"reportLocation": {"filePath": path, "functionName": function}},
                "serviceContext": {"service": "winnowbox"},
            }
        )
    )


async def daily_limit(db: Database, *, cap: int, now: datetime, refused: bool) -> None:
    """Once a day, when everyone's AI limit for the day is used up, or too little is left for a request (``refused``)."""
    try:
        day = now.date()
        async with db.admin() as conn:
            cur = await conn.execute(
                "insert into owner_alerts (kind, period, sent_at) select 'daily_ai_limit', %s, %s "
                "where %s or exists (select 1 from fresh_start_daily where day = %s and units >= %s) "
                "on conflict do nothing returning kind",
                (day.isoformat(), now, refused, day, cap),
            )
            claimed = await cur.fetchone() is not None
        if claimed:
            message = f"the daily AI limit for everyone was reached ({cap} units, {day.isoformat()} UTC)."
            owner_alert(message, function="daily_limit")
    except Exception as exc:
        logger.warning("daily limit alert failed: %s", type(exc).__name__)


async def hosted_limit(db: Database, *, cap: int, total: int, day: date, now: datetime, refused: bool) -> None:
    """Everyone's daily limit of the hosted AI, in millionths of a dollar: once a day when half of it is used
    (``total``), and once when it is all used or a request no longer fitted (``refused``)."""
    if cap <= 0:  # switched off with a limit of nothing: there is nothing to warn about
        return
    reached = [
        (kind, words)
        for kind, words, at in (
            ("hosted_ai_half", "half of", (cap + 1) // 2),
            ("hosted_ai_full", "all of", cap),
        )
        if total >= at or refused
    ]
    period = day.isoformat()
    for kind, words in reached:
        try:
            async with db.admin() as conn:
                cur = await conn.execute(
                    "insert into owner_alerts (kind, period, sent_at) values (%s, %s, %s) "
                    "on conflict do nothing returning kind",
                    (kind, period, now),
                )
                claimed = await cur.fetchone() is not None
            if claimed:
                message = (
                    f"{words} the hosted AI's daily limit for everyone is used (${cap / 1_000_000:g}, {period} UTC)."
                )
                owner_alert(message, function="hosted_limit")
        except Exception as exc:
            logger.warning("hosted limit alert failed: %s", type(exc).__name__)


async def signup_jump(db: Database, *, threshold: int, now: datetime) -> None:
    """When more than ``threshold`` accounts were made in the last hour. At most once an hour."""
    try:
        since = now - SIGNUP_WINDOW
        claimed = False
        async with db.admin() as conn:
            await conn.execute("select pg_advisory_xact_lock(hashtextextended('signup-alert', 0))")
            cur = await conn.execute(
                "select (select count(*) from users where created_at > %(s)s and not is_owner) + "
                "(select count(*) from signup_attempts where addr_hash = %(x)s and attempted_at > %(s)s) as n",
                {"s": since, "x": DELETED_SIGNUP},
            )
            row = await cur.fetchone()
            count = row["n"] if row else 0
            if count > threshold:
                cur = await conn.execute(
                    "insert into owner_alerts (kind, period, sent_at) select 'signup_jump', %s, %s where not exists "
                    "(select 1 from owner_alerts where kind = 'signup_jump' and sent_at > %s) "
                    "on conflict do nothing returning kind",
                    (now.isoformat(), now, since),
                )
                claimed = await cur.fetchone() is not None
        if claimed:
            message = f"sign-ups jumped, {count} new accounts in the last hour (alert above {threshold})."
            owner_alert(message, function="signup_jump")
    except Exception as exc:
        logger.warning("sign-up alert failed: %s", type(exc).__name__)
