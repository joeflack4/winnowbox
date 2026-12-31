-- Jobs for a model on a person's own computer (app/api/local_jobs.py, docs/plans/ai-accounts.md section 4).
-- Expand only. (0021 and 0023 belong to other changes.)
--
-- "data" holds ids, numbers and a skill's name: never anything of an email. A job is for one person, is used once
-- and ends at expires_at.
create table local_ai_jobs (
  id uuid primary key default gen_random_uuid(),
  user_id uuid not null default app_user_id() references users(id) on delete cascade,
  kind text not null check (kind in ('skill', 'fresh_start')),
  run_id text not null check (length(run_id) <= 64),
  data jsonb not null,
  attempts smallint not null default 0,
  created_at timestamptz not null,
  expires_at timestamptz not null
);
create index local_ai_jobs_user on local_ai_jobs (user_id, expires_at);

select protect_user_table('local_ai_jobs');
