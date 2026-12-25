-- Undo migrations/0009_google.sql, for going back to a version of the app without "Sign in with Google".
--
-- Accounts made with Google stay, but have no password, so they can't sign in until they get one. Take a backup first.
-- Run it with the app stopped or already back on the old version, and after scripts/db_logins_undo.sql if the
-- database has separate logins:
--   psql "$DATABASE_OWNER_URL" --single-transaction -v ON_ERROR_STOP=1 -f scripts/rollback_0009.sql
-- Later migrations must be undone first; this stops if any are applied.
do $$ begin
  if exists (select 1 from schema_migrations where name > '0009_google.sql') then
    raise exception 'undo the later migrations first';
  end if;
end $$;

drop table google_sign_in_states;
alter table users drop column google_sub, drop column google_link_email, drop column google_link_until;
delete from schema_migrations where name = '0009_google.sql';
