-- Archive and Delete are fixed row buttons now, not ordered actions (the owner asked for it), and Classify
-- gets an AI-looking icon.
--
-- 1. The two seeded actions leave the owner's order. They are soft-deleted (deleted_at), never removed:
--    nothing else changes, and seed() never brings a deleted seeded action back. Only the seeded rows are
--    matched (seed_key), so an action the owner made is never touched. Running this twice changes nothing
--    more (the first update skips rows that are already deleted).
-- 2. The remaining owned (non-forced) actions keep their relative order and are numbered 1, 2, 3...
--    again, so there is no gap where Archive and Delete were. Forced actions have their own positions.
-- 3. The Classify and Classify all icons change only where they still hold the old seeded value, so an
--    icon the owner picked is kept.
update actions
   set deleted_at = now(), updated_at = now()
 where seed_key in ('archive', 'trash') and deleted_at is null;

update actions a
   set position = r.n
  from (
    select id, row_number() over (order by position, created_at, id) as n
      from actions
     where deleted_at is null
       and coalesce(handler, '') not in ('confirm_classification', 'classify', 'apply_to_jobs', 'classify_all')
  ) r
 where a.id = r.id and a.position <> r.n;

update actions set icon = 'brain-circuit' where seed_key = 'classify-emails' and icon = 'tags';
update actions set icon = 'brain-circuit' where seed_key = 'classify-all' and icon = 'sparkles';
