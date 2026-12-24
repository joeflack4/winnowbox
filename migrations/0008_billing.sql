-- Plans and payment (docs/plans/accounts-and-fresh-start.md). Off until PAYMENTS_MODE says otherwise.
-- Written only by the server's own checkout and by messages that Stripe signed. A person can read their own rows.

create table payment_customers (
  user_id uuid not null default app_user_id() references users(id) on delete cascade,
  mode text not null check (mode in ('standin', 'test', 'live')),
  customer_id text not null,
  open_checkout_id text,
  created_at timestamptz not null default now(),
  primary key (user_id, mode),
  unique (customer_id),
  unique (user_id, customer_id)
);

create table subscriptions (
  id text primary key,
  user_id uuid not null default app_user_id() references users(id) on delete cascade,
  customer_id text not null,
  status text not null,                             -- Stripe's own words
  plan text,                                        -- null: a price that isn't one of our plans
  ends_at timestamptz,                              -- cancelled, and runs until then
  period_ends_at timestamptz,
  updated_at timestamptz not null default now(),
  foreign key (user_id, customer_id) references payment_customers (user_id, customer_id) on delete cascade
);
create index subscriptions_user on subscriptions (user_id);

select protect_user_table('payment_customers');
select protect_user_table('subscriptions');
revoke insert, update, delete on payment_customers, subscriptions from winnowbox_app;

-- Messages that were handled, so that one sent twice does nothing.
create table payment_events (
  id text primary key,
  type text not null,
  handled_at timestamptz not null default now()
);

-- A lock for work that waits for Stripe, so that no connection stays open meanwhile. It runs out by itself.
create table leases (
  key text primary key,
  token uuid not null,
  until timestamptz not null
);
