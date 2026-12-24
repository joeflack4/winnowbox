-- Sign in with Google (app/core/google_signin.py).
--
-- google_sub is Google's own id for a person ("sub" in the ID token). It never changes, unlike an address, so it
-- is what an account is found by. An account is never given one by matching the email alone: only a new account
-- gets it at once. The owner's account gets it through scripts/owner_account.py, which opens a short window
-- (google_link_email, google_link_until) for one Google address.

alter table users
  add column google_sub text check (length(google_sub) between 1 and 255),
  add column google_link_email text,
  add column google_link_until timestamptz;
create unique index users_google_sub on users (google_sub) where google_sub is not null;

-- One row per sign-in that has gone to Google and not come back yet: ten minutes at most, and used once.
-- The browser holds the random value whose sha256 is id_hash, in a cookie of its own. Nothing here belongs to a
-- person, and the app role can't reach it: only the system connection of the two sign-in routes does.
create table google_sign_in_states (
  id_hash text primary key,
  addr_hash text not null,
  state text not null,
  nonce text not null,
  verifier text not null,
  expires_at timestamptz not null
);
create index google_sign_in_states_expires on google_sign_in_states (expires_at);
create index google_sign_in_states_addr on google_sign_in_states (addr_hash);
