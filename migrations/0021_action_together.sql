-- Each action says whether several ticked emails may share one AI call ("together") or each gets its own.
-- The app narrows this to what the action can do (app/domain/actions.py): the column never widens a skill's listing.
-- Expand only; row-level security on actions covers the new column.
alter table actions add column together boolean not null default true;
