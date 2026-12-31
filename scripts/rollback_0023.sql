-- Undo migrations/0023_hosted_ai.sql, for going back to a version of the app without the hosted AI.
--
-- WARNING: every agreement to the hosted AI and every day's cost figure is DELETED, and whoever chose the hosted AI
-- is put back to no AI. Take a backup first.
-- With separate database logins, run scripts/db_logins_undo.sql first (docs/runbooks/separate-db-logins.md).
--   psql "$DATABASE_OWNER_URL" --single-transaction -v ON_ERROR_STOP=1 -f scripts/rollback_0023.sql
-- Later migrations must be undone first; this stops if any are applied.
do $$ begin
  if exists (select 1 from schema_migrations where name > '0023_hosted_ai.sql') then
    raise exception 'undo the later migrations first';
  end if;
end $$;

delete from ai_choice where mode = 'hosted';
drop function hosted_everyone_full(date, bigint);
drop function hosted_settle(uuid, bigint);
drop function hosted_reserve(date, timestamptz, bigint, bigint, bigint, text, integer);
drop table ai_spend_everyone, ai_spend_holds, ai_spend, ai_agreements;
delete from owner_alerts where kind in ('hosted_ai_half', 'hosted_ai_full');
alter table owner_alerts drop constraint owner_alerts_kind_check;
alter table owner_alerts add constraint owner_alerts_kind_check check (kind in ('daily_ai_limit', 'signup_jump'));
delete from schema_migrations where name = '0023_hosted_ai.sql';
