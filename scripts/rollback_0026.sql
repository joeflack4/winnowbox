-- Undo migrations/0026_runs_kept_30_days.sql, for going back to the version of the app before it: expired rows can be
-- read again (the policies are put back), and the function winnowbox_purge() (only there with separate database
-- logins) is put back as it was, with 90 days after a run ends.
-- What was deleted meanwhile can't be brought back.
--
-- NEEDED WITH ONE DATABASE LOGIN TOO, not only with separate ones: without it the older app can't see an expired Fresh
-- Start run that is still stored, and an unfinished one then blocks a new run ("Finish or stop the run you have first").
--   psql "$DATABASE_OWNER_URL" --single-transaction -v ON_ERROR_STOP=1 -f scripts/rollback_0026.sql
-- Later migrations must be undone first; this stops if any are applied.
do $$ begin
  if exists (select 1 from schema_migrations where name > '0026_runs_kept_30_days.sql') then
    raise exception 'undo the later migrations first';
  end if;
end $$;

alter policy own_rows on runs using (user_id = (select app_user_id()));
alter policy own_rows on fresh_start_runs using (user_id = (select app_user_id()));
alter policy own_rows on run_threads using (user_id = (select app_user_id()));
alter policy own_rows on fresh_start_emails using (user_id = (select app_user_id()));
alter policy own_rows on fresh_start_batches using (user_id = (select app_user_id()));
alter policy own_rows on fresh_start_approvals using (user_id = (select app_user_id()));

do $migration$ begin
  if to_regprocedure('public.winnowbox_purge()') is null then
    return;
  end if;
  execute $function$
create or replace function winnowbox_purge() returns void
language plpgsql security definer set search_path = pg_catalog, pg_temp as $$
begin
  delete from public.idempotency_keys where created_at < now() - interval '48 hours';
  delete from public.runs where finished_at is not null and finished_at < now() - interval '90 days';
  delete from public.fresh_start_runs where finished_at is not null and finished_at < now() - interval '90 days';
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

delete from schema_migrations where name = '0026_runs_kept_30_days.sql';
