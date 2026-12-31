-- People's own AI accounts, and each person's choice of who answers (app/ai, docs/plans/ai-accounts.md).
-- Expand only. (0021 is used by another change.)
--
-- "sealed" is AES-256-GCM: the person's API key, encrypted with a key derived from the secret
-- winnowbox-gmail-connect and tied to the row's person and provider. "last4" is all that is ever shown of it.
create table ai_connections (
  user_id uuid not null default app_user_id() references users(id) on delete cascade,
  provider text not null check (provider ~ '^[a-z]{1,30}$'),
  sealed bytea not null,
  last4 text not null check (length(last4) <= 4),
  model text not null check (length(model) <= 120),
  state text not null default 'ok' check (state in ('ok', 'refused')),
  confirmed_at timestamptz,
  created_at timestamptz not null,
  updated_at timestamptz not null,
  primary key (user_id, provider)
);

-- Who answers a person's skills and Fresh Start. No row means nobody ('none'). 'local' and 'hosted' can't be chosen
-- yet. Removing the chosen connection removes the row (the foreign key), so the choice goes back to nobody.
create table ai_choice (
  user_id uuid primary key default app_user_id() references users(id) on delete cascade,
  mode text not null check (mode in ('none', 'own', 'local', 'hosted')),
  provider text,
  updated_at timestamptz not null,
  constraint ai_choice_provider check ((mode = 'own') = (provider is not null)),
  foreign key (user_id, provider) references ai_connections (user_id, provider) on delete cascade
);

-- One row per person's sign-in trip to OpenRouter that has not come back: ten minutes at most, used once.
-- state_hash is the sha256 of the state that comes back.
create table ai_oauth_states (
  state_hash text primary key,
  user_id uuid not null default app_user_id() references users(id) on delete cascade,
  verifier text not null,
  expires_at timestamptz not null
);
create index ai_oauth_states_user on ai_oauth_states (user_id, expires_at);

select protect_user_table('ai_connections');
select protect_user_table('ai_choice');
select protect_user_table('ai_oauth_states');
