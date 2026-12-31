-- Separate database logins (docs/runbooks/separate-db-logins.md). Run BY HAND, as the database owner, after the
-- migrations are applied. It changes nothing in how the app behaves until the app is given the new addresses.
-- Safe to run again (it sets the passwords again). Undo: scripts/db_logins_undo.sql.
--
--   winnowbox_request  what requests connect as. No rights of its own: it can only switch to winnowbox_app (where
--                      row-level security applies), read schema_migrations and call winnowbox_purge().
--   winnowbox_auth     sign-in, sign-up and one's own account: only the sign-in tables.
--   winnowbox_billing  payment records. Not a login. Only with -v billing=1 may winnowbox_auth switch to it
--                      (needed once PAYMENTS_MODE is not off).
--   winnowbox_admin    the owner's Accounts page, the alerts and the help assistant's daily counts. Not a login. winnowbox_auth may switch to it.
--
-- The passwords come from the environment, so that they are never written in a file or a command line:
--   WINNOWBOX_REQUEST_PASSWORD='<a long random password>' WINNOWBOX_AUTH_PASSWORD='<another one>' \
--     psql "$DATABASE_OWNER_URL" --single-transaction -v ON_ERROR_STOP=1 -f scripts/db_logins.sql
--
-- A later migration that adds a table for sign-in or payments must grant it here too. Tables with a person's data
-- need nothing: protect_user_table() grants winnowbox_app, which the request login switches to.

\getenv request_password WINNOWBOX_REQUEST_PASSWORD
\getenv auth_password WINNOWBOX_AUTH_PASSWORD
\if :{?request_password}
\else
  do $$ begin raise exception 'set WINNOWBOX_REQUEST_PASSWORD'; end $$;
\endif
\if :{?auth_password}
\else
  do $$ begin raise exception 'set WINNOWBOX_AUTH_PASSWORD'; end $$;
\endif

-- noinherit: what a login may switch to gives it nothing until it switches.
do $$
declare r text;
begin
  foreach r in array array['winnowbox_request', 'winnowbox_auth', 'winnowbox_billing', 'winnowbox_admin'] loop
    if not exists (select 1 from pg_roles where rolname = r) then
      execute format('create role %I nologin noinherit', r);
    end if;
  end loop;
end $$;
alter role winnowbox_request login password :'request_password';
alter role winnowbox_auth login password :'auth_password';

grant usage on schema public to winnowbox_request, winnowbox_auth, winnowbox_billing, winnowbox_admin;
revoke create on schema public from public;  -- the default since Postgres 15

-- ---------------------------------------------------------------- the request login

grant winnowbox_app to winnowbox_request;
grant select on schema_migrations to winnowbox_request;

-- Start-up's clearing of old rows, for everybody (app/core/lifecycle.py: purge_expired). SECURITY DEFINER: it runs
-- as the owner. It takes no arguments and uses the database's clock, so a caller can't choose what it deletes.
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
revoke all on function winnowbox_purge() from public;
grant execute on function winnowbox_purge() to winnowbox_request;

-- The other SECURITY DEFINER functions stay as their migrations left them; said again so that this file is the
-- whole list. The app's role may call the counters (0007, 0020); nobody but the owner may call the policy maker (0006).
revoke all on function fresh_start_take_units(date, integer, integer) from public;
revoke all on function fresh_start_return_units(date, integer) from public;
revoke all on function protect_user_table(regclass) from public;
revoke all on function skill_take_run(date, integer) from public;
revoke all on function skill_return_run(date) from public;
grant execute on function fresh_start_take_units(date, integer, integer) to winnowbox_app;
grant execute on function fresh_start_return_units(date, integer) to winnowbox_app;
grant execute on function skill_take_run(date, integer) to winnowbox_app;
grant execute on function skill_return_run(date) to winnowbox_app;
revoke all on function hosted_reserve(date, timestamptz, bigint, bigint, bigint, text, integer) from public;
revoke all on function hosted_settle(uuid, bigint) from public;
revoke all on function hosted_everyone_room(date, bigint) from public;
grant execute on function hosted_reserve(date, timestamptz, bigint, bigint, bigint, text, integer) to winnowbox_app;
grant execute on function hosted_settle(uuid, bigint) to winnowbox_app;
grant execute on function hosted_everyone_room(date, bigint) to winnowbox_app;

-- ---------------------------------------------------------------- the auth login

-- No column of users that would make an owner or switch an account off can be written, and nothing deleted directly.
grant select on users to winnowbox_auth;
grant insert (email, password_hash, features, created_at, google_sub, last_sign_in_at) on users to winnowbox_auth;
grant update (email, password_hash, must_change_password, features, google_sub, google_link_email, google_link_until,
  last_sign_in_at)
  on users to winnowbox_auth;
grant select, insert, delete on sessions, login_failures, signup_attempts, google_sign_in_states to winnowbox_auth;
grant select, insert, update, delete on known_devices to winnowbox_auth;

-- Deleting one's own account (app/core/account_data.py: delete_account, which has the same conditions). The auth
-- login may not delete from users itself. SECURITY DEFINER: one account a call, never the owner's, never one that
-- is switched off, and only with its current password hash.
create or replace function winnowbox_delete_account(p_id uuid, p_hash text)
returns table (email text, created_at timestamptz)
language sql security definer set search_path = pg_catalog, pg_temp as $$
  delete from public.users u
  where u.id = p_id and not u.is_owner and u.disabled_at is null and u.password_hash is not distinct from p_hash
  returning u.email, u.created_at
$$;
revoke all on function winnowbox_delete_account(uuid, text) from public;
grant execute on function winnowbox_delete_account(uuid, text) to winnowbox_auth;

-- ---------------------------------------------------------------- the Accounts page and the alerts

-- No password hash or Google id can be read. Of users, only the switch can be written.
grant winnowbox_admin to winnowbox_auth;
grant select (id, email, is_owner, features, created_at, last_sign_in_at, disabled_at) on users to winnowbox_admin;
grant update (disabled_at) on users to winnowbox_admin;
grant select (user_id), delete on sessions to winnowbox_admin;
grant insert on account_switches to winnowbox_admin;
grant select, insert on owner_alerts to winnowbox_admin;
grant select (addr_hash, attempted_at) on signup_attempts to winnowbox_admin;  -- accounts deleted since they were made
grant select on fresh_start_usage, fresh_start_daily to winnowbox_admin;
grant select, insert, update, delete on help_daily to winnowbox_admin;  -- counts only, no questions (0018)
-- These three have row-level security (0007, 0010). winnowbox_app gets nothing new.
drop policy if exists admin_only on account_switches;
drop policy if exists admin_only on owner_alerts;
drop policy if exists admin_only on fresh_start_usage;
create policy admin_only on account_switches for insert to winnowbox_admin with check (true);
create policy admin_only on owner_alerts to winnowbox_admin using (true) with check (true);
create policy admin_only on fresh_start_usage for select to winnowbox_admin using (true);

-- ---------------------------------------------------------------- payment records

\if :{?billing}
grant winnowbox_billing to winnowbox_auth;
\else
revoke winnowbox_billing from winnowbox_auth;
\endif
grant select, insert, update, delete on leases to winnowbox_billing;
grant select, insert on payment_events to winnowbox_billing;
grant select, insert, update on payment_customers, subscriptions to winnowbox_billing;
drop policy if exists billing_only on payment_customers;
drop policy if exists billing_only on subscriptions;
create policy billing_only on payment_customers to winnowbox_billing using (true) with check (true);
create policy billing_only on subscriptions to winnowbox_billing using (true) with check (true);
