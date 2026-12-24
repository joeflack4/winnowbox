-- Undo migrations/0006_accounts.sql, for going back to the version of the app before accounts.
--
-- KEEPS the owner's data only: everyone else's account and rows are deleted. Take a backup first.
-- Run it in one transaction with the app stopped or already back on the old version:
--   psql "$DATABASE_URL" --single-transaction -v ON_ERROR_STOP=1 -f scripts/rollback_0006.sql
-- Later migrations that add personal tables (0007 and up) must be undone first; this stops if any are left.
do $$
declare t text;
begin
  select string_agg(c.relname, ', ') into t
  from pg_class c join pg_attribute a on a.attrelid = c.oid and a.attname = 'user_id' and not a.attisdropped
  where c.relnamespace = 'public'::regnamespace and c.relkind = 'r'
    and c.relname <> all (array['settings', 'actions', 'skills', 'pipeline_steps', 'classification_rules', 'runs',
      'run_threads', 'idempotency_keys', 'sync_state', 'labels_cache', 'threads_cache', 'sessions', 'known_devices']);
  if t is not null then raise exception 'undo the later migrations first: %', t; end if;
end $$;

delete from run_threads where user_id <> '00000000-0000-4000-8000-000000000001';
delete from runs where user_id <> '00000000-0000-4000-8000-000000000001';
delete from users where not is_owner;

do $$
declare t text; c record;
begin
  foreach t in array array['settings', 'actions', 'skills', 'pipeline_steps', 'classification_rules', 'runs',
                           'run_threads', 'idempotency_keys', 'sync_state', 'labels_cache', 'threads_cache'] loop
    execute format('drop policy own_rows on %I', t);
    execute format('alter table %I disable row level security', t);
    execute format('revoke all on %I from winnowbox_app', t);
  end loop;
  -- Foreign keys first, then the keys they point at.
  for c in select conrelid::regclass as tbl, conname from pg_constraint
           where contype = 'f' and connamespace = 'public'::regnamespace
             and conrelid::regclass::text not in ('sessions', 'known_devices') loop
    execute format('alter table %s drop constraint %I', c.tbl, c.conname);
  end loop;
end $$;

-- Dropping the column also drops the keys and indexes it is part of, except where the old one is put back below.
alter table settings drop column user_id cascade, add primary key (key);
alter table skills drop column user_id cascade, add primary key (name);
alter table pipeline_steps drop column user_id cascade, add primary key (position), add unique (key);
alter table classification_rules drop column user_id cascade, add primary key (id);
alter table idempotency_keys drop column user_id cascade, add primary key (key);
alter table sync_state drop column user_id cascade, add primary key (id);
alter table labels_cache drop column user_id cascade, add primary key (id);
alter table threads_cache drop column user_id cascade, add primary key (id);
alter table actions drop column user_id cascade, add unique (seed_key);
alter table runs drop column user_id cascade, add foreign key (action_id) references actions (id);
alter table run_threads drop column user_id cascade,
  add foreign key (run_id) references runs (id) on delete cascade,
  add foreign key (action_id) references actions (id);

create unique index run_threads_one_active on run_threads (action_id, thread_id) where active;
create index actions_order on actions (position) where deleted_at is null;
create index threads_cache_last_date on threads_cache (last_date desc);
create index runs_created on runs (created_at);
create index runs_fired on runs (fired_at) where fired_at is not null;

drop function protect_user_table(regclass);
drop function app_user_id();
drop table signup_attempts, known_devices, sessions, users;
alter table login_failures drop column email_hash;
delete from schema_migrations where name = '0006_accounts.sql';
-- The role winnowbox_app stays: it belongs to the whole server and can't sign in.
