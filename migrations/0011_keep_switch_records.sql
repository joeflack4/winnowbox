-- The owner's record of switching accounts off and on outlives the account it is about.
--
-- account_switches kept a cascading reference to users, so removing an account removed the record of what was done to
-- it. The two ids are now plain values. No email address is kept: after an account is removed, nothing about the
-- person stays. The table is still not granted to winnowbox_app.
-- Undo: scripts/rollback_0011.sql.

alter table account_switches
  drop constraint account_switches_account_id_fkey,
  drop constraint account_switches_by_account_id_fkey;
