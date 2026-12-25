# Internal interfaces

The functions one package writes and another calls. Names, modules and signatures here are **frozen** like the API: the owner implements exactly this, callers code against it, and a change needs the lead. Types come from `app/domain/models.py`, `app/gmail/base.py` and `app/runner/base.py` (all written in WP0). Private helpers are free.

Conventions:

- Everything is typed; `mypy --strict` runs on `app/`, `tests/`.
- **Pure** means no I/O, no clock, no randomness, no globals. `app/domain/*` is pure except where marked.
- Database access is `psycopg` 3, async, one `AsyncConnection` (called `conn`) per request with `row_factory=dict_row`. Functions that touch the database take `conn` first. No function commits behind the caller's back unless it says so.
- "Now" is always a `now: datetime` argument (timezone-aware UTC), taken from `app.core.clock.now()` by routes. Never call `datetime.now()` in domain, runner or gmail code.
- Nothing logs or stores message text, subjects, addresses or tokens.
- Tests for a module live in the owner's test folder (see the guide's work packages). Each owner also adds fixtures they need under their own folder; shared fixtures are `tests/pgfixtures.py` (database) and `app/gmail/fixtures.py` (mailbox).

## Transactions (exceptions to the one-commit-per-request rule)

A request that fails rolls back, so anything that must survive a failure, or be seen by a second request at the same time, commits by itself. These functions commit, and say so in their docstrings:

- `sign_in`, `sign_up`, `change_password`, `set_features` (`app/core/auth.py`): they open their own short system connections, so no route holds one while a password is hashed.
- Sign in with Google: the protocol (state, PKCE, code exchange, ID token check with Google's cached keys) is `app/core/google_signin.py`; who gets in is `sign_in_with_google` in `app/core/auth.py`; the two routes are `app/api/google.py`. Off without `Config.google_secrets`. An account is found by `users.google_sub`, never by its address.
- `run_idempotent`: commits the `running` row before calling `handler`, and the stored answer after it. If `handler` raises before any outside call could have happened, the row is removed so the owner can try again. If the outcome of a send or a run start is not known, the row stays and answers `unknown`.
- `start_runs`: commits each run as `queued`; `dispatch.drain` commits `firing` before the fire request, and the outcome after it. Two clicks at once must not create two active runs: enforce it in the database, not by checking first.
- `claim_run_for_result` and `apply_run_result`: commit the claim (`applying`) before any Gmail call, and the final status after it.
- `sync_inbox`: commits its progress at the end of each chunk. Two syncs at once must not corrupt the cache; the second one waits or returns the current progress.
- `write_through` and `refresh_threads` run after Gmail has already changed, so a later database error must never be reported as "Gmail did not change".

Never hold a database transaction or row lock open across a Gmail or Claude request.

## Owners

| Package | Owns |
|---|---|
| WP0 | repo root files, `docs/`, `app/main.py`, `app/api/schemas.py`, `app/domain/models.py`, `app/gmail/base.py`, `app/gmail/fixtures.py`, `app/runner/base.py`, `web/` scaffold, `web/src/api/types.ts`, `tests/pgfixtures.py`, root `conftest.py`, `tests/test_contract.py`, `tests/test_no_private_data.py` |
| WP1 | `app/core/*`, `migrations/*` |
| WP2 | `app/gmail/*` except `base.py`, `fixtures.py` |
| WP3 | `app/domain/*` except `models.py` |
| WP4 | `app/runner/*` except `base.py` |
| WP5 | `app/api/*` except `schemas.py`, `tests/api/*`, `tests/conftest.py` |
| WP6 | `web/src/app`, `web/src/api` (except `types.ts`), `web/src/components/ui`, `web/src/features/inbox`, `web/src/features/login`, `web/src/mocks` |
| WP7 | `web/src/features/thread`, `bulk`, `jobs` |
| WP8 | `web/src/features/actions`, `settings`, `classification` |

Nobody but WP0 edits `app/main.py`, `pyproject.toml`, `requirements*.txt`, `web/package.json`, `web/vite.config.ts`, `web/eslint.config.js`, `web/tsconfig.json`, `web/src/test/setup.ts` or `.github/workflows/ci.yml` (WP9 and WP10 add their own jobs). Need a dependency or a config change? Ask the lead.

## Core (WP1), `app/core/`

```python
# config.py
class Config(BaseSettings):          # pydantic-settings; env names below
    gmail_mode: Literal["demo", "real"]            # GMAIL_MODE, default "demo"
    runner_mode: Literal["demo", "disabled", "routine", "local"]   # RUNNER_MODE, default "demo"
    runner_delivery: Literal["callback", "connector"]              # RUNNER_DELIVERY, default "callback"
    database_url: str                              # DATABASE_URL
    public_base_url: str                           # PUBLIC_BASE_URL, used to build callback_url
    inbox_max_threads: int = 300                   # INBOX_MAX_THREADS
    run_timeout_minutes: int = 20                  # RUN_TIMEOUT_MINUTES
    runner_max_fires_per_hour: int = 600           # RUNNER_MAX_FIRES_PER_HOUR (fallback; the Settings value wins)
    runner_max_concurrent_runs: int = 5            # RUNNER_MAX_CONCURRENT_RUNS (fallback; the Settings value wins)
    test_hooks: bool = False                       # TEST_HOOKS=1
    # secrets (core, gmail, claude) arrive as parsed JSON from env or files; never printed
def load_config(env: Mapping[str, str] | None = None) -> Config      # raises on the mode rules of guide section 6
def get_config(request: Request) -> Config                            # FastAPI dependency, reads app.state.config

# lifecycle.py  (called by app/main.py's lifespan when the module exists)
async def startup(app: FastAPI) -> None     # load config, open pool, migrate, seed, build adapters; sets app.state.{config,pool,gmail,runner,clock}
async def shutdown(app: FastAPI) -> None

# clock.py
def now() -> datetime                        # real UTC time, or the test-hook time
def set_now(value: datetime | None) -> None  # test hook only

# db.py
async def get_conn(request: Request) -> AsyncIterator[AsyncConnection[dict[str, Any]]]   # dependency; commits on success, rolls back on error

# migrate.py / seed.py
async def migrate(conn: AsyncConnection[Any]) -> list[str]     # applied file names; advisory lock
async def seed(conn: AsyncConnection[Any]) -> None             # never overwrites (guide 7.3)

# stores (WP1): read and write the settings, actions, classification rules and skills tables
async def get_grouping_settings(conn) -> GroupingSettings
async def update_grouping_settings(conn, *, label_order=None, non_group_prefixes=None, non_group_names=None) -> GroupingSettings
async def list_actions(conn, *, include_deleted: bool = False) -> list[ActionDef]          # forced first, then position
async def get_action(conn, action_id: UUID) -> ActionDef | None
async def create_action(conn, data: ActionInput) -> ActionDef                               # data from app.api.schemas
async def update_action(conn, action_id: UUID, patch: ActionPatch) -> ActionDef             # raises ApiError action_locked
async def delete_action(conn, action_id: UUID) -> None                                      # soft delete; raises action_locked
async def reorder_actions(conn, ids: Sequence[UUID]) -> list[ActionDef]                     # raises ApiError validation_error
async def get_classification_rules(conn) -> ClassificationRules
async def put_classification_rules(conn, data: ClassificationInput) -> ClassificationRules  # version +1 when changed
async def mark_classification_synced(conn) -> ClassificationRules
async def list_skills(conn) -> tuple[list[SkillInfo], datetime | None]
async def upsert_skills(conn, skills: Sequence[tuple[str, str]], *, source: str, now: datetime) -> None
async def list_pipeline_steps(conn) -> list[PipelineStep]
# these live in app/core/stores.py (settings, actions, rules, skills, steps)

# auth.py / csrf.py
def hash_password(password: str) -> str
def verify_password(password: str, stored_hash: str) -> bool                  # constant time
async def require_session(request: Request) -> SessionData                    # dependency; raises ApiError unauthorized. SessionData(csrf_token: str)
async def require_csrf(request: Request, session: SessionData = Depends(require_session)) -> None   # token + Origin; raises csrf_failed / origin_not_allowed
async def require_agent(request: Request) -> None                             # bearer token vs hash; raises unauthorized
async def sign_in(db, config, *, address: str, email: str, password: str, now: datetime) -> str   # returns the session cookie's value; raises invalid_credentials or rate_limited (counters in the database)
def make_session_cookie(...) / clear_session_cookie(...)                       # owner's choice of internals

# idempotency.py
@dataclass(frozen=True) class StoredResponse: status_code: int; body: dict[str, Any] | None
async def run_idempotent(conn, *, key: UUID | None, route: str, request_body: bytes,
                         handler: Callable[[], Awaitable[StoredResponse]], now: datetime) -> StoredResponse
    # key None -> raises idempotency_key_missing. Same key+body -> first answer. In flight -> 409
    # idempotency_in_flight. Same key, other body -> 422 idempotency_key_reused. Bodies stored must contain no message text.

# errors.py
class ApiError(Exception): status_code: int; code: ErrorCode; message: str; headers: dict[str, str]
    def __init__(self, status_code: int, code: ErrorCode, message: str, *, headers: dict[str, str] | None = None) -> None
def install_error_handlers(app: FastAPI) -> None     # ApiError, validation (422 validation_error), HTTPException, unhandled (500 internal_error); no stack traces
```

## Gmail (WP2), `app/gmail/`

```python
# fake.py
class FakeGmail:    # implements GmailClient and FakeGmailControls from base.py
    def __init__(self, *, owner_address: str = OWNER_ADDRESS, clock: Callable[[], datetime]) -> None   # loads fixtures
# real.py
class RealGmail:    # implements GmailClient (httpx, google-auth, token bucket, backoff)
    def __init__(self, *, client_id: str, client_secret: str, refresh_token: str, address: str, http: httpx.AsyncClient | None = None) -> None
# ratelimit.py
class TokenBucket: ...   # 4,000 units a minute, injectable clock
# sync.py
async def read_snapshot(conn, gmail: GmailClient | None, *, mode: Literal["demo", "real"], now: datetime) -> InboxSnapshot
    # real: from threads_cache and labels_cache (no Gmail call). demo: from the fake mailbox in memory.
async def sync_inbox(conn, gmail: GmailClient, *, full: bool, mode: Literal["demo", "real"], now: datetime,
                     budget_seconds: float = 20.0, limit: int = 300) -> SyncOutcome
    # bounded chunk; progress in sync_state; incremental via history_since; HistoryExpired -> full sync
async def refresh_threads(conn, gmail: GmailClient, thread_ids: Sequence[str], *, mode, now: datetime) -> list[ThreadHeader]
    # re-read headers after a write and update the cache; returns headers for threads still in the inbox
async def write_through(conn, thread: GmailThread, *, mode, now) -> ThreadHeader     # cache the thread Gmail returned from a write
async def mailbox_address(gmail: GmailClient) -> str                                # cached profile address; memory only
def make_gmail_client(config: Config, secrets: GmailSecrets | None) -> GmailClient | None
    # demo -> FakeGmail; real with secrets -> RealGmail; real without -> None ("not_connected")
```

## Domain (WP3), `app/domain/`, all pure

```python
# grouping.py
def is_groupable(label: GmailLabel, settings: GroupingSettings) -> bool            # user label, not excluded by prefix or name
def build_sections(headers: Sequence[ThreadHeader], labels: Sequence[GmailLabel], settings: GroupingSettings,
                   actions: Sequence[ActionDef]) -> list[Section]
    # guide 9.1: Uncategorized first (always, even empty), then base/AI per saved order; fills action_ids via resolve_actions
def to_label_view(label: GmailLabel, settings: GroupingSettings) -> tuple[bool, str, bool]   # (is_ai, base_name, groupable)
def chips_for(header: ThreadHeader, labels: Sequence[GmailLabel], settings: GroupingSettings) -> list[str]   # non-group user label names
def move_labels(header: ThreadHeader, target_label_id: str, labels: Sequence[GmailLabel], settings: GroupingSettings) -> tuple[list[str], list[str]]
    # (add, remove) label IDs for POST /threads/move: drop every groupable label, add the target

# actions.py
def resolve_actions(section: Section, actions: Sequence[ActionDef], settings: GroupingSettings) -> list[ActionDef]
    # guide 10.5: forced first (classify / confirm / apply by section), then owner's published, non-deleted, non-top-bar actions allowed in the section
def intersect_actions(per_section: Sequence[Sequence[ActionDef]]) -> list[ActionDef]     # actions allowed for every checked row
def is_action_allowed(action: ActionDef, section: Section, settings: GroupingSettings) -> bool
def validate_action_input(data: ActionInput | ActionPatch, current: ActionDef | None) -> list[str]      # error messages; empty = ok

# confirm.py
def plan_confirm(header: ThreadHeader, ai_label: GmailLabel, labels: Sequence[GmailLabel], settings: GroupingSettings) -> ConfirmPlan   # guide 10.6

# classify.py
def is_done_text(text: str) -> bool                                  # "done" in any case, nothing else; after quoted history and signature are removed by text.py
def partition_for_classify(threads: Sequence[GmailThread], *, archive_done: bool) -> ClassifyPartition    # threads read with full=True (last message needed)
def chunk_threads(thread_ids: Sequence[str], size: int = MAX_THREADS_PER_RUN) -> list[list[str]]
def validate_classify_result(items: Sequence[ClassifyItem], *, thread_ids: Collection[str], labels: Sequence[GmailLabel],
                             settings: GroupingSettings, allow_new_labels: bool) -> ClassifyValidation
def render_rules_text(rules: ClassificationRules) -> str            # the preview and JobSpec.rules.text

# jobs.py
def validate_job_request(args: JobArgs, known_postings: Sequence[Posting] | None) -> JobDecision           # guide 10.7 table
def parse_job_postings_reply(text: str) -> list[Posting] | None      # "Job postings:" then "N. Title | Company | URL" (guide 13.9 item 15)
def newest_known_postings(thread: GmailThread) -> list[Posting] | None

# organize.py
ORGANIZE_MARKER = "Organized hierarchy:"
def organize_info(thread: GmailThread) -> OrganizeInfo                # stage copy iff the last message has SENT and starts with the marker line
def build_organize_body(output_text: str) -> str                      # marker, blank line, text
def self_reply_recipients(owner_address: str) -> tuple[list[str], list[str]]    # ([owner], [])

# mime.py
def default_reply_recipients(thread: GmailThread, owner_address: str) -> tuple[list[str], list[str]]   # guide 5.4
def reply_subject(subject: str) -> str; def forward_subject(subject: str) -> str
def validate_recipients(to: Sequence[str], cc: Sequence[str]) -> list[str]        # errors; header injection, address syntax, max 20
def build_reply(thread: GmailThread, in_reply_to: GmailMessage, *, from_address: str, to: Sequence[str], cc: Sequence[str], text: str) -> bytes
def build_forward(thread: GmailThread, message: GmailMessage, *, from_address: str, to: Sequence[str], cc: Sequence[str], text: str) -> bytes
def send_fingerprint(thread_id: str, to: Sequence[str], cc: Sequence[str], text: str) -> str    # sha256 for the 60-second duplicate guard

# text.py
def message_text(message: GmailMessage, *, strip_signature: bool = False) -> MessageText     # plain part, else HTML stripped with nh3; quoted history split
def last_message_text(thread: GmailThread) -> str                                            # for classification: new text only, signature removed
```

## Runner (WP4), `app/runner/`

```python
# jobspec.py
def build_job_spec(*, run_id: str, nonce: str, kind: RunKind, action: ActionDef | None, args: JobArgs | None,
                   threads: Sequence[JobThread], rules: JobRules | None, delivery: Delivery, public_base_url: str,
                   max_jobs: int = 10, on_multiple: str | None = None) -> JobSpec
def encode_job_spec(spec: JobSpec) -> str        # JSON; drops thread text (largest first) until it fits MAX_JOB_SPEC_CHARS; raises JobSpecTooLarge
def make_nonce() -> str; def hash_nonce(nonce: str) -> str; def new_run_id() -> str     # "run_" + ULID

# results.py
async def apply_run_result(conn, run: Run, payload: RunResultPayload, *, gmail: GmailClient | None, config: Config,
                           now: datetime) -> Run
    # the single entry for every runner (callback, local, fake, test hook). Validates by run.kind, caps, atomic claim
    # (status -> applying), makes Gmail changes (AI labels only on listed threads; self-reply to the mailbox address only),
    # then sets completed/failed/needs_input. Stores counts only. Raises ApiError result_invalid / run_not_active.
async def claim_run_for_result(conn, run_id: str, nonce: str, *, now: datetime) -> Run      # checks nonce hash, status active; nonce works once

# service.py
async def start_runs(conn, runner: SkillRunner, *, kind: RunKind, action: ActionDef | None, thread_ids: Sequence[str],
                     thread_inputs: Sequence[JobThread], args: JobArgs | None, rules: ClassificationRules | None,
                     config: Config, now: datetime) -> list[Run]
    # one run per chunk of 50; returns the existing run for a thread+action already active; queues each run, then drain() (dispatch.py) fires what the
    # runs-at-once (firing, running, applying; not needs_input) and fires-per-hour caps allow; maps RunnerError to runner_unavailable 502; a timeout leaves the run `unknown`
async def get_run(conn, run_id: str, *, config: Config, now: datetime) -> Run | None      # applies time-outs and demo delays when read
async def list_runs(conn, *, active_only: bool, config: Config, now: datetime, limit: int = 50) -> list[Run]
async def cancel_run(conn, run_id: str, *, now: datetime) -> Run | None
async def next_queued_job(conn, *, config: Config, now: datetime) -> JobSpec | None    # local runner; marks the run running
def make_runner(config: Config, secrets: ClaudeSecrets | None) -> SkillRunner            # demo -> FakeRunner, disabled, routine, local
```

`FakeRunner`, `RoutineRunner`, `LocalRunner` and `DisabledRunner` implement `SkillRunner` (`runner/base.py`). `FakeRunner` also exposes `canned_result(run: Run) -> RunResultPayload` and the delay in seconds (`FAKE_RUNNER_DELAY_SECONDS = 3`), so `get_run` can complete a demo run through `apply_run_result` once `now - run.created_at` exceeds it.

## API (WP5), `app/api/`

Routes follow `docs/api/openapi.yaml`. Shared helpers WP5 writes for itself (not frozen): converting domain types to `app.api.schemas` models, building `inbox_patch`, the Gmail write loop (at most 5 threads at once) and the run-start flow. `app/main.py` already includes every router. `GET /api/health` is in `app/main.py`, so `session.py` must not define it.

Dependencies a route normally takes: `conn = Depends(get_conn)`, `config = Depends(get_config)`, `session = Depends(require_session)`, `Depends(require_csrf)` on state-changing routes, and `Idempotency-Key` read from the header and passed to `run_idempotent`. The Gmail client and runner come from `gmail_of(request)` and `runner_of(request)` (`app/api/common.py`), never from `app.state`: those are the owner's.

The served OpenAPI is `create_app().openapi()` (the app serves no docs UI or `/openapi.json`). WP5's contract test compares its paths, methods and operation IDs with `docs/api/openapi.yaml`.

## Fresh Start, `app/fresh_start/` and `app/api/freshstart.py`

Plan and limits: [accounts-and-fresh-start.md](plans/accounts-and-fresh-start.md).

- `labels.py` (pure): the presets, `match_presets`, `run_labels` (what one run may suggest, fixed when it starts).
- `prompt.py` (pure): `build_prompt`, `read_answers`, `clean_line`, `clean_text`. Everything the model says goes through `read_answers`.
- `llm.py`: `LlmProvider` (`off`, `fake`, `huggingface`), `make_provider(config)`. Errors carry a kind, never the provider's text.
- `store.py`: the only module that touches the tables. Functions take `db`, which opens one of the person's connections for a short transaction. `reserve` counts emails before a request, `finish_batch` or `return_batch` settles them once, and a dead worker's batches are settled by the next one.
- `engine.py`: `step(worker, run_id)`, about 20 seconds at most, under a lease.
- `review.py`: `approve` and `reject`. The only place that changes a mailbox, and it only adds one label.
- `GmailClient.list_unlabelled_thread_ids(scope, limit)`: IDs only (10 units per 500). Gmail searches by message, so check the thread's labels before use. Headers cost 40 units each, so they are read 100 at a time, just before pass 1.
- The fresh start tables are deleted with the user. The daily counter has no `user_id` and can be changed only through `fresh_start_take_units` and `fresh_start_return_units`.
- `app/gmail/sample.py`: `SampleGmail` is a `FakeGmail` whose changes are saved in `sample_mailboxes`.
- `scripts/try_fresh_start.py` measures a real model on the sample emails.

## Web (WP6 to WP8), `web/src/`

Fixed export names, so nobody edits another package's files:

| Folder | Export | Mounted by |
|---|---|---|
| `features/login/index.ts` | `LoginPage` | router, route `/login` |
| `features/inbox/index.ts` | `InboxPage` | router, route `/` |
| `features/actions/index.ts` | `ActionsPage` | router, route `/actions` |
| `features/classification/index.ts` | `ClassificationPage` | router, route `/classification` |
| `features/settings/index.ts` | `SettingsPage` | router, route `/settings` |
| `features/thread/index.ts` | `ThreadPanel` | `InboxPage` (WP6 mounts it, WP7 fills it) |
| `features/bulk/index.ts` | `BulkBar` | `InboxPage` |
| `features/jobs/index.ts` | `JobPanel` | `InboxPage` |

The router (`app/router.tsx`) already imports these names. WP6 defines the props of `ThreadPanel`, `BulkBar` and `JobPanel` in the first hour and tells WP7; until then they take none.

- API types: `import type { components, paths } from "@/api/types"`. Never hand-write a wire type.
- Tests: `src/test/setup.ts` starts MSW (`@/mocks/server`) and fails on unmocked requests; `@/mocks/handlers.ts` is WP6's. Use `axe` from `vitest-axe` (`expect(await axe(container)).toHaveNoViolations()`).
- Email text is rendered as text nodes only; `dangerouslySetInnerHTML` and `innerHTML` fail lint (and a test keeps it so).
- Reordering: `@dnd-kit/core` and `@dnd-kit/sortable` (with `KeyboardSensor` and `sortableKeyboardCoordinates`), plus Up and Down buttons.
- Radix: `import { Dialog, DropdownMenu, Toast, Tooltip, ... } from "radix-ui"`.

## Notes from the finished packages (these win over the signatures above)

- **Database dependency.** Always `Depends(get_conn, scope="function")`. FastAPI's default ends a `yield` dependency after the response has been sent, so the client could hear "done" before the commit, or despite a failed one. A test must prove that a failed commit is never answered as a success.
- `app.state.pool` is a small `Database` object with `connection(user_id)` and `system()`, not a pool with worker tasks.
- **People are kept apart by the database.** `connection(user_id)` runs every transaction as the role `winnowbox_app` with the person's id, and row-level security hides all other rows. No query has to name `user_id`, except in `on conflict (user_id, ...)`. `system()` sees everything and is only for start-up, sign-in, sign-up and signed messages from other services.
- **A new table with a person's data** needs `user_id uuid not null default app_user_id() references users(id) on delete cascade`, `user_id` in its keys and foreign keys, and `select protect_user_table('name');` in its migration. Start-up refuses a table without it.
- `get_config` gives the signed-in person's settings. Everyone but the owner gets the sample mailbox, the sample runner and no secrets.
- `create_app` installs the error handlers.
- Cookie helpers: `make_session_cookie(response, value, config)`, `clear_session_cookie(response, config)`, `session_cookie_name(config)`. `require_origin` is for login.
- `get_run` and `list_runs` take `gmail=` (pass `request.app.state.gmail`); demo runs finish through it.
- `claim_run_for_result` only checks; the atomic claim is inside `apply_run_result`. Call them in that order.
- A run in `needs_input` is cancelled (`superseded`) when the owner starts again for the same action and thread.
- `run_idempotent`: an `ApiError` from the handler frees the key. Any other exception keeps it. A handler whose outside call has an unknown outcome returns its own `unknown` answer.
- `intersect_actions` never offers apply-to-jobs. It does include Confirm when every row is in an AI section, so the bulk bar must not show Confirm twice.
- `build_reply` and `build_forward` raise `ValueError` for bad recipients: call `validate_recipients` first.
- `GmailClient.get_message(message_id)` reads one message in full (20 units). Classify uses it on each thread's last message instead of reading whole threads.
- Request budgets: classify reads at most 150 threads in about 25 seconds and reports `remaining`; label, move, confirm, archive and trash stop starting Gmail calls after 35 seconds and report the rest as `failed`, not done.
