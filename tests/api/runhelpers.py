"""Helpers for the run tests: a recording runner, a frozen clock and small request wrappers."""

from __future__ import annotations

from datetime import timedelta
from typing import Any

from app.core import clock
from app.gmail.fixtures import THREAD_IDS
from app.runner.base import JobSpec, RunnerStatus, StartResult
from app.runner.fake import FakeRunner
from tests.conftest import Wb

T = THREAD_IDS


class Recorder(FakeRunner):
    """The fake runner that also remembers every job spec it was asked to start (specs hold mail text)."""

    def __init__(self, name: str = "fake", state: str = "demo") -> None:
        super().__init__("callback")
        self.name = name
        self.jobs: list[JobSpec] = []
        self._state = state

    async def status(self) -> RunnerStatus:
        return RunnerStatus(self._state, "callback")  # type: ignore[arg-type]

    async def start(self, job: JobSpec) -> StartResult:
        self.jobs.append(job)
        return StartResult(session_url="https://claude.example.com/session/1", status="running")


def install_recorder(wb: Wb, **kw: Any) -> Recorder:
    recorder = Recorder(**kw)
    wb.app.state.runner = recorder
    return recorder


def freeze() -> None:
    clock.set_now(clock.now())


def advance(seconds: float) -> None:
    clock.set_now(clock.now() + timedelta(seconds=seconds))


async def run_action(wb: Wb, key: str, thread_ids: list[str], section: str, **extra: Any) -> Any:
    action_id = await wb.action_id(key)
    return await wb.post(f"/api/actions/{action_id}/run", {"thread_ids": thread_ids, "section_key": section, **extra})


def names_of(wb: Wb, thread_id: str) -> set[str]:
    assert wb.gmail is not None
    by_id = {lb.id: lb.name for lb in wb.gmail._labels}
    return {by_id.get(i, i) for m in wb.gmail._threads[thread_id] for i in m.label_ids}
