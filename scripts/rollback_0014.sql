-- Undo migrations/0014_fresh_start_suspicious.sql, for going back to a version of the app without the warning on
-- emails that seem to give the sorting model orders.
--
-- The marks are DELETED: such emails can then be approved together with others. Take a backup first.
-- With separate database logins, run scripts/db_logins_undo.sql first (docs/runbooks/separate-db-logins.md).
--   psql "$DATABASE_OWNER_URL" --single-transaction -v ON_ERROR_STOP=1 -f scripts/rollback_0014.sql
-- Later migrations must be undone first; this stops if any are applied.
do $$ begin
  if exists (select 1 from schema_migrations where name > '0014_fresh_start_suspicious.sql') then
    raise exception 'undo the later migrations first';
  end if;
end $$;

alter table fresh_start_emails drop column suspicious;
delete from schema_migrations where name = '0014_fresh_start_suspicious.sql';
