"""The local runner: leaves the job queued for a script on the owner's Mac (guide section 14.2)."""

from __future__ import annotations

from app.runner.base import Delivery, JobSpec, RunnerStatus, StartResult


class LocalRunner:
    """``start`` does nothing; ``GET /api/agent/jobs/next`` hands the queued job out."""

    name = "local"

    def __init__(self, delivery: Delivery = "callback") -> None:
        self._delivery = delivery

    async def status(self) -> RunnerStatus:
        return RunnerStatus("connected", self._delivery)

    async def start(self, job: JobSpec) -> StartResult:
        return StartResult(session_url=None, status="queued")
