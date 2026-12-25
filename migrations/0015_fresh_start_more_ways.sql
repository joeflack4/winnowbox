-- Fresh Start: more ways to sort. Newsletters found by their unsubscribe header, what each approval changed (so
-- that it can be undone), and what the person turned down or picked (so that the same run can learn from it).

alter table fresh_start_runs add column header_label text;  -- label for email with an unsubscribe header; null: off

-- One approval the person made: one click, however many requests it took. Ids are chosen by the browser, so they
-- are only unique per person.
create table fresh_start_approvals (
  id uuid not null,
  user_id uuid not null default app_user_id() references users(id) on delete cascade,
  run_id uuid not null,
  created_at timestamptz not null default now(),
  primary key (user_id, id),
  foreign key (user_id, run_id) references fresh_start_runs (user_id, id) on delete cascade
);
select protect_user_table('fresh_start_approvals');

alter table fresh_start_emails
  add column by_header boolean not null default false,
  add column approval_id uuid,
  add column added_label_id text,                    -- the label this run added, and no other
  add column archived boolean not null default false, -- this run took it out of the inbox
  add column picked boolean not null default false,   -- the person chose the label
  add column turned_down text,                        -- a suggestion the person replaced
  add column decided_at timestamptz,
  add column learned boolean not null default false;  -- the suggestion was changed by what the person did

alter table fresh_start_emails drop constraint fresh_start_emails_status_check;
alter table fresh_start_emails add constraint fresh_start_emails_status_check check (status in
  ('listed', 'skipped', 'read', 'unsure', 'proposed', 'unclear', 'applying', 'applied', 'rejected', 'failed', 'undoing'));
