-- Winnowbox schema, first and only release so far (guide section 12 plus the lead's amendments).
--
-- Plain SQL, applied once by app/core/migrate.py in its own transaction and recorded in
-- schema_migrations. Never edit after release: a change is a new file.
--
-- Tables added or extended beyond guide section 12 (read these if you are coding WP2 or WP4):
--
--   login_failures   sign-in throttling that survives a restart (WP1 owns it, see check_login).
--   sync_state       extended with chunked-sync progress (WP2 owns the logic).
--   run_threads      one row per (run, thread). A partial unique index makes "one active run per
--                    thread and action" a database rule (WP4 owns the logic).
--   runs.fired_at    when the fire request was sent, for the fires-per-hour cap (WP4).
--
-- No table here ever holds a message body, a subject beyond threads_cache.subject, or a token.

create table if not exists schema_migrations (
  name text primary key,
  applied_at timestamptz not null default now()
);

create table settings (
  key text primary key,
  value jsonb not null,
  updated_at timestamptz not null default now()
);

create table actions (
  id uuid primary key default gen_random_uuid(),
  seed_key text unique,                 -- null for actions the owner made
  label text not null,
  icon text not null,
  kind text not null check (kind in ('builtin', 'skill')),
  handler text,                         -- built-in handler name, or a special skill flow
  skill text,
  extra_prompt text not null default '',
  input_mode text not null default 'ref' check (input_mode in ('ref', 'last_message', 'full_thread')),
  visibility jsonb not null default '{"type": "all"}',
  runner text not null default 'default',
  locked boolean not null default false,
  draft boolean not null default false,
  position integer not null,            -- order among non-forced actions; forced ones are 1..4 in their own group
  created_at timestamptz not null default now(),
  updated_at timestamptz not null default now(),
  deleted_at timestamptz
);
create index actions_order on actions (position) where deleted_at is null;

create table skills (
  name text primary key,
  description text not null default '',
  source text not null check (source in ('seed', 'runner', 'typed')),
  seen_at timestamptz not null default now()
);

create table pipeline_steps (
  position integer primary key,
  key text unique not null,
  label text not null,
  skill text
);

create table classification_rules (
  id boolean primary key default true check (id),   -- one row
  version integer not null default 1,
  skill_synced_version integer not null default 0,
  general text not null default '',
  categories jsonb not null default '[]',           -- [{label, description, keywords, examples}]
  archive_done boolean not null default true,
  allow_new_labels boolean not null default false,
  updated_at timestamptz not null default now()
);

create table runs (
  id text primary key,                              -- run_ + ULID
  action_id uuid references actions(id),
  kind text not null,
  status text not null check (status in
    ('queued', 'firing', 'running', 'needs_input', 'applying', 'completed', 'failed', 'unknown', 'cancelled')),
  thread_ids text[] not null default '{}',
  args jsonb not null default '{}',
  nonce_hash text not null,
  session_url text,
  result jsonb,                                     -- no message bodies
  error_code text,
  fired_at timestamptz,                             -- set when the fire request is sent; counted for the hourly cap
  created_at timestamptz not null default now(),
  updated_at timestamptz not null default now(),
  finished_at timestamptz
);
-- The five statuses that count as "active" (app.domain.models.ACTIVE_RUN_STATUSES). The
-- run_threads trigger below repeats this list: change both together, in a new migration.
create index runs_active on runs (status) where status in ('queued', 'firing', 'running', 'applying', 'needs_input');
create index runs_created on runs (created_at);
create index runs_fired on runs (fired_at) where fired_at is not null;

-- One active run per thread and action, enforced by the database.
--
-- How WP4 uses it (start_runs), in ONE transaction per chunk:
--   1. insert into runs (...) values (... 'firing' ...);
--   2. insert into run_threads (run_id, thread_id, action_id) values (...), ... -- one row per thread
--      in the run; ALWAYS insert the thread IDs sorted, so two overlapping bulk requests take their
--      index locks in the same order and cannot deadlock;
--   3. commit, and only then send the fire request.
-- If another request holds an active run for the same (action_id, thread_id), step 2 raises
-- psycopg.errors.UniqueViolation for index run_threads_one_active (a concurrent, not yet
-- committed insert makes the second one wait, then fail). Roll back, then look up the
-- existing active run with
--   select run_id from run_threads where action_id = $1 and thread_id = $2 and active
-- and return that run instead ("a second click returns the existing run").
-- Never check first and insert second: only the index is safe under concurrency.
--
-- `active` is kept right by triggers, so no code has to remember to clear it: it is computed
-- from the run's status when the row is inserted, and cleared (never set again) when the run's
-- status leaves the active set (completed, failed, unknown, cancelled).
create table run_threads (
  run_id text not null references runs(id) on delete cascade,
  thread_id text not null,
  action_id uuid not null references actions(id),
  active boolean not null default true,
  primary key (run_id, thread_id)
);
create unique index run_threads_one_active on run_threads (action_id, thread_id) where active;

create function run_threads_set_active() returns trigger language plpgsql as $$
begin
  new.active := new.active and exists (
    select 1 from runs
    where id = new.run_id and status in ('queued', 'firing', 'running', 'applying', 'needs_input')
  );
  return new;
end $$;
create trigger run_threads_before_insert before insert on run_threads
  for each row execute function run_threads_set_active();

create function runs_release_threads() returns trigger language plpgsql as $$
begin
  if new.status not in ('queued', 'firing', 'running', 'applying', 'needs_input') then
    update run_threads set active = false where run_id = new.id and active;
  end if;
  return new;
end $$;
create trigger runs_after_status after update of status on runs
  for each row when (old.status is distinct from new.status) execute function runs_release_threads();

create table idempotency_keys (
  key uuid primary key,
  route text not null,
  request_hash text not null,
  status text not null check (status in ('running', 'done')),
  response_code integer,
  response jsonb,                                   -- body-free answers only
  created_at timestamptz not null default now()
);
create index idempotency_keys_created on idempotency_keys (created_at);

-- Sync state: one row. The guide's four columns, plus progress for a full sync that runs in
-- bounded chunks across several requests (no background work on Cloud Run).
--   phase               'idle', 'full' (listing and fetching every inbox thread) or 'incremental'.
--   total / done        threads to fetch and threads fetched so far in the running sync.
--   pending_thread_ids  IDs still to fetch. A chunk takes some, fetches them, and commits the
--                       rest back with the updated done count.
--   target_history_id   the mailbox history ID read when the full sync began. It becomes
--                       history_id when the sync completes, so changes made during the sync are
--                       picked up by the next incremental sync.
--   started_at          when the running sync began.
--   lease_until         a chunk in progress holds this. A second sync that finds it in the future
--                       waits or answers with the current progress instead of starting its own.
--                       A crashed chunk's lease simply expires.
--   mailbox_hash        sha256 of the mailbox address; the cache is wiped when it changes.
create table sync_state (
  id boolean primary key default true check (id),
  history_id text,
  full_synced_at timestamptz,
  synced_at timestamptz,
  complete boolean not null default false,
  phase text not null default 'idle' check (phase in ('idle', 'full', 'incremental')),
  total integer not null default 0,
  done integer not null default 0,
  pending_thread_ids text[] not null default '{}',
  target_history_id text,
  started_at timestamptz,
  lease_until timestamptz,
  mailbox_hash text
);
insert into sync_state (id) values (true);

create table labels_cache (
  id text primary key,
  name text not null,
  type text not null
);

create table threads_cache (
  id text primary key,
  subject text not null,
  sender text not null,
  last_date timestamptz not null,
  last_message_id text not null,
  last_from_owner boolean not null,
  label_ids text[] not null,
  history_id text not null,
  marker text                                        -- 'organized' when stage is copy
);
create index threads_cache_last_date on threads_cache (last_date desc);

-- Sign-in throttling that survives a restart (guide 11.1): 5 failures per client address and 30
-- overall in 15 minutes. One row per failed try. addr_hash is a sha256 of the client address
-- (never the address itself). check_login counts rows newer than the window, serialised by an
-- advisory lock, and old rows are deleted at start-up and whenever the window has passed.
create table login_failures (
  id bigint generated always as identity primary key,
  addr_hash text not null,
  failed_at timestamptz not null
);
create index login_failures_addr on login_failures (addr_hash, failed_at);
create index login_failures_time on login_failures (failed_at);
