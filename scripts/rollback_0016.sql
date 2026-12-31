-- Undo migrations/0016_run_queue.sql, for going back to the version of the app before the run queue.
--
-- Runs still waiting in the queue are CANCELLED: the older app would never start them. Take a backup first.
-- With separate database logins, run scripts/db_logins_undo.sql first (docs/runbooks/separate-db-logins.md).
--   psql "$DATABASE_OWNER_URL" --single-transaction -v ON_ERROR_STOP=1 -f scripts/rollback_0016.sql
-- Later migrations must be undone first; this stops if any are applied.
do $$ begin
  if exists (select 1 from schema_migrations where name > '0016_run_queue.sql') then
    raise exception 'undo the later migrations first';
  end if;
end $$;

update runs set status = 'cancelled', updated_at = now(), finished_at = now() where status = 'queued';
drop index runs_queued;
alter table runs drop column started_at, drop column not_before, drop column attempts;
delete from schema_migrations where name = '0016_run_queue.sql';
