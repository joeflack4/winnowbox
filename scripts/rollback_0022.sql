-- Undo migrations/0022_ai_accounts.sql, for going back to a version of the app without people's own AI accounts.
--
-- WARNING: every stored API key and every choice of AI is DELETED. The keys themselves stay valid at the providers:
-- tell people to delete them there. Take a backup first.
-- With separate database logins, run scripts/db_logins_undo.sql first (docs/runbooks/separate-db-logins.md).
--   psql "$DATABASE_OWNER_URL" --single-transaction -v ON_ERROR_STOP=1 -f scripts/rollback_0022.sql
-- Later migrations must be undone first; this stops if any are applied.
do $$ begin
  if exists (select 1 from schema_migrations where name > '0022_ai_accounts.sql') then
    raise exception 'undo the later migrations first';
  end if;
end $$;

update fresh_start_runs set pause_reason = 'not_configured' where pause_reason = 'ai_changed';
alter table fresh_start_runs drop constraint fresh_start_runs_pause_reason_check;
alter table fresh_start_runs add constraint fresh_start_runs_pause_reason_check check (pause_reason in
  ('demo_limit', 'daily_limit', 'out_of_credit', 'busy', 'provider_down', 'not_configured'));
alter table fresh_start_runs drop column ai;
alter table runs drop column ai;
drop table ai_oauth_states, ai_choice, ai_connections;
delete from schema_migrations where name = '0022_ai_accounts.sql';
