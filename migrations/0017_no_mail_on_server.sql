-- The copy of the inbox's subjects, senders, dates and labels is no longer kept here unless a person chooses it
-- (setting keep_mail_on_server, app/gmail/headerstore.py). Remove what was kept: the next sync reads it from Gmail
-- again. Answers stored for repeated clicks held subjects too; they are only needed for minutes, so they go as well.
-- Expand only: no table or column changes, so the release before this one still runs.
delete from threads_cache;
delete from labels_cache;
update sync_state set history_id = null, full_synced_at = null, synced_at = null, complete = false, phase = 'idle',
  total = 0, done = 0, pending_thread_ids = '{}', target_history_id = null, started_at = null, lease_until = null;
delete from idempotency_keys where status = 'done';
