"""Routes: the skill gallery (browse, try on made-up mail, add as a button)."""

from __future__ import annotations

from fastapi import Request, Response

from app import skill_library
from app.ai.local import LocalProvider
from app.api import schemas as s
from app.api.common import Cfg, Conn, IdemKey, answer, idempotent, session_router, stored
from app.api.runflow import can_run_library
from app.api.skill_runs import model_runner, who_label
from app.api.views import action_view
from app.core.errors import ApiError
from app.core.idempotency import StoredResponse
from app.core.stores import create_action, list_actions
from app.gmail.fixtures import fixture_threads
from app.skill_library.answers import check_answer
from app.skill_library.demo import SAMPLES, stand_in

router = session_router()

#: First key of the per-person advisory lock (the second is a hash of the person's id).
_ADD_LOCK = 745_204

_ICONS = {
    "text": "file-text",
    "list": "list-checks",
    "calendar": "calendar-check",
    "table": "layers",
    "reply_draft": "pencil",
}


def _skill(slug: str) -> skill_library.Skill:
    found = skill_library.LIBRARY.get(slug)
    if found is None:
        raise ApiError(404, "not_found", "No such skill")
    return found


@router.get("/skill-library", operation_id="getSkillLibrary", tags=["skills"], response_model=s.SkillLibrary)
async def browse(request: Request, conn: Conn, config: Cfg) -> Response:
    mine = {a.skill: a.id for a in await list_actions(conn) if not a.draft}
    skills = [
        s.LibrarySkill.model_validate(
            {
                "slug": k.slug,
                "button": k.button,
                "description": k.description,
                "instructions": k.instructions,
                "reads": k.reads,
                "changes": [],
                "answer": k.answer,
                "reads_words": k.reads_words,
                "changes_words": skill_library.CHANGES_NOTHING,
                "answer_words": skill_library.ANSWERS[k.answer],
                "action_id": mine.get(k.action_skill),
            }
        )
        for k in skill_library.LIBRARY.values()
    ]
    can_run = await can_run_library(request, config, conn)
    model = await model_runner(request, conn) if can_run else None
    # On the person's own computer no company is sent anything, so there is no company to name or to ask about.
    real = model is not None and not model.stand_in and model.provider.available
    real = real and model is not None and not isinstance(model.provider, LocalProvider)
    return answer(
        s.SkillLibrary(
            skills=skills,
            can_run=can_run,
            ai_service=model.provider.name if model is not None and real else None,
            ai_passes_on=model is not None and real and model.passes_on,
            ai=who_label(model),
        )
    )


@router.get(
    "/skill-library/{slug}/example", operation_id="getSkillExample", tags=["skills"], response_model=s.SkillTrial
)
async def example(slug: str) -> Response:
    """A made-up answer about made-up mail. Reads nothing of the person's and calls no model."""
    skill = _skill(slug)
    by_id = {t.id: t for t in fixture_threads()}
    threads = [by_id[t] for t in SAMPLES.get(skill.slug, ())][: skill.max_emails]
    ids = [t.id for t in threads]
    emails = [s.SampleEmail(thread_id=t.id, sender=t.messages[0].from_, subject=t.subject) for t in threads]
    checked = check_answer(skill.answer, stand_in(skill.slug, ids), ids)
    checked |= {"type": skill.answer, "read": len(ids), "example": True, "flagged_thread_ids": []}
    return answer(s.SkillTrial(emails=emails, answer=s.SkillAnswer.model_validate(checked)))


@router.post("/skill-library/{slug}/add", operation_id="addLibrarySkill", tags=["skills"], response_model=s.Action)
async def add(slug: str, request: Request, conn: Conn, config: Cfg, key: IdemKey = None) -> Response:
    """Add the skill as a button. Adding it again gives back the one already there."""

    async def handler() -> StoredResponse:
        skill = _skill(slug)
        if not await can_run_library(request, config, conn):
            raise ApiError(422, "action_not_allowed_here", "Library skills can't run with your current AI yet")
        # One at a time per person, so two clicks at once can't make two buttons.
        await conn.execute(
            "select pg_advisory_xact_lock(%s, hashtext(coalesce(current_setting('app.user_id', true), '')))",
            (_ADD_LOCK,),
        )
        existing = next((a for a in await list_actions(conn) if a.skill == skill.action_skill and not a.draft), None)
        if existing is not None:
            return stored(action_view(existing))
        data = s.ActionInput(
            label=skill.button,
            icon=_ICONS[skill.answer],
            skill=skill.action_skill,
            extra_prompt="",
            input_mode="full_thread" if skill.whole_conversation else "last_message",
            visibility=s.VisibilityAll(type="all"),
            draft=False,
        )
        return stored(action_view(await create_action(conn, data)))

    return await idempotent(request, conn, key, handler)
