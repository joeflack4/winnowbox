-- The queue for AI skill runs (app/runner/dispatch.py). Runs start as 'queued' and are fired while fewer than the
-- owner's limit are in flight. Additive: old rows keep null, and time-outs then count from created_at.
alter table runs add column started_at timestamptz;   -- when the run left the queue (claimed for firing)
alter table runs add column not_before timestamptz;   -- the provider refused: nothing of this person's fires before
alter table runs add column attempts integer not null default 0;  -- refused fires of a run that was waiting
create index runs_queued on runs (user_id, created_at, id) where status = 'queued';
