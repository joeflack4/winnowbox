-- Fresh Start: runs that suggest labels, their emails, what was counted against the limits, and what people changed
-- in the sample mailbox. Senders and subjects are kept so that suggestions can be shown; the text of emails never is.

create table fresh_start_runs (
  id uuid primary key default gen_random_uuid(),
  user_id uuid not null default app_user_id() references users(id) on delete cascade,
  scope text not null check (scope in ('inbox', 'all_mail')),
  depth text not null check (depth in ('headers', 'bodies')),
  requested integer not null check (requested between 1 and 3000),
  phase text not null default 'collecting'
    check (phase in ('collecting', 'pass1', 'pass2', 'ready', 'cancelled', 'failed')),
  pause_reason text check (pause_reason in
    ('demo_limit', 'daily_limit', 'out_of_credit', 'busy', 'provider_down', 'not_configured')),
  labels jsonb not null,                            -- [{name, about}]: what this run may suggest, in the model's order
  input_tokens bigint not null default 0,
  output_tokens bigint not null default 0,
  lease_token uuid,                                 -- whoever works on the run now; one at a time
  lease_until timestamptz,
  created_at timestamptz not null default now(),
  finished_at timestamptz,
  unique (user_id, id)
);
create unique index fresh_start_one_unfinished on fresh_start_runs (user_id)
  where phase in ('collecting', 'pass1', 'pass2');
create index fresh_start_runs_newest on fresh_start_runs (user_id, created_at desc);

-- One group of emails sent to the model in one request. It is settled exactly once: 'done' (it counts) or
-- 'returned' (it does not), so a crash or a second request can't count anything twice.
create table fresh_start_batches (
  id uuid primary key default gen_random_uuid(),
  user_id uuid not null default app_user_id() references users(id) on delete cascade,
  run_id uuid not null,
  emails integer not null check (emails >= 0),      -- counted against the person's limit
  units integer not null check (units >= 0),        -- counted against everyone's daily limit
  day date not null,
  state text not null default 'reserved' check (state in ('reserved', 'done', 'returned')),
  unique (user_id, id),
  foreign key (user_id, run_id) references fresh_start_runs (user_id, id) on delete cascade
);
create index fresh_start_batches_open on fresh_start_batches (user_id, run_id) where state = 'reserved';

create table fresh_start_emails (
  id uuid primary key default gen_random_uuid(),
  user_id uuid not null default app_user_id() references users(id) on delete cascade,
  run_id uuid not null,
  position integer not null,                        -- newest first
  thread_id text not null,
  message_id text,
  sender text not null default '',
  sender_key text not null default '',              -- the bare address: one sender's emails are judged together
  subject text not null default '',
  sent_at timestamptz,
  -- listed: only the id is known. read: sender and subject known, waiting for pass 1. unsure: waiting for pass 2.
  -- skipped: it has a label after all, or is gone. applying: being approved right now.
  status text not null default 'listed' check (status in
    ('listed', 'skipped', 'read', 'unsure', 'proposed', 'unclear', 'applying', 'applied', 'rejected', 'failed')),
  label text,
  confidence text check (confidence in ('high', 'medium', 'low')),
  pass1_done boolean not null default false,
  pass2_needed boolean not null default false,
  pass2_done boolean not null default false,
  batch_id uuid,
  claimed_at timestamptz,
  unique (user_id, run_id, thread_id),
  foreign key (user_id, run_id) references fresh_start_runs (user_id, id) on delete cascade
);
create index fresh_start_emails_status on fresh_start_emails (user_id, run_id, status);
create index fresh_start_emails_page on fresh_start_emails (user_id, run_id, sent_at desc, id desc);

-- Emails read by AI for one person, ever.
create table fresh_start_usage (
  user_id uuid primary key default app_user_id() references users(id) on delete cascade,
  emails integer not null default 0 check (emails >= 0)
);

create table sample_mailboxes (
  user_id uuid primary key default app_user_id() references users(id) on delete cascade,
  state jsonb not null default '{}',
  updated_at timestamptz not null default now()
);

select protect_user_table('fresh_start_runs');
select protect_user_table('fresh_start_batches');
select protect_user_table('fresh_start_emails');
select protect_user_table('fresh_start_usage');
select protect_user_table('sample_mailboxes');

-- Everyone together, per day. The app's role can't touch the table, only take and give back through these.
create table fresh_start_daily (
  day date primary key,
  units integer not null default 0 check (units >= 0)
);

-- Takes up to p_units of what is left of p_cap on p_day and says how many it took. Locks the day's row.
create function fresh_start_take_units(p_day date, p_units integer, p_cap integer) returns integer
language plpgsql security definer set search_path = pg_catalog, pg_temp as $$
declare taken integer;
begin
  if p_units is null or p_cap is null or p_units not between 0 and 1000 then
    raise exception 'units out of range';
  end if;
  insert into public.fresh_start_daily (day) values (p_day) on conflict (day) do nothing;
  select greatest(0, least(p_units, p_cap - units)) into taken
    from public.fresh_start_daily where day = p_day for update;
  update public.fresh_start_daily set units = units + taken where day = p_day;
  return taken;
end $$;

create function fresh_start_return_units(p_day date, p_units integer) returns void
language plpgsql security definer set search_path = pg_catalog, pg_temp as $$
begin
  if p_units is null or p_units not between 0 and 1000 then
    raise exception 'units out of range';
  end if;
  update public.fresh_start_daily set units = greatest(0, units - p_units) where day = p_day;
end $$;

revoke all on function fresh_start_take_units(date, integer, integer) from public;
revoke all on function fresh_start_return_units(date, integer) from public;
grant execute on function fresh_start_take_units(date, integer, integer) to winnowbox_app;
grant execute on function fresh_start_return_units(date, integer) to winnowbox_app;
