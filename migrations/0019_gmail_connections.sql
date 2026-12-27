-- Connecting one's own Gmail in the web app (app/core/gmail_oauth.py, app/core/gmail_connections.py).
--
-- One row per person who connected a mailbox. "sealed" is AES-256-GCM: Google's refresh token and the mailbox's
-- address, encrypted with a key that is only in the secret winnowbox-gmail-connect, and tied to the row's person, so
-- it can't be opened as somebody else's. The access tokens Google gives for it are never stored.
-- mailbox_hash is a keyed hash of the address. It is unique, because Google's permission belongs to a mailbox and
-- this app together: two accounts on one mailbox would end each other's connection.
create table gmail_connections (
  user_id uuid primary key default app_user_id() references users(id) on delete cascade,
  id uuid not null default gen_random_uuid(),
  sealed bytea not null,
  mailbox_hash text not null,
  connected_at timestamptz not null,
  constraint gmail_connections_not_the_owner check (user_id <> '00000000-0000-4000-8000-000000000001')
);
create unique index gmail_connections_mailbox on gmail_connections (mailbox_hash);

-- One row per person's trip to Google that has not come back: ten minutes at most, and used once. state_hash is the
-- sha256 of the state that Google hands back. Only the person who started can read or use it (row-level security).
create table gmail_connect_states (
  state_hash text primary key,
  user_id uuid not null default app_user_id() references users(id) on delete cascade,
  verifier text not null,
  expires_at timestamptz not null
);
create index gmail_connect_states_user on gmail_connect_states (user_id, expires_at);

select protect_user_table('gmail_connections');
select protect_user_table('gmail_connect_states');
