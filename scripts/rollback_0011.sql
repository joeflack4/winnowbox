-- Undo migrations/0011_keep_switch_records.sql. Undo this one before 0010.
--
-- WARNING: records about accounts that no longer exist are deleted, because the old references can't hold them.
-- With separate database logins, run scripts/db_logins_undo.sql first (docs/runbooks/separate-db-logins.md).
--   psql "$DATABASE_URL" --single-transaction -v ON_ERROR_STOP=1 -f scripts/rollback_0011.sql
delete from account_switches s
where not exists (select 1 from users u where u.id = s.account_id)
   or not exists (select 1 from users u where u.id = s.by_account_id);

alter table account_switches
  add constraint account_switches_account_id_fkey foreign key (account_id) references users(id) on delete cascade,
  add constraint account_switches_by_account_id_fkey foreign key (by_account_id) references users(id) on delete cascade;
delete from schema_migrations where name = '0011_keep_switch_records.sql';
