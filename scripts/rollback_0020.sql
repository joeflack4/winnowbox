-- Undo migrations/0020_skill_daily.sql, for going back to a version of the app without library skills on a real AI.
--
-- The day's counts of runs are DELETED, so the daily limit starts again. Take a backup first.
-- With separate database logins, run scripts/db_logins_undo.sql first (docs/runbooks/separate-db-logins.md).
--   psql "$DATABASE_OWNER_URL" --single-transaction -v ON_ERROR_STOP=1 -f scripts/rollback_0020.sql
-- Later migrations must be undone first; this stops if any are applied.
do $$ begin
  if exists (select 1 from schema_migrations where name > '0020_skill_daily.sql') then
    raise exception 'undo the later migrations first';
  end if;
end $$;

drop function skill_take_run(date, integer);
drop function skill_return_run(date);
drop table skill_daily;
delete from schema_migrations where name = '0020_skill_daily.sql';
