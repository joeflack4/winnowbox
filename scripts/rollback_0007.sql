-- Undo migrations/0007_fresh_start.sql, for going back to a version of the app without Fresh Start.
--
-- DELETES every Fresh Start run and suggestion, the counts of emails read by AI, and everyone's sample mailbox.
-- Labels already applied in Gmail stay. Take a backup first. Run it with the app stopped or already back on the old
-- version, and after scripts/db_logins_undo.sql if the database has separate logins:
--   psql "$DATABASE_OWNER_URL" --single-transaction -v ON_ERROR_STOP=1 -f scripts/rollback_0007.sql
-- Later migrations (0008 and up) must be undone first; this stops if any are applied.
do $$ begin
  if exists (select 1 from schema_migrations where name > '0007_fresh_start.sql') then
    raise exception 'undo the later migrations first';
  end if;
end $$;

drop function fresh_start_take_units(date, integer, integer);
drop function fresh_start_return_units(date, integer);
drop table fresh_start_emails, fresh_start_batches, fresh_start_runs, fresh_start_usage, fresh_start_daily,
  sample_mailboxes;
delete from schema_migrations where name = '0007_fresh_start.sql';
