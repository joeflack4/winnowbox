"""Pydantic models of the wire contract in ``docs/api/openapi.yaml``.

The YAML is the source of truth. Every model here has the same name, the same
properties and the same required set as the schema of that name in the YAML;
``tests/test_contract.py`` fails when they drift. Route modules import these
models for request bodies and ``response_model``. Domain code does not.

Field constraints (lengths, ranges) mirror the YAML and are enforced on input.
Nullable-but-required fields have no default, so a response always lists them.
"""

from __future__ import annotations

from datetime import datetime
from typing import Annotated, Any, Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, StringConstraints

from app.runner.base import MAX_POSTINGS

# ---------------------------------------------------------------- shared base


class Model(BaseModel):
    """Base for response models. Extra input is ignored; output is by field name."""

    model_config = ConfigDict(populate_by_name=True)


class StrictModel(BaseModel):
    """Base for request bodies. Unknown properties are refused (``additionalProperties: false``)."""

    model_config = ConfigDict(extra="forbid", populate_by_name=True)


ThreadIdStr = Annotated[str, StringConstraints(min_length=1, max_length=128)]
ThreadIdList = Annotated[list[ThreadIdStr], Field(min_length=1, max_length=300)]
IconStr = Annotated[str, StringConstraints(pattern=r"^[a-z0-9]+(-[a-z0-9]+)*$", max_length=60)]
RecipientStr = Annotated[str, StringConstraints(min_length=3, max_length=320)]

# ---------------------------------------------------------------- enums

ErrorCode = Literal[
    "unauthorized",
    "invalid_credentials",
    "password_change_required",
    "signups_closed",
    "account_disabled",
    "bot_check_failed",
    "email_taken",
    "account_protected",
    "plan_active",
    "payments_closed",
    "payments_unavailable",
    "csrf_failed",
    "origin_not_allowed",
    "not_found",
    "already_answered",
    "validation_error",
    "idempotency_key_missing",
    "idempotency_key_reused",
    "idempotency_in_flight",
    "rate_limited",
    "fire_limit",
    "label_exists",
    "label_reserved",
    "action_locked",
    "action_not_allowed_here",
    "job_request_invalid",
    "duplicate_send",
    "run_not_active",
    "run_active",
    "result_invalid",
    "mail_not_loaded",
    "gmail_connect_refused",
    "gmail_connect_expired",
    "gmail_permission_missing",
    "gmail_in_use",
    "gmail_unavailable",
    "ai_key_refused",
    "ai_unavailable",
    "ai_sign_in_expired",
    "runner_unavailable",
    "internal_error",
]
Feature = Literal["inbox", "fresh_start"]
FEATURES: tuple[Feature, ...] = ("inbox", "fresh_start")
Mailbox = Literal["gmail", "sample", "not_connected"]
GmailMode = Literal["demo", "real"]
RunnerMode = Literal["demo", "disabled", "routine", "local"]
GmailState = Literal["connected", "demo", "not_connected", "disconnected"]
GmailConnectionState = Literal["not_connected", "connected", "needs_reconnect"]
RunnerState = Literal["connected", "demo", "disabled", "not_connected"]
Delivery = Literal["callback", "connector"]
SectionKind = Literal["uncategorized", "base", "ai", "ignored"]
OrganizeStage = Literal["run", "copy"]
SenderKind = Literal["other", "you_and", "to", "you"]
ThreadResultStatus = Literal["ok", "failed", "already_confirmed", "not_applicable"]
SendStatus = Literal["sent", "unknown"]
ActionKind = Literal["builtin", "skill"]
ActionHandler = Literal[
    "confirm_classification",
    "classify",
    "classify_all",
    "apply_to_jobs",
    "organize_hierarchy",
    "archive",
    "trash",
    "reply",
    "forward",
]
InputMode = Literal["ref", "last_message", "full_thread"]
JobMode = Literal["full", "step"]
RunKind = Literal["skill", "list_skills", "propose_skill_update"]
RunStatus = Literal[
    "queued", "firing", "running", "needs_input", "applying", "completed", "failed", "unknown", "cancelled"
]
SkillSource = Literal["seed", "runner", "typed"]
AgentStatus = Literal["completed", "failed", "needs_input", "skill_not_found"]
GmailOp = Literal[
    "profile",
    "list_labels",
    "create_label",
    "rename_label",
    "delete_label",
    "list_inbox_thread_ids",
    "list_unlabelled_thread_ids",
    "get_thread",
    "get_message",
    "inline_image",
    "modify_thread",
    "trash_thread",
    "send",
    "history_since",
]
GmailFailure = Literal["auth", "rate_limited", "not_found", "unavailable", "label_exists", "history_expired"]

# ---------------------------------------------------------------- errors, health, session


class ErrorBody(Model):
    code: ErrorCode
    message: str


class ErrorResponse(Model):
    error: ErrorBody


class Health(Model):
    ok: Literal[True]


class LoginRequest(StrictModel):
    email: Annotated[str, StringConstraints(min_length=1, max_length=254)]
    password: Annotated[str, StringConstraints(min_length=1, max_length=256)]


NewPassword = Annotated[str, StringConstraints(min_length=10, max_length=200)]
FeatureList = Annotated[list[Feature], Field(min_length=1, max_length=2)]


class SignupRequest(StrictModel):
    email: Annotated[str, StringConstraints(min_length=3, max_length=254)]
    password: NewPassword
    features: FeatureList
    turnstile_token: Annotated[str, StringConstraints(max_length=2048)] | None = None


class PasswordChange(StrictModel):
    current_password: Annotated[str, StringConstraints(min_length=1, max_length=256)]
    new_password: NewPassword


class AccountPatch(StrictModel):
    features: FeatureList


class AccountUser(Model):
    email: str
    is_owner: bool
    features: list[Feature]
    must_change_password: bool
    mailbox: Mailbox
    has_password: bool


class AccountDelete(StrictModel):
    """``password`` for an account that has one, else ``confirm_email``."""

    password: Annotated[str, StringConstraints(min_length=1, max_length=256)] | None = None
    confirm_email: Annotated[str, StringConstraints(min_length=1, max_length=254)] | None = None


class AccountExport(Model):
    exported_at: datetime
    has_password: bool
    tables: dict[str, list[dict[str, Any]]]


class PublicConfig(Model):
    signups_open: bool
    google_sign_in: bool
    turnstile_site_key: str | None


class OwnerAccount(Model):
    id: UUID
    email: str
    is_owner: bool
    features: list[Feature]
    created_at: datetime
    last_sign_in_at: datetime | None
    fresh_start_used: int
    fresh_start_limit: int
    enabled: bool


class OwnerAccounts(Model):
    items: list[OwnerAccount]
    total: int


class OwnerAccountState(Model):
    id: UUID
    enabled: bool


class OwnerAccountPatch(StrictModel):
    enabled: bool


class GmailConnection(Model):
    """A person's own Gmail. ``available``: connecting is possible for them."""

    available: bool
    state: GmailConnectionState
    address: str | None
    connected_at: datetime | None
    #: The deployment's own mailbox, set up with scripts/gmail_connect.py. It can be disconnected, not connected here.
    owner: bool = False
    #: The owner's key is for another address than what is stored came from: they are asked what to do.
    different_mailbox: bool = False


class GmailDifferentMailbox(StrictModel):
    #: False: it is the same mailbox with a new address, so everything saved is kept.
    delete_saved: bool


class GmailConnectionStart(Model):
    url: str


class GmailConnectionFinish(StrictModel):
    """What Google added to the callback address: ``code``, or ``error`` when it was refused."""

    state: Annotated[str, StringConstraints(min_length=1, max_length=200)]
    code: Annotated[str, StringConstraints(min_length=1, max_length=2048)] | None = None
    error: Annotated[str, StringConstraints(min_length=1, max_length=200)] | None = None


class GmailDisconnected(Model):
    revoked: bool


class SessionMode(Model):
    gmail: GmailMode
    runner: RunnerMode


class SessionInfo(Model):
    csrf_token: str
    mode: SessionMode
    app_version: str
    #: Changes when another mailbox is connected, or none: what a browser shows of the one before is then dropped.
    mailbox_id: str | None
    user: AccountUser


class GmailStatus(Model):
    state: GmailState


class RunnerStatusBody(Model):
    state: RunnerState
    delivery: Delivery


class SyncStatus(Model):
    synced_at: datetime | None
    complete: bool


class ClassifyStatus(Model):
    """Who Classify asks for this person, and why it can't run when it can't."""

    by: Literal["default", "ai", "blocked"]
    """``default``: as the runner says (Claude, or the sample's stand-in). ``ai``: the AI the person chose."""
    name: str | None = None
    ai: str | None = None  # what a click sends back, so that it goes to the AI shown or nowhere
    reason: str | None = None  # why Classify on chosen emails can't run
    all_reason: str | None = None  # why Classify all can't


class Status(Model):
    classify: ClassifyStatus | None = None
    gmail: GmailStatus
    runner: RunnerStatusBody
    sync: SyncStatus


# ---------------------------------------------------------------- inbox


class Label(Model):
    id: str
    name: str
    is_ai: bool
    base_name: str
    groupable: bool


class Section(Model):
    key: str
    kind: SectionKind
    label_id: str | None
    title: str
    thread_ids: list[str]
    action_ids: list[UUID]


class ThreadSummary(Model):
    id: str
    subject: str
    sender: str
    last_date: datetime
    label_ids: list[str]
    chips: list[str]
    organize_stage: OrganizeStage
    sender_kind: SenderKind = "other"
    counterpart: str | None = None  # the address behind you_and and to
    organize_text: str | None = None  # omitted unless the stage is copy
    orders_ai: bool = False  # sender or subject seems to give orders to an AI (the text is checked when run)


class RunSummary(Model):
    id: str
    action_id: UUID | None
    kind: RunKind
    status: RunStatus
    thread_ids: list[str]
    session_url: str | None


class Inbox(Model):
    synced_at: datetime | None
    complete: bool
    labels: list[Label]
    sections: list[Section]
    threads: dict[str, ThreadSummary]
    active_runs: list[RunSummary]
    checkpoint: str | None = None


class InboxPatch(Model):
    labels: list[Label]
    sections: list[Section]
    threads: dict[str, ThreadSummary]
    removed_thread_ids: list[str]


class SyncRequest(StrictModel):
    full: bool = False
    checkpoint: Annotated[str, StringConstraints(max_length=1_900_000)] | None = None


class Progress(Model):
    done: Annotated[int, Field(ge=0)]
    total: Annotated[int, Field(ge=0)]


class SyncProgress(Model):
    progress: Progress


class Posting(Model):
    number: Annotated[int, Field(ge=1)]
    title: Annotated[str, StringConstraints(max_length=300)]
    company: Annotated[str, StringConstraints(max_length=300)] | None = None
    url: Annotated[str, StringConstraints(max_length=2048)]


class AgentPosting(Model):
    """A posting as an agent reports it. Lenient: ``url`` may be missing, null or ``link in email``; extra keys are ignored."""

    number: Annotated[int, Field(ge=1)] | None = None
    title: Annotated[str, StringConstraints(max_length=1000)]
    company: Annotated[str, StringConstraints(max_length=1000)] | None = None
    url: Annotated[str, StringConstraints(max_length=4096)] | None = None


class Attachment(Model):
    name: str
    mime_type: str
    size: Annotated[int, Field(ge=0)]


class FormattedBody(Model):
    html: str
    blocked_images: Annotated[int, Field(ge=0)]
    images_shown: bool
    sender: str | None
    sender_allowed: bool
    can_allow_sender: bool


class ImageSender(StrictModel):
    sender: Annotated[str, StringConstraints(min_length=3, max_length=320)]
    allowed: bool


class ThreadMessage(Model):
    id: str
    from_: str = Field(alias="from")
    to: list[str]
    cc: list[str]
    date: datetime
    from_owner: bool
    text: str
    quoted_text: str
    attachments: list[Attachment]
    formatted: FormattedBody | None = None
    formatted_skipped: bool = False


class ReplyDefaults(Model):
    to: list[str]
    cc: list[str]
    subject: str


class ThreadDetail(ThreadSummary):
    messages: list[ThreadMessage]
    reply_defaults: ReplyDefaults
    known_postings: list[Posting] | None


# ---------------------------------------------------------------- thread changes


class ThreadIdsRequest(StrictModel):
    thread_ids: ThreadIdList


class ChangeLabelsRequest(StrictModel):
    thread_ids: ThreadIdList
    add: Annotated[list[str], Field(max_length=20)]
    remove: Annotated[list[str], Field(max_length=20)]


class MoveRequest(StrictModel):
    thread_ids: ThreadIdList
    #: The group label to move to, or null for Uncategorized (every group label is removed).
    label_id: Annotated[str, StringConstraints(min_length=1, max_length=128)] | None


class ConfirmItem(StrictModel):
    thread_id: ThreadIdStr
    ai_label_id: Annotated[str, StringConstraints(min_length=1, max_length=128)]


class ConfirmRequest(StrictModel):
    items: Annotated[list[ConfirmItem], Field(min_length=1, max_length=300)]


class ThreadResult(Model):
    thread_id: str
    status: ThreadResultStatus
    error: str | None = None
    thread: ThreadSummary | None = None


class ThreadChanges(Model):
    results: list[ThreadResult]
    inbox_patch: InboxPatch


class ReplyRequest(StrictModel):
    to: Annotated[list[RecipientStr], Field(min_length=1, max_length=20)]
    cc: Annotated[list[RecipientStr], Field(max_length=20)]
    text: Annotated[str, StringConstraints(min_length=1, max_length=100000)]
    in_reply_to_message_id: Annotated[str, StringConstraints(min_length=1, max_length=128)]


class ForwardRequest(StrictModel):
    to: Annotated[list[RecipientStr], Field(min_length=1, max_length=20)]
    cc: Annotated[list[RecipientStr], Field(max_length=20)]
    text: Annotated[str, StringConstraints(max_length=100000)]
    message_id: Annotated[str, StringConstraints(min_length=1, max_length=128)]


class SendResult(Model):
    status: SendStatus
    message_id: str | None
    thread: ThreadSummary | None


class LabelNameRequest(StrictModel):
    name: Annotated[str, StringConstraints(min_length=1, max_length=100)]


# ---------------------------------------------------------------- actions and runs


class VisibilityAll(StrictModel):
    type: Literal["all"]


class VisibilityUncategorized(StrictModel):
    type: Literal["uncategorized"]


class VisibilityLabelPrefix(StrictModel):
    type: Literal["label_prefix"]
    prefix: Annotated[str, StringConstraints(min_length=1, max_length=100)]


class VisibilityAi(StrictModel):
    type: Literal["ai"]


class VisibilityTopBar(StrictModel):
    type: Literal["top_bar"]


Visibility = Annotated[
    VisibilityAll | VisibilityUncategorized | VisibilityLabelPrefix | VisibilityAi | VisibilityTopBar,
    Field(discriminator="type"),
]


class Action(Model):
    id: UUID
    key: str | None
    label: str
    icon: str
    kind: ActionKind
    handler: ActionHandler | None
    skill: str | None
    extra_prompt: str
    input_mode: InputMode
    visibility: Visibility
    locked: bool
    draft: bool
    forced: bool
    position: int
    together: bool
    per_call_limit: int


class ActionInput(StrictModel):
    label: Annotated[str, StringConstraints(min_length=1, max_length=60)]
    icon: IconStr
    skill: Annotated[str, StringConstraints(max_length=200)] | None
    extra_prompt: Annotated[str, StringConstraints(max_length=4000)]
    input_mode: InputMode
    visibility: Visibility
    draft: bool
    together: bool = True


class ActionPatch(StrictModel):
    label: Annotated[str, StringConstraints(min_length=1, max_length=60)] | None = None
    icon: IconStr | None = None
    skill: Annotated[str, StringConstraints(max_length=200)] | None = None
    extra_prompt: Annotated[str, StringConstraints(max_length=4000)] | None = None
    input_mode: InputMode | None = None
    visibility: Visibility | None = None
    draft: bool | None = None
    together: bool | None = None
    # Use ``model_fields_set`` to tell "omitted" from an explicit null (``skill`` may be cleared).


class ActionOrderRequest(StrictModel):
    ids: list[UUID]


class JobArgs(StrictModel):
    mode: JobMode
    step: Annotated[str, StringConstraints(max_length=100)] | None = None
    jobs: (
        Annotated[list[Annotated[str, StringConstraints(min_length=1, max_length=300)]], Field(max_length=50)] | None
    ) = None
    threshold: Annotated[int, Field(ge=1, le=10)] | None = None


class RunActionRequest(StrictModel):
    thread_ids: ThreadIdList
    section_key: Annotated[str, StringConstraints(min_length=1, max_length=128)]
    args: JobArgs | None = None
    #: A repeat for the emails that are left: ``RunsStarted.ai`` of the first answer, so that the rest goes to the
    #: same AI or nowhere.
    ai: Annotated[str, StringConstraints(max_length=200)] | None = None
    #: The page can ask a model on the person's computer (``RunsStarted.local_job``). Classify on one needs it said.
    asks_local: bool = False


class ClassifyAllRequest(StrictModel):
    #: Threads an earlier request of the same click dealt with or did not start: not read again.
    skip_thread_ids: Annotated[list[ThreadIdStr], Field(max_length=5000)] = []
    #: As in ``RunActionRequest``.
    ai: Annotated[str, StringConstraints(max_length=200)] | None = None
    asks_local: bool = False


class RunError(Model):
    code: str
    message: str


class RunOutcome(Model):
    applied: Annotated[int, Field(ge=0)]
    failed: Annotated[int, Field(ge=0)]
    skipped: Annotated[int, Field(ge=0)]


SkillAnswerType = Literal["text", "list", "calendar", "table", "reply_draft"]
SkillReads = Literal["email", "conversation", "selected_emails", "selected_conversations"]


class AnswerItem(Model):
    thread_id: str
    text: str
    due: str | None = None
    unsure: bool = False


class AnswerEntry(Model):
    thread_id: str
    title: str
    date: str
    time: str | None = None
    location: str | None = None
    quote: str


class AnswerRow(Model):
    thread_id: str
    cells: list[str]


class SkillAnswer(Model):
    """A library skill's checked answer. Which of the optional fields are there follows ``type``."""

    type: SkillAnswerType
    read: Annotated[int, Field(ge=0)]
    flagged_thread_ids: list[str]
    example: bool = False
    no_example_thread_ids: list[str] = []
    unchecked_thread_ids: list[str] = []
    cut_thread_ids: list[str] = []
    left_out_thread_ids: list[str] = []
    more_entries: Annotated[int, Field(ge=0)] = 0
    unanswered_thread_ids: list[str] = []
    text: str | None = None
    items: list[AnswerItem] | None = None
    entries: list[AnswerEntry] | None = None
    columns: list[str] | None = None
    rows: list[AnswerRow] | None = None
    thread_id: str | None = None
    body: str | None = None


class LibrarySkill(Model):
    slug: str
    button: str
    description: str
    instructions: str
    reads: SkillReads
    changes: list[str]
    answer: SkillAnswerType
    reads_words: str
    changes_words: str
    answer_words: str
    action_id: UUID | None


class SkillLibrary(Model):
    skills: list[LibrarySkill]
    can_run: bool
    ai_service: str | None
    ai_passes_on: bool
    ai: str


class SampleEmail(Model):
    thread_id: str
    sender: str
    subject: str


class SkillTrial(Model):
    emails: list[SampleEmail]
    answer: SkillAnswer


class Run(RunSummary):
    thread_subjects: list[str | None] = []
    skill: str | None
    question: str | None
    postings: list[Posting] | None
    outcome: RunOutcome | None
    error: RunError | None
    answer: SkillAnswer | None = None
    answer_not_kept: bool = False
    created_at: datetime
    updated_at: datetime
    finished_at: datetime | None


class LocalRequest(Model):
    system: str
    user: str
    answer_schema: dict[str, Any]
    max_tokens: int


class LocalEmail(Model):
    thread_id: str
    subject: str


class LocalJob(Model):
    """One job for a model on the person's computer. It holds email text: it is in one response and nowhere else."""

    id: UUID
    request: LocalRequest
    emails: list[LocalEmail]
    apart: bool = False  # Classify: email that gives orders, one sender's. A bad answer says little about the model


class RunsStarted(Model):
    runs: list[Run]
    archived: list[ThreadResult]
    inbox_patch: InboxPatch
    remaining: Annotated[int, Field(ge=0)]
    answers: dict[str, SkillAnswer] | None = None  # by run id: what a model answered just now. Never stored
    ai: str | None = None  # library skills and Classify: who answered
    held_thread_ids: list[str] = []  # seem to give orders to an AI, and too many such runs are active already
    local_job: LocalJob | None = None  # what the page asks the model on the person's computer. Never stored
    unsorted_thread_ids: list[str] = []  # Classify on a chosen AI: asked about, and given no label
    retry_thread_ids: list[str] = []  # in a call that gave nothing usable: ask again, one at a time


class SkillInfo(Model):
    name: str
    description: str
    source: SkillSource


class SkillList(Model):
    skills: list[SkillInfo]
    refreshed_at: datetime | None


class PipelineStep(Model):
    position: int
    key: str
    label: str
    skill: str | None


# ---------------------------------------------------------------- settings and classification


class Settings(Model):
    label_order: list[str]
    non_group_prefixes: list[str]
    non_group_names: list[str]
    ai_prefix: str
    row_buttons: int
    runner_max_fires_per_hour: int
    runner_max_concurrent_runs: int
    keep_mail_on_server: bool
    help_assistant: bool


_Name100 = Annotated[str, StringConstraints(min_length=1, max_length=100)]


class SettingsPatch(StrictModel):
    label_order: Annotated[list[_Name100], Field(max_length=500)] | None = None
    non_group_prefixes: Annotated[list[_Name100], Field(max_length=100)] | None = None
    non_group_names: Annotated[list[_Name100], Field(max_length=500)] | None = None
    row_buttons: Annotated[int, Field(ge=1, le=10, strict=True)] | None = None
    runner_max_fires_per_hour: Annotated[int, Field(ge=1, le=10000, strict=True)] | None = None
    runner_max_concurrent_runs: Annotated[int, Field(ge=1, le=100, strict=True)] | None = None
    keep_mail_on_server: Annotated[bool, Field(strict=True)] | None = None
    help_assistant: Annotated[bool, Field(strict=True)] | None = None


class Category(StrictModel):
    label: _Name100
    description: Annotated[str, StringConstraints(max_length=1000)]
    keywords: Annotated[list[Annotated[str, StringConstraints(max_length=100)]], Field(max_length=50)]
    examples: Annotated[list[Annotated[str, StringConstraints(max_length=500)]], Field(max_length=20)]


class ClassificationInput(StrictModel):
    general: Annotated[str, StringConstraints(max_length=8000)]
    categories: Annotated[list[Category], Field(max_length=100)]
    archive_done: bool
    allow_new_labels: bool


class Classification(ClassificationInput):
    # Served as a response only, so extra input never reaches it; inherits the editable fields.
    version: Annotated[int, Field(ge=1)]
    skill_synced_version: Annotated[int, Field(ge=0)]
    preview: str


# ---------------------------------------------------------------- agent API


class ClassifyItem(StrictModel):
    thread_id: ThreadIdStr
    label: _Name100
    reason: Annotated[str, StringConstraints(max_length=500)]


class ClassifyResult(StrictModel):
    items: Annotated[list[ClassifyItem], Field(max_length=100)]


class OrganizeResult(StrictModel):
    output_text: Annotated[str, StringConstraints(max_length=20000)]


class PostingsResult(StrictModel):
    postings: Annotated[list[AgentPosting], Field(max_length=MAX_POSTINGS)]


class SkillsResultItem(StrictModel):
    name: Annotated[str, StringConstraints(min_length=1, max_length=200)]
    description: Annotated[str, StringConstraints(max_length=1000)]


class SkillsResult(StrictModel):
    skills: Annotated[list[SkillsResultItem], Field(max_length=200)]


class ProposalResult(StrictModel):
    emailed: bool


class SkillAnswerResult(StrictModel):
    """A library skill's answer. Its fields are checked against the skill's answer type."""

    answer: dict[str, Any]


AgentResult = ClassifyResult | OrganizeResult | PostingsResult | SkillsResult | ProposalResult | SkillAnswerResult


class AgentResultRequest(StrictModel):
    nonce: Annotated[str, StringConstraints(min_length=1, max_length=200)]
    status: AgentStatus
    result: AgentResult | None = None
    question: Annotated[str, StringConstraints(max_length=2000)] | None = None
    postings: Annotated[list[AgentPosting], Field(max_length=MAX_POSTINGS)] | None = None
    message: Annotated[str, StringConstraints(max_length=500)] | None = None


class JobThread(Model):
    id: str
    subject: str
    last_message_from_owner: bool
    text: str | None = None  # omitted when too long


class JobRules(Model):
    version: int
    text: str


class JobLimits(Model):
    max_jobs: int


class JobSpec(Model):
    winnowbox_job: Literal[1]
    run_id: str
    nonce: str
    kind: RunKind
    skill: str | None
    extra_prompt: str
    args: dict[str, Any]
    threads: Annotated[list[JobThread], Field(max_length=50)]
    rules: JobRules | None
    delivery: Delivery
    callback_url: str
    limits: JobLimits
    skill_text: str | None = None  # library skills only


# ---------------------------------------------------------------- Fresh Start

FreshStartScope = Literal["inbox", "all_mail"]
FreshStartDepth = Literal["headers", "bodies"]
FreshStartStatus = Literal["collecting", "pass1", "pass2", "paused", "ready", "cancelled", "failed"]
PauseReason = Literal[
    "demo_limit", "daily_limit", "out_of_credit", "busy", "provider_down", "not_configured", "ai_changed"
]
ProposalStatus = Literal["proposed", "unclear", "applied", "rejected", "failed"]
Confidence = Literal["high", "medium", "low"]


class PresetLabel(Model):
    key: str
    name: str
    description: str
    default_on: bool
    existing_label: str | None


class FreshStartProvider(Model):
    id: str
    name: str
    model: str
    passes_on: bool


class FreshStartDemo(Model):
    limit: int
    used: int
    remaining: int


class FreshStartRunRequest(StrictModel):
    limit: Annotated[int, Field(ge=1, le=3000, strict=True)]
    scope: FreshStartScope
    depth: FreshStartDepth
    presets: Annotated[list[Annotated[str, StringConstraints(min_length=1, max_length=60)]], Field(max_length=50)]
    newsletters_by_header: Annotated[bool, Field(strict=True)] = False
    #: ``FreshStartProvider.id`` as the page showed it: when someone else would read by now, nothing is started.
    ai: Annotated[str, StringConstraints(max_length=200)] | None = None


class FreshStartAiConfirm(StrictModel):
    ai: Annotated[str, StringConstraints(min_length=1, max_length=200)]


class FreshStartRun(Model):
    id: UUID
    status: FreshStartStatus
    scope: FreshStartScope
    depth: FreshStartDepth
    requested: int
    total: int
    processed: int
    pass1_done: int
    pass2_total: int
    pass2_done: int
    proposed: int
    unclear: int
    approved: int
    rejected: int
    pause_reason: PauseReason | None
    ai: str | None
    created_at: datetime
    finished_at: datetime | None


class FreshStartOverview(Model):
    mailbox: Literal["gmail", "sample", "not_connected"]
    unlabelled_count: int | None
    ai_available: bool
    own_ai: bool
    local_ai: bool = False
    hosted_ai: bool
    limited: bool
    """Whether ``demo`` applies."""
    provider: FreshStartProvider
    demo: FreshStartDemo
    max_per_run: int
    presets: list[PresetLabel]
    existing_labels: list[str]
    latest_run: FreshStartRun | None
    expired_run: bool = False
    """The person's last run was deleted because of its age."""


class Proposal(Model):
    id: UUID
    thread_id: str
    sender: str
    subject: str
    date: datetime
    label: str | None
    is_new_label: bool
    confidence: Confidence | None
    read: FreshStartDepth
    status: ProposalStatus
    suspicious: bool
    sender_key: str
    by_header: bool
    learned: bool


class ProposalBands(Model):
    high: int
    medium: int
    low: int
    high_flagged: int


class ProposalGroup(Model):
    label: str
    is_new_label: bool
    count: int
    high_confidence: int
    flagged: int


class ProposalText(Model):
    text: str


class ProposalPage(Model):
    items: list[Proposal]
    next_cursor: str | None
    groups: list[ProposalGroup]
    bands: ProposalBands


class DecideItem(StrictModel):
    proposal_id: UUID
    label: _Name100 | None = None
    checked: Annotated[bool, Field(strict=True)] = False


class DecideRequest(StrictModel):
    decision: Literal["approve", "reject"]
    items: Annotated[list[DecideItem], Field(min_length=1, max_length=100)]
    archive: Annotated[bool, Field(strict=True)] = False
    approval_id: UUID | None = None


class SenderDecideRequest(StrictModel):
    proposal_id: UUID
    label: _Name100
    archive: Annotated[bool, Field(strict=True)] = False
    approval_id: UUID | None = None


class DecideItemResult(Model):
    proposal_id: UUID
    status: ProposalStatus
    error: str | None = None
    note: str | None = None


class DecideResult(Model):
    results: list[DecideItemResult]
    created_labels: list[str]
    reproposed: int
    remaining: int
    left_out: int


class Approval(Model):
    id: UUID
    created_at: datetime
    emails: int
    archived: int
    labels: list[str]


class ApprovalList(Model):
    items: list[Approval]


class UndoResult(Model):
    results: list[DecideItemResult]
    remaining: int


# ---------------------------------------------------------------- people's own AI accounts

#: Who answers a person's skills and Fresh Start. "local" and "hosted" can't be chosen yet.
AiMode = Literal["none", "own", "local", "hosted"]
AiProblem = Literal["bad_key", "out_of_credit", "busy", "down", "model_refused", "bad_answer"]
#: Whose mail the person has here, and whether an AI may read it.
AiMail = Literal["owner", "sample", "connected_off", "connected_clicks", "connected_all"]
ProviderKey = Annotated[str, StringConstraints(pattern=r"^[a-z]{1,30}$")]
ModelName = Annotated[str, StringConstraints(min_length=1, max_length=120)]


class AiProvider(Model):
    key: str
    name: str
    models: list[str]
    data_note: str
    key_url: str
    key_help: str
    passes_on: bool
    confirm: str | None
    sign_in: bool


class AiConnection(Model):
    provider: str
    last4: str
    model: str
    state: Literal["ok", "refused"]
    created_at: datetime


class AiSettings(Model):
    can_connect: bool
    mode: AiMode
    provider: str | None
    mail: AiMail
    #: The owner only: Classify runs on the chosen AI instead of Claude.
    classify_with_chosen: bool = False
    providers: list[AiProvider]
    connections: list[AiConnection]


#: Who reads this person's email now.
AiReader = Literal["nobody", "built_in", "deployment", "own", "local", "hosted"]


class AiHosted(Model):
    """Winnowbox's hosted AI for this person, and who reads their email now. Money is in millionths of a dollar."""

    available: bool
    unavailable_reason: str | None
    on: bool
    """Chosen. With ``needs_agreement`` nothing is sent until they agree again."""
    needs_agreement: bool
    version: str
    statement: str
    agreed_at: datetime | None
    model: str
    model_company: str
    reader: AiReader
    recipients: list[str]
    mail: AiMail
    unlimited: bool
    daily_limit_micro_usd: int
    used_micro_usd: int
    everyone_used_up: bool
    typical_action_micro_usd: int
    typical_action_emails: int
    typical_action_email_chars: int
    actions_per_day: int
    actions_left: int
    resets_at: datetime


class AiHostedRequest(StrictModel):
    on: Annotated[bool, Field(strict=True)]
    version: Annotated[str, StringConstraints(max_length=200)] | None = None
    """The text agreed to: needed to switch on."""


class AiKeyRequest(StrictModel):
    key: Annotated[str, StringConstraints(min_length=1, max_length=500)]
    model: ModelName | None = None
    confirmed: Annotated[bool, Field(strict=True)] = False


class AiModelRequest(StrictModel):
    model: ModelName


class AiChoiceRequest(StrictModel):
    mode: AiMode
    provider: ProviderKey | None = None


class AiClassifyRequest(StrictModel):
    chosen: Annotated[bool, Field(strict=True)]


class AiTestResult(Model):
    ok: bool
    problem: AiProblem | None


class AiSignInStart(Model):
    url: str


class AiSignInFinish(StrictModel):
    state: Annotated[str, StringConstraints(min_length=1, max_length=200)]
    code: Annotated[str, StringConstraints(min_length=1, max_length=2000)]


# ---------------------------------------------------------------- test hooks


class FailNextRequest(StrictModel):
    op: GmailOp
    error: GmailFailure


class AddMessageRequest(StrictModel):
    thread_id: ThreadIdStr
    from_owner: bool
    text: Annotated[str, StringConstraints(max_length=100000)]
    subject: Annotated[str, StringConstraints(max_length=300)] | None = None
    label_names: list[str] | None = None


class AddMessageResult(Model):
    thread_id: str
    message_id: str


class RunnerCompleteRequest(StrictModel):
    run_id: str
    status: AgentStatus = "completed"
    result: AgentResult | None = None
    question: str | None = None
    postings: list[AgentPosting] | None = None


class ClockRequest(StrictModel):
    now: datetime | None


# ---------------------------------------------------------------- plans and payment

PlanId = Literal["free", "plus", "pro"]
PaymentsMode = Literal["off", "standin", "test", "live"]
PlanState = Literal["free", "paid", "pending", "problem"]


class Plan(Model):
    id: PlanId
    name: str
    usd_per_month: int
    for_whom: str
    includes: list[str]


class CurrentPlan(Model):
    plan: PlanId
    state: PlanState
    renews_at: datetime | None
    ends_at: datetime | None


class BillingInfo(Model):
    payments: PaymentsMode
    prices_are_examples: bool
    plans: list[Plan]
    current: CurrentPlan


class CheckoutRequest(StrictModel):
    plan: PlanId


class PageAddress(Model):
    url: str


# ---------------------------------------------------------------- a model on the person's own computer


class LocalAnswerRequest(StrictModel):
    text: Annotated[str, StringConstraints(max_length=200_000)]


class LocalCancelRequest(StrictModel):
    reason: Literal["cancelled", "failed", "unusable"]


class LocalResult(Model):
    started: RunsStarted | None = None
    fresh_start: FreshStartRun | None = None


class LocalStep(Model):
    run: FreshStartRun
    job: LocalJob | None = None
