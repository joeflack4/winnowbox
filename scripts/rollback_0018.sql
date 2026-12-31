-- Undo migrations/0018_help_daily.sql, for going back to a version of the app without the help assistant.
--
-- The day's counts of questions are DELETED, so the daily limits start again. Take a backup first.
-- With separate database logins, run scripts/db_logins_undo.sql first (docs/runbooks/separate-db-logins.md).
--   psql "$DATABASE_OWNER_URL" --single-transaction -v ON_ERROR_STOP=1 -f scripts/rollback_0018.sql
-- Later migrations must be undone first; this stops if any are applied.
do $$ begin
  if exists (select 1 from schema_migrations where name > '0018_help_daily.sql') then
    raise exception 'undo the later migrations first';
  end if;
end $$;

drop table help_daily;
delete from schema_migrations where name = '0018_help_daily.sql';
