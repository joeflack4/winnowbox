-- Accounts, and a wall between them (docs/plans/accounts-and-fresh-start.md).
--
-- Every table that holds one person's data gets user_id, in its primary key, its unique indexes and its foreign
-- keys, and a row-level security policy. Requests run as the role winnowbox_app (app/core/db.py switches to it at
-- the start of every transaction, with the person's id in app.user_id). That role sees only rows of that person,
-- and with no id set it sees nothing. user_id defaults to that person, so an insert can't pick someone else.
--
-- RULE FOR LATER MIGRATIONS: a new table with a person's data ends with
--   select protect_user_table('name');
-- and has: user_id uuid not null default app_user_id() references users(id) on delete cascade.
-- Start-up refuses to run when a table with a user_id column isn't protected (app/core/isolation.py).
--
-- All existing data goes to the owner. Undo: scripts/rollback_0006.sql.

create table users (
  id uuid primary key default gen_random_uuid(),
  email text not null check (email = lower(email) and length(email) between 3 and 254),
  password_hash text,                               -- scrypt; null: no password sign-in
  is_owner boolean not null default false,
  must_change_password boolean not null default false,
  features text[] not null default '{inbox}'
    check (features <@ array['inbox', 'fresh_start'] and cardinality(features) >= 1),
  created_at timestamptz not null default now()
);
create unique index users_email on users (email);
create unique index users_one_owner on users (is_owner) where is_owner;

-- The owner's id is fixed (OWNER_ID in app/core/db.py). The address is a placeholder until the core secret's
-- owner_email or scripts/owner_account.py sets it. The password hash is copied from the core secret at start-up.
insert into users (id, email, is_owner, features)
values ('00000000-0000-4000-8000-000000000001', 'owner@localhost', true, '{inbox,fresh_start}');

create table sessions (
  token_hash text primary key,                      -- sha256 of the cookie's random value
  user_id uuid not null references users(id) on delete cascade,
  created_at timestamptz not null default now(),
  expires_at timestamptz not null
);
create index sessions_user on sessions (user_id);
create index sessions_expires on sessions (expires_at);

-- Browsers that signed in to an account: the sha256 of a random value in a cookie of their own. Too many wrong
-- tries for an email don't stop these, so a stranger can't lock someone out of a browser they use.
create table known_devices (
  user_id uuid not null references users(id) on delete cascade,
  device_hash text not null,
  seen_at timestamptz not null default now(),
  primary key (user_id, device_hash)
);

alter table login_failures add column email_hash text;
create index login_failures_email on login_failures (email_hash, failed_at);

create table signup_attempts (
  id bigint generated always as identity primary key,
  addr_hash text not null,
  attempted_at timestamptz not null
);
create index signup_attempts_time on signup_attempts (attempted_at);

-- Roles belong to the whole server, so another database there may have made it already, even at this moment.
do $$
begin
  if not exists (select 1 from pg_roles where rolname = 'winnowbox_app') then
    begin
      create role winnowbox_app nologin;
    exception when duplicate_object or unique_violation then null;
    end;
  end if;
  -- A role's creator may give it out but not switch to it (Postgres 16 and later) until it is granted this too.
  if not (select rolsuper from pg_roles where rolname = current_user) then
    execute format('grant winnowbox_app to %I', current_user);
  end if;
end $$;

create function app_user_id() returns uuid language sql stable as $$
  select nullif(current_setting('app.user_id', true), '')::uuid
$$;

-- Later migrations call this too.
create function protect_user_table(name regclass) returns void language plpgsql as $$
begin
  execute format('alter table %s enable row level security', name);
  execute format(
    'create policy own_rows on %s to winnowbox_app using (user_id = (select app_user_id())) '
    'with check (user_id = (select app_user_id()))', name);
  execute format('grant select, insert, update, delete on %s to winnowbox_app', name);
end $$;
revoke all on function protect_user_table(regclass) from public;

-- ---------------------------------------------------------------- user_id on what exists

do $$
declare t text;
begin
  foreach t in array array['settings', 'actions', 'skills', 'pipeline_steps', 'classification_rules', 'runs',
                           'run_threads', 'idempotency_keys', 'sync_state', 'labels_cache', 'threads_cache'] loop
    execute format('alter table %I add column user_id uuid', t);
    execute format('update %I set user_id = %L', t, '00000000-0000-4000-8000-000000000001');
    execute format('alter table %I alter column user_id set not null, alter column user_id set default app_user_id(), '
                   'add foreign key (user_id) references users(id) on delete cascade', t);
  end loop;
end $$;

alter table settings drop constraint settings_pkey, add primary key (user_id, key);
alter table skills drop constraint skills_pkey, add primary key (user_id, name);
alter table pipeline_steps drop constraint pipeline_steps_pkey, drop constraint pipeline_steps_key_key,
  add primary key (user_id, position), add unique (user_id, key);
alter table classification_rules drop constraint classification_rules_pkey, add primary key (user_id);
alter table idempotency_keys drop constraint idempotency_keys_pkey, add primary key (user_id, key);
alter table sync_state drop constraint sync_state_pkey, add primary key (user_id);
alter table labels_cache drop constraint labels_cache_pkey, add primary key (user_id, id);
alter table threads_cache drop constraint threads_cache_pkey, add primary key (user_id, id);

-- Foreign keys aren't checked with row-level security, so they carry user_id: a run can't point at someone
-- else's action, nor a run's thread at someone else's run.
alter table run_threads drop constraint run_threads_run_id_fkey, drop constraint run_threads_action_id_fkey;
alter table runs drop constraint runs_action_id_fkey;
alter table actions drop constraint actions_seed_key_key, add unique (user_id, seed_key), add unique (user_id, id);
alter table runs add unique (user_id, id),
  add foreign key (user_id, action_id) references actions (user_id, id);
alter table run_threads
  add foreign key (user_id, run_id) references runs (user_id, id) on delete cascade,
  add foreign key (user_id, action_id) references actions (user_id, id);
drop index run_threads_one_active;
create unique index run_threads_one_active on run_threads (user_id, action_id, thread_id) where active;

drop index actions_order;
create index actions_order on actions (user_id, position) where deleted_at is null;
drop index threads_cache_last_date;
create index threads_cache_last_date on threads_cache (user_id, last_date desc);
drop index runs_created;
create index runs_created on runs (user_id, created_at);
create index idempotency_keys_user_created on idempotency_keys (user_id, created_at);
drop index runs_fired;
create index runs_fired on runs (user_id, fired_at) where fired_at is not null;

do $$
declare t text;
begin
  foreach t in array array['settings', 'actions', 'skills', 'pipeline_steps', 'classification_rules', 'runs',
                           'run_threads', 'idempotency_keys', 'sync_state', 'labels_cache', 'threads_cache'] loop
    perform protect_user_table(t::regclass);
  end loop;
end $$;
