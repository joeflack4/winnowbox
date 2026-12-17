"""Errors beyond ``app.gmail.base`` that callers can tell apart.

Both exist because the plain errors would say "failed" when Gmail may in fact have acted.
"""

from __future__ import annotations

from app.gmail.base import GmailError, GmailUnavailable


class SendOutcomeUnknown(GmailUnavailable):
    """``messages.send`` timed out or got a 5xx. The message may or may not have been sent.

    Subclasses ``GmailUnavailable`` so a generic handler still sees "Gmail failed",
    but callers that care catch this first: never retry, show "check Sent mail".
    """


class ChangedButUnread(GmailError):
    """``modify_thread`` succeeded, but the thread could not be read afterwards.

    The label change **is applied**. Callers must not report it as failed; they
    can show the change as done and refresh the thread later. ``cause`` is the
    error of the failed re-read.
    """

    def __init__(self, thread_id: str, cause: GmailError) -> None:
        super().__init__("Gmail applied the change but the thread could not be re-read")
        self.thread_id = thread_id
        self.cause = cause
