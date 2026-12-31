-- Undo migrations/0021_action_together.sql, for going back to a version of the app without the setting.
--
-- Which actions were set to "one email at a time" is DELETED. Take a backup first.
--   psql "$DATABASE_OWNER_URL" --single-transaction -v ON_ERROR_STOP=1 -f scripts/rollback_0021.sql
-- Later migrations must be undone first; this stops if any are applied.
do $$ begin
  if exists (select 1 from schema_migrations where name > '0021_action_together.sql') then
    raise exception 'undo the later migrations first';
  end if;
end $$;

alter table actions drop column together;
alter table runs drop column apart;
delete from schema_migrations where name = '0021_action_together.sql';
