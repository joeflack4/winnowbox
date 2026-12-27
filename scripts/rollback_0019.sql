-- Undo migrations/0019_gmail_connections.sql, for going back to a version of the app without connecting one's own Gmail.
--
-- WARNING: every stored connection is DELETED, but Google's permission for it is NOT ended. Have people disconnect in
-- the app first, or tell them to remove the app's access in their Google account. Take a backup first.
-- With separate database logins, run scripts/db_logins_undo.sql first (docs/runbooks/separate-db-logins.md).
--   psql "$DATABASE_OWNER_URL" --single-transaction -v ON_ERROR_STOP=1 -f scripts/rollback_0019.sql
-- Later migrations must be undone first; this stops if any are applied.
do $$ begin
  if exists (select 1 from schema_migrations where name > '0019_gmail_connections.sql') then
    raise exception 'undo the later migrations first';
  end if;
end $$;

drop table gmail_connect_states, gmail_connections;
delete from schema_migrations where name = '0019_gmail_connections.sql';
