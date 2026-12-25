-- The owner's Accounts page (switching an account off) and the alerts to the owner.
--
-- users.disabled_at: set while an account is switched off. Nothing else is deleted. The owner's own account can't be
-- switched off, and the database refuses it too.
-- Neither new table holds a person's own data, and neither is granted to winnowbox_app: only the system connection
-- reaches them, as with users and sessions. Row-level security is on with no policy, so a grant added by mistake
-- would still show nothing. (Their columns are not called user_id on purpose: that name means "this person's rows".)
-- Undo: scripts/rollback_0010.sql.

alter table users
  add column disabled_at timestamptz,
  add column last_sign_in_at timestamptz,
  add constraint users_owner_stays_on check (not (is_owner and disabled_at is not null));

update users u set last_sign_in_at = (select max(s.created_at) from sessions s where s.user_id = u.id);

-- Every switch of an account: who did it, when, and which account.
create table account_switches (
  id bigint generated always as identity primary key,
  account_id uuid not null references users(id) on delete cascade,
  by_account_id uuid not null references users(id) on delete cascade,
  enabled boolean not null,                         -- what it was switched to
  switched_at timestamptz not null
);
create index account_switches_account on account_switches (account_id, switched_at);

-- Alerts that were sent, so that each is sent once: per day for the AI limit, per hour for a jump in sign-ups.
create table owner_alerts (
  kind text not null check (kind in ('daily_ai_limit', 'signup_jump')),
  period text not null,
  sent_at timestamptz not null,
  primary key (kind, period)
);

alter table account_switches enable row level security;
alter table owner_alerts enable row level security;
