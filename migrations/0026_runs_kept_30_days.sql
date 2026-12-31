-- Runs are kept 30 days after they start instead of 90 days after they finish (app/core/retention.py).
--
-- No table changes. With one database login the app clears old rows itself, and this migration does nothing. With
-- separate logins (docs/runbooks/separate-db-logins.md) the clearing is the function winnowbox_purge(), which was made
-- by hand from scripts/db_logins.sql: it is replaced here, so that nobody has to run that file again. Replacing keeps
-- its owner and who may call it. The older app calls it too, so it still runs.
--   Undo: scripts/rollback_0026.sql. What was deleted can't be brought back.
do $migration$ begin
  if to_regprocedure('public.winnowbox_purge()') is null then
    return;
  end if;
  execute $function$
create or replace function winnowbox_purge() returns void
language plpgsql security definer set search_path = pg_catalog, pg_temp as $$
begin
  delete from public.idempotency_keys where created_at < now() - interval '48 hours';
  -- Runs, 30 days after they were started, finished or not (app/core/retention.py: delete_expired_runs).
  perform 1 from public.fresh_start_runs where created_at < now() - interval '30 days' for update;
  insert into public.settings (user_id, key, value)
    select distinct r.user_id, 'fresh_start_expired', 'true'::jsonb from public.fresh_start_runs r
    where r.created_at < now() - interval '30 days' and not exists (select 1 from public.fresh_start_runs n
      where n.user_id = r.user_id and n.created_at >= now() - interval '30 days')
    on conflict (user_id, key) do update set updated_at = now();
  update public.fresh_start_usage u set emails = greatest(0, u.emails - x.n) from (
    select b.user_id, sum(b.emails) as n from public.fresh_start_batches b
    join public.fresh_start_runs r on r.id = b.run_id
    where b.state = 'reserved' and r.created_at < now() - interval '30 days' group by b.user_id
  ) x where u.user_id = x.user_id;
  delete from public.fresh_start_runs where created_at < now() - interval '30 days';
  delete from public.runs where created_at < now() - interval '30 days';
  delete from public.owner_alerts where sent_at < now() - interval '90 days';
  delete from public.ai_spend where day < (now() at time zone 'utc')::date - 90;
  delete from public.ai_spend_holds where day < (now() at time zone 'utc')::date - 90;
  delete from public.ai_spend_everyone where day < (now() at time zone 'utc')::date - 90;
  delete from public.gmail_connect_states where expires_at < now();
  delete from public.ai_oauth_states where expires_at < now();
  delete from public.local_ai_jobs where expires_at < now();
end $$;
  $function$;
end $migration$;
