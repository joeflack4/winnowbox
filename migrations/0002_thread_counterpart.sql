-- Show the other person on rows the owner answered last (GitHub issue 15).
--
-- Header data only, like the rest of threads_cache: the address (with display name) of the person to
-- show, and how to word it. Both stay null when someone else wrote last.
--   sender_kind  'you_and'  the owner wrote last; counterpart is the newest other sender  -> "You, Cara"
--                'to'       nobody else wrote; counterpart is the first recipient          -> "To Cara"
--                'you'      the owner only wrote to themselves                             -> "You"
--
-- Rows cached before this file have both columns null. The app reads a null kind on a row whose
-- last_from_owner is true as 'you' (never the owner's own name), so they display properly at once.
-- This file changes no existing row's values.
alter table threads_cache
  add column counterpart text,
  add column sender_kind text check (sender_kind in ('you_and', 'to', 'you'));

-- Make the next sync a full one when owner-last rows exist, so the sync refreshes them (the incremental
-- sync would only touch threads that changed). The cache stays readable meanwhile.
update sync_state set history_id = null
where exists (select 1 from threads_cache where last_from_owner);
