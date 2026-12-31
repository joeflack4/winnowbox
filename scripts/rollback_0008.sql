-- Undo migrations/0008_billing.sql, for going back to a version of the app without plans and payment.
--
-- DELETES every payment record (customers, subscriptions, handled messages). Subscriptions at Stripe keep charging:
-- end them there first. Take a backup first. Run it with the app stopped or already back on the old version, and
-- after scripts/db_logins_undo.sql if the database has separate logins:
--   psql "$DATABASE_OWNER_URL" --single-transaction -v ON_ERROR_STOP=1 -f scripts/rollback_0008.sql
-- Later migrations (0009 and up) must be undone first; this stops if any are applied.
do $$ begin
  if exists (select 1 from schema_migrations where name > '0008_billing.sql') then
    raise exception 'undo the later migrations first';
  end if;
end $$;

drop table subscriptions, payment_customers, payment_events, leases;
delete from schema_migrations where name = '0008_billing.sql';
