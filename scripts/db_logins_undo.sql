-- Undo scripts/db_logins.sql. Run it as the database owner, only AFTER the app is back on one login
-- (docs/runbooks/separate-db-logins.md), and before rolling back any migration:
--   psql "$DATABASE_OWNER_URL" --single-transaction -v ON_ERROR_STOP=1 -f scripts/db_logins_undo.sql
drop function if exists winnowbox_purge();
drop function if exists winnowbox_delete_account(uuid, text);

do $$
declare t text;
begin
  foreach t in array array['payment_customers', 'subscriptions', 'account_switches', 'owner_alerts',
                           'fresh_start_usage'] loop
    if to_regclass(t) is not null then
      execute format('drop policy if exists billing_only on %I', t);
      execute format('drop policy if exists admin_only on %I', t);
    end if;
  end loop;
end $$;

do $$
declare r text;
begin
  foreach r in array array['winnowbox_request', 'winnowbox_auth', 'winnowbox_billing', 'winnowbox_admin'] loop
    if exists (select 1 from pg_roles where rolname = r) then
      execute format('revoke all on all tables in schema public from %I', r);
      execute format('revoke all on schema public from %I', r);
      -- Roles belong to the whole server: if another database there still uses one, it stays.
      begin
        execute format('drop role %I', r);
      exception when dependent_objects_still_exist then
        raise notice 'role % is still used by another database: kept, without rights here', r;
        execute format('alter role %I nologin', r);
      end;
    end if;
  end loop;
end $$;
