"""Routes: grouping settings (section order and non-group labels). Owner: WP5."""

from __future__ import annotations

from fastapi import Request, Response

from app.api import schemas as s
from app.api.common import Cfg, Conn, IdemKey, answer, idempotent, session_router, stored
from app.core import clock
from app.core.errors import ApiError
from app.core.idempotency import StoredResponse
from app.core.stores import (
    get_concurrency_cap,
    get_fire_cap,
    get_grouping_settings,
    get_help_assistant,
    set_help_assistant,
    update_grouping_settings,
)
from app.domain.models import GroupingSettings
from app.gmail.headerstore import StoreBusy, choose_store, keeps_on_server

router = session_router()


def _view(
    settings: GroupingSettings, fire_cap: int, concurrency_cap: int, on_server: bool, help_assistant: bool
) -> s.Settings:
    return s.Settings(
        label_order=list(settings.label_order),
        non_group_prefixes=list(settings.non_group_prefixes),
        non_group_names=list(settings.non_group_names),
        ai_prefix=settings.ai_prefix,
        row_buttons=settings.row_buttons,
        runner_max_fires_per_hour=fire_cap,
        runner_max_concurrent_runs=concurrency_cap,
        keep_mail_on_server=on_server,
        help_assistant=help_assistant,
    )


def _cleaned(values: list[str] | None) -> list[str] | None:
    """Trimmed entries; a blank one is refused."""
    if values is None:
        return None
    out = [v.strip() for v in values]
    if any(not v for v in out):
        raise ApiError(422, "validation_error", "Entries cannot be blank")
    return out


@router.get("/settings", operation_id="getSettings", tags=["settings"], response_model=s.Settings)
async def get_settings(conn: Conn, config: Cfg) -> Response:
    return answer(
        _view(
            await get_grouping_settings(conn),
            await get_fire_cap(conn, config),
            await get_concurrency_cap(conn, config),
            await keeps_on_server(conn),
            await get_help_assistant(conn),
        )
    )


@router.patch("/settings", operation_id="updateSettings", tags=["settings"], response_model=s.Settings)
async def update_settings(
    request: Request, body: s.SettingsPatch, conn: Conn, config: Cfg, key: IdemKey = None
) -> Response:
    async def handler() -> StoredResponse:
        if body.keep_mail_on_server and not request.state.user.is_owner:
            raise ApiError(422, "validation_error", "Only the owner can keep mail on the server")
        if body.keep_mail_on_server is not None:
            try:
                await choose_store(conn, on_server=body.keep_mail_on_server, now=clock.now())
            except StoreBusy:
                raise ApiError(
                    429, "rate_limited", "A sync is running. Try again in a moment.", headers={"Retry-After": "5"}
                ) from None
        if body.help_assistant is not None:
            await set_help_assistant(conn, body.help_assistant)
        updated = await update_grouping_settings(
            conn,
            label_order=_cleaned(body.label_order),
            non_group_prefixes=_cleaned(body.non_group_prefixes),
            non_group_names=_cleaned(body.non_group_names),
            row_buttons=body.row_buttons,
            runner_max_fires_per_hour=body.runner_max_fires_per_hour,
            runner_max_concurrent_runs=body.runner_max_concurrent_runs,
        )
        return stored(
            _view(
                updated,
                await get_fire_cap(conn, config),
                await get_concurrency_cap(conn, config),
                await keeps_on_server(conn),
                await get_help_assistant(conn),
            )
        )

    return await idempotent(request, conn, key, handler)
