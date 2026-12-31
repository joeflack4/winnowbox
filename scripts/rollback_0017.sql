-- Undo migrations/0017_no_mail_on_server.sql, for going back to the version of the app before it.
--
-- That migration changed no table. It removed the database's copy of the inbox, which can't be put back here: the older
-- app reads it from Gmail again at its next sync. Only the record that it ran is removed.
--   psql "$DATABASE_OWNER_URL" --single-transaction -v ON_ERROR_STOP=1 -f scripts/rollback_0017.sql
-- Later migrations must be undone first; this stops if any are applied.
do $$ begin
  if exists (select 1 from schema_migrations where name > '0017_no_mail_on_server.sql') then
    raise exception 'undo the later migrations first';
  end if;
end $$;

delete from schema_migrations where name = '0017_no_mail_on_server.sql';
