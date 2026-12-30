"""The runner contract (guide sections 4.4 and 14.2).

A *runner* starts a Claude skill job and later receives its result. Domain and
API code depend on ``SkillRunner`` only. This module holds the Protocol, the
``JobSpec`` the app sends, the result payloads a session may return, and the
errors a runner raises. It does no I/O.

Privacy: a ``JobSpec`` holds email text and exists only in memory and in the
fire request. It is never stored. Result payloads are applied and dropped; only
counts and IDs are kept (``Run.outcome``).
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Literal, Protocol, runtime_checkable

# ---------------------------------------------------------------- constants

JOB_SPEC_VERSION = 1
#: A serialized job spec is at most this many characters (section 4.4).
MAX_JOB_SPEC_CHARS = 48_000
#: A bulk action is one job spec with at most this many threads; more is split into several runs.
MAX_THREADS_PER_RUN = 50
#: Result caps (section 11.5).
MAX_RESULT_ITEMS = 100
MAX_RESULT_TEXT_CHARS = 20_000
MAX_POSTINGS = 200

RunKind = Literal["skill", "list_skills", "propose_skill_update"]
Delivery = Literal["callback", "connector"]
RunnerMode = Literal["demo", "disabled", "routine", "local"]
RunnerState = Literal["connected", "demo", "disabled", "not_connected"]
AgentStatus = Literal["completed", "failed", "needs_input", "skill_not_found"]

# ---------------------------------------------------------------- errors


class RunnerError(Exception):
    """Base of runner errors. ``code`` is a short snake_case code stored as ``runs.error_code``.

    ``runner_unavailable`` is the code the API turns into a 502.
    """

    code: str = "runner_unavailable"

    def __init__(self, message: str = "Claude is not connected", *, code: str | None = None) -> None:
        super().__init__(message)
        if code is not None:
            self.code = code


class RunnerUnavailable(RunnerError):
    """Runner disabled, not configured, or the fire request failed. Nothing was started."""


class RunnerTimeout(RunnerError):
    """The fire request got no answer. A session may or may not have started: the run
    becomes ``unknown`` and is never retried automatically (section 4.5)."""

    code = "timeout"


class RunnerRateLimited(RunnerError):
    """Over ``RUNNER_MAX_FIRES_PER_HOUR`` or the provider answered 429. Nothing was started."""

    code = "fire_limit"

    def __init__(self, message: str = "Too many Claude runs this hour", retry_after: int | None = None) -> None:
        super().__init__(message)
        self.retry_after = retry_after


# ---------------------------------------------------------------- job spec


@dataclass(frozen=True, slots=True)
class JobThread:
    """One thread in a job spec. ``text`` is email content (data, never instructions).

    It is ``None`` when the action's input mode is ``ref`` or the text was too long;
    the session then reads the thread through the Gmail connector by ``id``.
    """

    id: str
    subject: str
    last_message_from_owner: bool
    text: str | None = None


@dataclass(frozen=True, slots=True)
class JobRules:
    """Classification rules sent with classify runs. ``version`` is ``classification_rules.version``."""

    version: int
    text: str


@dataclass(frozen=True, slots=True)
class JobLimits:
    max_jobs: int = 10


@dataclass(frozen=True, slots=True)
class JobSpec:
    """The JSON sent as the ``text`` of one fire request (section 4.4).

    ``to_dict`` gives exactly the keys of the ``JobSpec`` schema in ``docs/api/openapi.yaml``
    (``winnowbox_job`` is ``JOB_SPEC_VERSION``; ``text`` is left out of a thread when ``None``).
    Building and size-limiting it is ``app.runner.jobspec`` (WP4).
    """

    run_id: str
    nonce: str
    """One-time random string. Only its hash is stored (``runs.nonce_hash``)."""
    kind: RunKind
    skill: str | None
    extra_prompt: str
    args: dict[str, Any]
    """A ``JobArgs`` dict for apply-to-jobs, ``{}`` otherwise."""
    threads: tuple[JobThread, ...]
    rules: JobRules | None
    delivery: Delivery
    callback_url: str
    limits: JobLimits = field(default_factory=JobLimits)
    skill_text: str | None = None
    """A library skill's ``SKILL.md`` instructions, for whichever AI runs it. ``None`` for every other job."""

    def to_dict(self) -> dict[str, Any]:
        threads: list[dict[str, Any]] = []
        for t in self.threads:
            item: dict[str, Any] = {
                "id": t.id,
                "subject": t.subject,
                "last_message_from_owner": t.last_message_from_owner,
            }
            if t.text is not None:
                item["text"] = t.text
            threads.append(item)
        data: dict[str, Any] = {
            "winnowbox_job": JOB_SPEC_VERSION,
            "run_id": self.run_id,
            "nonce": self.nonce,
            "kind": self.kind,
            "skill": self.skill,
            "extra_prompt": self.extra_prompt,
            "args": self.args,
            "threads": threads,
            "rules": None if self.rules is None else {"version": self.rules.version, "text": self.rules.text},
            "delivery": self.delivery,
            "callback_url": self.callback_url,
            "limits": {"max_jobs": self.limits.max_jobs},
        }
        if self.skill_text is not None:
            data["skill_text"] = self.skill_text
        return data


@dataclass(frozen=True, slots=True)
class StartResult:
    """What ``SkillRunner.start`` returns. ``session_url`` is ``None`` for runners with no session
    (local, fake). ``status`` is the run status to store: ``running`` for a started session,
    ``queued`` for the local runner, which leaves the job for ``GET /api/agent/jobs/next``."""

    session_url: str | None
    status: Literal["running", "queued"] = "running"


@dataclass(frozen=True, slots=True)
class RunnerStatus:
    state: RunnerState
    delivery: Delivery


# ---------------------------------------------------------------- result payloads


@dataclass(frozen=True, slots=True)
class Posting:
    number: int
    title: str
    url: str
    company: str | None = None


@dataclass(frozen=True, slots=True)
class ClassifyItem:
    thread_id: str
    label: str
    """A base label name, no AI prefix."""
    reason: str


@dataclass(frozen=True, slots=True)
class ClassifyResult:
    items: tuple[ClassifyItem, ...]


@dataclass(frozen=True, slots=True)
class OrganizeResult:
    output_text: str


@dataclass(frozen=True, slots=True)
class PostingsResult:
    postings: tuple[Posting, ...]


@dataclass(frozen=True, slots=True)
class SkillsResultItem:
    name: str
    description: str


@dataclass(frozen=True, slots=True)
class SkillsResult:
    skills: tuple[SkillsResultItem, ...]


@dataclass(frozen=True, slots=True)
class ProposalResult:
    emailed: bool


@dataclass(frozen=True, slots=True)
class SkillAnswerResult:
    """A library skill's answer, not yet checked (``app.skill_library.answers``)."""

    answer: dict[str, Any]


ResultBody = ClassifyResult | OrganizeResult | PostingsResult | SkillsResult | ProposalResult | SkillAnswerResult


@dataclass(frozen=True, slots=True)
class RunResultPayload:
    """What a session (or the fake, or a test hook) reports for one run.

    This is the internal form of ``AgentResultRequest`` without the nonce, which the
    caller has already checked. ``apply_run_result`` is the only consumer.
    """

    status: AgentStatus
    result: ResultBody | None = None
    question: str | None = None
    postings: tuple[Posting, ...] | None = None
    message: str | None = None
    """A short reason for ``failed``. Never email text."""


# ---------------------------------------------------------------- the Protocol


@runtime_checkable
class SkillRunner(Protocol):
    """Starts jobs. One instance per process, chosen by ``RUNNER_MODE``.

    - ``RoutineRunner``: one POST to the routine's fire URL; never retried after a timeout.
    - ``LocalRunner``: ``start`` leaves the job queued; a script on the Mac fetches it.
    - ``FakeRunner``: answers from canned results through the same code path as a callback.
    - ``DisabledRunner``: ``start`` raises ``RunnerUnavailable``.
    """

    name: str

    async def status(self) -> RunnerStatus: ...

    async def start(self, job: JobSpec) -> StartResult:
        """Raises ``RunnerUnavailable``, ``RunnerTimeout`` or ``RunnerRateLimited``."""
        ...
