-- Undo migrations/0024_local_ai_jobs.sql, for going back to a version of the app without local AI.
--
-- It deletes the jobs that are waiting (they last minutes and hold no email text) and takes everyone who chose a
-- model on their own computer back to no AI. With separate database logins, run scripts/db_logins_undo.sql first
-- (docs/runbooks/separate-db-logins.md).
--   psql "$DATABASE_OWNER_URL" --single-transaction -v ON_ERROR_STOP=1 -f scripts/rollback_0024.sql
-- Later migrations must be undone first; this stops if any are applied.
do $$ begin
  if exists (select 1 from schema_migrations where name > '0024_local_ai_jobs.sql') then
    raise exception 'undo the later migrations first';
  end if;
end $$;

drop table local_ai_jobs;
delete from ai_choice where mode = 'local';  -- as the owner: row-level security doesn't apply
delete from schema_migrations where name = '0024_local_ai_jobs.sql';
