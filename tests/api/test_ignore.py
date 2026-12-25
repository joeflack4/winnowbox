"""Ignoring an email: the ``ignored`` Gmail label, set and removed by the ordinary label change."""

from __future__ import annotations

from typing import Any

from app.gmail.fake import FakeGmail
from app.gmail.fixtures import THREAD_IDS
from tests.api.runhelpers import install_recorder, names_of
from tests.api.test_real_gmail import labels_in_gmail, real  # noqa: F401 - a fixture
from tests.api.test_threads import section
from tests.conftest import Wb
from tests.gmail.gmail_server import GmailServer

T = THREAD_IDS


async def ignore(wb: Wb, *thread_ids: str) -> tuple[str, dict[str, Any]]:
    """What the web app does: make the label (once), then add it."""
    made = await wb.post("/api/labels", {"name": "ignored"})
    assert made.status_code == 201, made.text
    label = made.json()
    assert label["groupable"] is False  # so it is never offered as a group or to Claude
    changed = await wb.post("/api/threads/labels", {"thread_ids": list(thread_ids), "add": [label["id"]], "remove": []})
    assert changed.status_code == 200, changed.text
    return label["id"], changed.json()["inbox_patch"]


async def test_ignore_skips_classify_all_and_stop_ignoring_removes_the_label(wb: Wb) -> None:
    plain, in_news = T["uncategorized_plain"], T["news"]
    label_id, patch = await ignore(wb, plain, in_news)
    assert "ignored" in names_of(wb, plain) and "news" in names_of(wb, in_news)  # other labels are kept
    last = patch["sections"][-1]
    assert (last["key"], last["kind"], set(last["thread_ids"])) == ("ignored", "ignored", {plain, in_news})
    elsewhere = [t for s in patch["sections"][:-1] for t in s["thread_ids"]]
    assert plain not in elsewhere and in_news not in elsewhere
    assert "ignored" not in patch["threads"][plain]["chips"]

    rec = install_recorder(wb)
    assert (await wb.post("/api/classify-all")).status_code == 202
    sent = {t.id for job in rec.jobs for t in job.threads}
    assert sent and plain not in sent

    stopped = await wb.post("/api/threads/labels", {"thread_ids": [plain], "add": [], "remove": [label_id]})
    assert stopped.status_code == 200 and "ignored" not in names_of(wb, plain)
    assert plain in section(stopped.json()["inbox_patch"], "uncategorized")["thread_ids"]


async def test_moving_an_ignored_email_to_a_group_stops_ignoring_it(wb: Wb) -> None:
    plain = T["uncategorized_plain"]
    await ignore(wb, plain)
    moved = await wb.post("/api/threads/move", {"thread_ids": [plain], "label_id": wb.lid("finance")})
    assert moved.status_code == 200
    assert "finance" in names_of(wb, plain) and "ignored" not in names_of(wb, plain)


async def test_ignored_reaches_gmail_and_survives_a_full_sync(
    real: tuple[Wb, FakeGmail, GmailServer],  # noqa: F811
) -> None:
    wb, backend, _ = real
    plain = T["uncategorized_plain"]
    await ignore(wb, plain)
    assert "ignored" in labels_in_gmail(backend, plain)
    assert (await wb.post("/api/sync", {"full": True})).status_code == 200
    inbox = (await wb.get("/api/inbox")).json()
    assert inbox["sections"][-1]["key"] == "ignored" and inbox["sections"][-1]["thread_ids"] == [plain]
