"""``FakeRunner``: demo mode. Answers with canned results after a short delay (guide section 4.9).

It never calls anything. ``get_run`` (service.py) completes a demo run through ``apply_run_result``
once ``now - run.created_at`` exceeds ``FAKE_RUNNER_DELAY_SECONDS``, the same path a callback takes.
"""

from __future__ import annotations

from app.domain.models import Run
from app.runner.base import (
    ClassifyItem,
    ClassifyResult,
    Delivery,
    JobSpec,
    OrganizeResult,
    Posting,
    PostingsResult,
    ProposalResult,
    RunnerStatus,
    RunResultPayload,
    SkillsResult,
    SkillsResultItem,
    StartResult,
)

FAKE_RUNNER_DELAY_SECONDS = 3
#: A base label that exists in the demo mailbox.
DEMO_LABEL = "news"

_DEMO_ORGANIZED = "- Topic\n  - Point one\n  - Point two"
_DEMO_POSTINGS = (
    Posting(1, "Demo Engineer", "https://jobs.example.com/p/1", "Example Co"),
    Posting(2, "Demo Analyst", "https://jobs.example.com/p/2", "Sample Inc"),
)
_DEMO_SKILLS = (
    SkillsResultItem("classify-emails", "Classify emails into labels"),
    SkillsResultItem("list-job-postings-from-email", "List the jobs in an email"),
)


class FakeRunner:
    """Starts nothing; the run is completed later from ``canned_result``."""

    name = "fake"

    def __init__(self, delivery: Delivery = "callback") -> None:
        self._delivery = delivery

    async def status(self) -> RunnerStatus:
        return RunnerStatus("demo", self._delivery)

    async def start(self, job: JobSpec) -> StartResult:
        return StartResult(session_url=None, status="running")

    def canned_result(self, run: Run) -> RunResultPayload:
        """The answer a good session would give for ``run``, chosen by its kind and skill."""
        if run.kind == "list_skills":
            return RunResultPayload("completed", result=SkillsResult(_DEMO_SKILLS))
        if run.kind == "propose_skill_update":
            return RunResultPayload("completed", result=ProposalResult(emailed=True))
        skill = run.skill or ""
        if skill.startswith("classify"):
            items = tuple(ClassifyItem(t, DEMO_LABEL, "demo") for t in run.thread_ids)
            return RunResultPayload("completed", result=ClassifyResult(items))
        if "organize" in skill:
            return RunResultPayload("completed", result=OrganizeResult(_DEMO_ORGANIZED))
        if "list-job-postings" in skill:
            return RunResultPayload("completed", result=PostingsResult(_DEMO_POSTINGS))
        if "apply-to-jobs" in skill:
            return RunResultPayload("completed")
        return RunResultPayload("completed")
