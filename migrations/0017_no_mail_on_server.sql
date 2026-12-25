-- The copy of the inbox's subjects, senders, dates and labels is no longer kept here unless a person chooses it
-- (setting keep_mail_on_server, app/gmail/headerstore.py). Remove what was kept: the next sync reads it from Gmail
-- again. (A sync removes what the release before this one may still write while both run: app/api/inbox.py.)
-- Answers stored for repeated clicks held subjects too. The keys stay, so that nothing is done or sent twice; a
-- repeat of a change made before this release is told that its outcome is unknown.
-- Expand only: no table or column changes, so the release before this one still runs.
delete from threads_cache;
delete from labels_cache;
update sync_state set history_id = null, full_synced_at = null, synced_at = null, complete = false, phase = 'idle',
  total = 0, done = 0, pending_thread_ids = '{}', target_history_id = null, started_at = null, lease_until = null;
update idempotency_keys set response_code = 500, response =
  '{"error": {"code": "internal_error", "message": "The outcome is unknown. Check before trying again."}}'
  where status = 'done' and response is not null
    and (route like 'POST /api/threads/%' or route like 'POST /api/actions/%/run' or route = 'POST /api/classify-all');
