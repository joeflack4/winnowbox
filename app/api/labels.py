"""Routes: Gmail labels (list, create, rename, delete). Owner: WP5.

Names are trimmed, 1 to 100 characters and unique ignoring case. A name that starts with the AI prefix
is reserved for the classifier: ``label_reserved``.
"""

from __future__ import annotations

import re

from fastapi import Request, Response

from app.api import schemas as s
from app.api.common import Cfg, Conn, Gm, IdemKey, answer, gmail_guard, idempotent, release, session_router, stored
from app.api.labelcache import refresh_label_cache
from app.api.views import label_view, labels_view
from app.core.errors import ApiError
from app.core.idempotency import StoredResponse
from app.core.stores import get_grouping_settings
from app.domain.models import GmailLabel, GroupingSettings
from app.gmail.base import GmailNotFound, LabelExists

router = session_router()

_CONTROL = re.compile(r"[\x00-\x1f\x7f-\x9f\u2028\u2029]")


def _clean_name(raw: str, settings: GroupingSettings) -> str:
    name = " ".join(raw.split()) if _CONTROL.search(raw) is None else ""
    if not name or len(name) > 100:
        raise ApiError(422, "validation_error", "A label name is 1 to 100 characters, on one line")
    if settings.ai_prefix and name.startswith(settings.ai_prefix):
        raise ApiError(422, "label_reserved", "Names that start with the AI prefix are reserved for the classifier")
    return name


def _user_label(labels: list[GmailLabel], label_id: str) -> GmailLabel:
    found = next((lb for lb in labels if lb.id == label_id and lb.type == "user"), None)
    if found is None:
        raise ApiError(404, "not_found", "No such label")
    return found


@router.get("/labels", operation_id="listLabels", tags=["labels"], response_model=list[s.Label])
async def list_labels(request: Request, conn: Conn, gmail: Gm) -> Response:
    """Your Gmail labels (user labels only), read from Gmail now."""
    settings = await get_grouping_settings(conn)
    await release(conn)
    with gmail_guard(request):
        labels = await gmail.list_labels()
    return answer(labels_view(labels, settings))


@router.post("/labels", operation_id="createLabel", tags=["labels"], status_code=201, response_model=s.Label)
async def create_label(
    request: Request, body: s.LabelNameRequest, conn: Conn, config: Cfg, gmail: Gm, key: IdemKey = None
) -> Response:
    async def handler() -> StoredResponse:
        settings = await get_grouping_settings(conn)
        name = _clean_name(body.name, settings)
        await release(conn)
        with gmail_guard(request):
            labels = await gmail.list_labels()
            if any(lb.name.casefold() == name.casefold() for lb in labels):
                raise ApiError(409, "label_exists", "A label with that name already exists")
            try:
                label = await gmail.create_label(name)
            except LabelExists:
                raise ApiError(409, "label_exists", "A label with that name already exists") from None
        await refresh_label_cache(conn, gmail, config)
        return stored(label_view(label, settings), 201)

    return await idempotent(request, conn, key, handler)


@router.patch("/labels/{id}", operation_id="renameLabel", tags=["labels"], response_model=s.Label)
async def rename_label(
    id: str,
    request: Request,
    body: s.LabelNameRequest,
    conn: Conn,
    config: Cfg,
    gmail: Gm,
    key: IdemKey = None,
) -> Response:
    async def handler() -> StoredResponse:
        settings = await get_grouping_settings(conn)
        name = _clean_name(body.name, settings)
        await release(conn)
        with gmail_guard(request):
            labels = await gmail.list_labels()
            current = _user_label(labels, id)
            if current.name.startswith(settings.ai_prefix):
                raise ApiError(422, "label_reserved", "AI labels are managed by the classifier")
            if any(lb.id != id and lb.name.casefold() == name.casefold() for lb in labels):
                raise ApiError(409, "label_exists", "A label with that name already exists")
            try:
                label = await gmail.rename_label(id, name)
            except LabelExists:
                raise ApiError(409, "label_exists", "A label with that name already exists") from None
            except GmailNotFound:
                raise ApiError(404, "not_found", "No such label") from None
        await refresh_label_cache(conn, gmail, config)
        return stored(label_view(label, settings))

    return await idempotent(request, conn, key, handler)


@router.delete("/labels/{id}", operation_id="deleteLabel", tags=["labels"], status_code=204, response_class=Response)
async def delete_label(
    id: str,
    request: Request,
    conn: Conn,
    config: Cfg,
    gmail: Gm,
    key: IdemKey = None,
) -> Response:
    async def handler() -> StoredResponse:
        await release(conn)
        with gmail_guard(request):
            _user_label(await gmail.list_labels(), id)
            try:
                await gmail.delete_label(id)
            except GmailNotFound:
                raise ApiError(404, "not_found", "No such label") from None
        await refresh_label_cache(conn, gmail, config)
        return StoredResponse(204, None)

    return await idempotent(request, conn, key, handler)
