"""Routes: classification rules, send to Claude, mark synced. Owner: WP5."""

from __future__ import annotations

from fastapi import Request, Response

from app.api import schemas as s
from app.api.common import Cfg, Conn, IdemKey, answer, gmail_of, idempotent, release, runner_of, session_router, stored
from app.api.labelcache import classify_labels
from app.api.views import run_view
from app.core import clock
from app.core.idempotency import StoredResponse
from app.core.stores import get_classification_rules, mark_classification_synced, put_classification_rules
from app.domain.classify import render_rules_text
from app.domain.models import ClassificationRules
from app.runner.service import start_runs

router = session_router()


def _view(rules: ClassificationRules, label_names: list[str]) -> s.Classification:
    return s.Classification(
        general=rules.general,
        categories=[
            s.Category(label=c.label, description=c.description, keywords=list(c.keywords), examples=list(c.examples))
            for c in rules.categories
        ],
        archive_done=rules.archive_done,
        allow_new_labels=rules.allow_new_labels,
        version=rules.version,
        skill_synced_version=rules.skill_synced_version,
        preview=render_rules_text(rules, label_names),
    )


@router.get(
    "/classification", operation_id="getClassification", tags=["classification"], response_model=s.Classification
)
async def get_classification(request: Request, conn: Conn, config: Cfg) -> Response:
    rules = await get_classification_rules(conn)
    return answer(_view(rules, await classify_labels(conn, gmail_of(request), config)))


@router.put(
    "/classification", operation_id="updateClassification", tags=["classification"], response_model=s.Classification
)
async def update_classification(
    request: Request, body: s.ClassificationInput, conn: Conn, config: Cfg, key: IdemKey = None
) -> Response:
    async def handler() -> StoredResponse:
        rules = await put_classification_rules(conn, body)
        return stored(_view(rules, await classify_labels(conn, gmail_of(request), config)))

    return await idempotent(request, conn, key, handler)


@router.post(
    "/classification/send-to-claude",
    operation_id="sendClassificationToClaude",
    tags=["classification"],
    status_code=202,
    response_model=s.Run,
)
async def send_to_claude(request: Request, conn: Conn, config: Cfg, key: IdemKey = None) -> Response:
    """Ask Claude to email the owner a proposed skill text for the saved rules."""

    async def handler() -> StoredResponse:
        rules = await get_classification_rules(conn)
        names = await classify_labels(conn, gmail_of(request), config)
        await release(conn)
        runs = await start_runs(
            conn,
            runner_of(request),
            kind="propose_skill_update",
            action=None,
            thread_ids=[],
            thread_inputs=[],
            args=None,
            rules=rules,
            config=config,
            now=clock.now(),
            label_names=names,
            gmail=gmail_of(request),
        )
        return stored(run_view(runs[0]), 202)

    return await idempotent(request, conn, key, handler)


@router.post(
    "/classification/mark-synced",
    operation_id="markClassificationSynced",
    tags=["classification"],
    response_model=s.Classification,
)
async def mark_synced(request: Request, conn: Conn, config: Cfg, key: IdemKey = None) -> Response:
    async def handler() -> StoredResponse:
        rules = await mark_classification_synced(conn)
        return stored(_view(rules, await classify_labels(conn, gmail_of(request), config)))

    return await idempotent(request, conn, key, handler)
