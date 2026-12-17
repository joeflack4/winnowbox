"""The runner used when ``RUNNER_MODE=disabled`` or the secret is missing."""

from __future__ import annotations

from app.runner.base import Delivery, JobSpec, RunnerStatus, RunnerUnavailable, StartResult


class DisabledRunner:
    """``start`` always raises ``RunnerUnavailable``."""

    name = "disabled"

    def __init__(self, delivery: Delivery = "callback", *, configured: bool = False) -> None:
        self._delivery = delivery
        self._configured = configured

    async def status(self) -> RunnerStatus:
        # "not_connected" when a real runner was chosen but has no usable secret; else "disabled".
        return RunnerStatus("disabled" if not self._configured else "not_connected", self._delivery)

    async def start(self, job: JobSpec) -> StartResult:
        raise RunnerUnavailable("Claude is not connected")
