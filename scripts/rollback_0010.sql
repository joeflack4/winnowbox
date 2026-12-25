-- Undo migrations/0010_owner_and_signups.sql, for going back to the version of the app before it.
-- Undo 0011 (scripts/rollback_0011.sql) first.
--
-- WARNING: the older app knows nothing about switched-off accounts, so they can sign in again. The notice below
-- says how many there are. The record of switches is deleted. Take a backup first.
-- With separate database logins, run scripts/db_logins_undo.sql first (docs/runbooks/separate-db-logins.md).
--   psql "$DATABASE_URL" --single-transaction -v ON_ERROR_STOP=1 -f scripts/rollback_0010.sql
do $$
declare n integer;
begin
  select count(*) into n from users where disabled_at is not null;
  if n > 0 then raise notice '% switched-off account(s) will be able to sign in again', n; end if;
end $$;

drop table owner_alerts, account_switches;
alter table users drop constraint users_owner_stays_on, drop column disabled_at, drop column last_sign_in_at;
delete from schema_migrations where name = '0010_owner_and_signups.sql';
