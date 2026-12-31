-- Undo migrations/0025_classify_ai.sql. The owner's "use my chosen AI for Classify" switch is forgotten, so their
-- Classify goes to Claude again, which is also what the older app does.
-- With separate database logins nothing more is needed: the column goes with its table's grants.
--   psql "$DATABASE_OWNER_URL" --single-transaction -v ON_ERROR_STOP=1 -f scripts/rollback_0025.sql
-- Later migrations must be undone first; this stops if any are applied.
do $$ begin
  if exists (select 1 from schema_migrations where name > '0025_classify_ai.sql') then
    raise exception 'undo the later migrations first';
  end if;
end $$;

alter table ai_choice drop column classify;
delete from schema_migrations where name = '0025_classify_ai.sql';
