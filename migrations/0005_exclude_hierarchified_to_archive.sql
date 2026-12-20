-- The label hierarchified-to-archive is never a group or a label for Claude to choose. New databases get it from
-- the seeded default; this adds it to a saved non_group_names that was stored before it existed. Nothing changes
-- when there is no saved row (the default applies) or the name is already there (ignoring case), so running
-- this twice changes nothing more.
update settings
   set value = value || '["hierarchified-to-archive"]'::jsonb, updated_at = now()
 where key = 'non_group_names'
   and jsonb_typeof(value) = 'array'
   and not exists (
     select 1 from jsonb_array_elements_text(value) n where lower(n) = 'hierarchified-to-archive'
   );
