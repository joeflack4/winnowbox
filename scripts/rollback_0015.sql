-- Undo migrations/0015_fresh_start_more_ways.sql, for going back to the version of the app before it.
--
-- WARNING: the record of what each approval changed is deleted, so it can't be undone from Winnowbox afterwards.
-- Mail is not touched. Take a backup first.
-- Undo later migrations (0016 and up) first. With separate database logins, run scripts/db_logins_undo.sql before.
--   psql "$DATABASE_URL" --single-transaction -v ON_ERROR_STOP=1 -f scripts/rollback_0015.sql
update fresh_start_emails set status = 'applied' where status = 'undoing';
alter table fresh_start_emails drop constraint fresh_start_emails_status_check;
alter table fresh_start_emails add constraint fresh_start_emails_status_check check (status in
  ('listed', 'skipped', 'read', 'unsure', 'proposed', 'unclear', 'applying', 'applied', 'rejected', 'failed'));
alter table fresh_start_emails
  drop column by_header, drop column approval_id, drop column added_label_id, drop column archived,
  drop column picked, drop column turned_down, drop column decided_at, drop column learned;
drop table fresh_start_approvals;
alter table fresh_start_runs drop column header_label;
delete from schema_migrations where name = '0015_fresh_start_more_ways.sql';
