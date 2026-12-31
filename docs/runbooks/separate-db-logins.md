# Separate database logins

By default Winnowbox connects to its database with one login, the owner's, and switches to the role `winnowbox_app` for each request. A request that got to run its own SQL could switch back. This page moves to three logins:

| Login | Used by | Can do |
|---|---|---|
| `winnowbox_request` | the running app, for requests | Nothing by itself. It can switch to `winnowbox_app`, where row-level security applies. |
| `winnowbox_auth` | the running app, for sign-in, sign-up and one's account | The sign-in tables. It can switch to `winnowbox_admin` (the Accounts page, alerts and the help assistant's daily counts) and, with payments on, to the payment tables. |
| the owner | the deploy step, and you | Migrations and scripts run by hand (such as `remove_unused_accounts.py`). The running app no longer has its address. |

Nothing changes until you do these steps. Plan for 20 minutes. Run the commands on your own computer, from a copy of the repository that matches what is deployed. You need `psql` 15 or later, `gcloud` signed in, `gh` signed in and the project's `.venv`.

**What this does not do.** Which person a request belongs to is still a setting the app makes on the connection. Someone who could run any SQL on a request connection could set it to another person's id and read that person's rows. What they could no longer do: turn row-level security off, change or drop tables, or read passwords and sessions. The auth login can read and change accounts and sessions, because sign-in has to.

## Before you start

1. The app is deployed with a version that has this page, and works.
2. Take a backup, or note the time so you can use Neon's point-in-time restore.
3. Have the owner's connection string. Use Neon's **direct** address for it (no `-pooler` in the host):

   ```
   read -rs DATABASE_OWNER_URL && export DATABASE_OWNER_URL
   ```

## 1. Make the logins

Make two passwords and keep them in your password manager (on a Mac, also in the Keychain if you like). Do not make these logins in the Neon console: a role made there gets owner-like rights, and the app will refuse it.

```
export WINNOWBOX_REQUEST_PASSWORD="Wb1-$(openssl rand -hex 32)"
export WINNOWBOX_AUTH_PASSWORD="Wb1-$(openssl rand -hex 32)"
psql "$DATABASE_OWNER_URL" --single-transaction -v ON_ERROR_STOP=1 -f scripts/db_logins.sql
```

If payments are on (`PAYMENTS_MODE` is not `off`), add `-v billing=1`.

This only adds roles and rights. The app keeps working as before.

## 2. Write the two connection strings

Each one is the app's current connection string (Neon's **pooled** address) with the user and password replaced:

```
postgresql://winnowbox_request:PASSWORD@HOST-pooler/DATABASE?sslmode=require
postgresql://winnowbox_auth:PASSWORD@HOST-pooler/DATABASE?sslmode=require
```

Check that both let you in, for example `psql "<the string>" -c "select current_user"`.

## 3. Tell the deploy step to migrate

The app can no longer migrate at start-up, so GitHub does it just before each deploy.

```
gh secret set DATABASE_OWNER_URL     # paste the owner's direct address when asked
gh variable set DB_LOGINS --body split
```

## 4. Store the new addresses and deploy

```
.venv/bin/python scripts/set_secrets.py --project YOUR_PROJECT --db-logins
```

It asks for the two strings (hidden) and saves them in `winnowbox-core` as `request_database_url` and `auth_database_url`, and removes `database_url`. New instances of the app read this at once, so go on straight away: run the latest CI run on `main` again (`gh run rerun <id>`), or push.

## 5. Verify

1. The deploy job says `Migrations applied: none, up to date.` (or names them) and then `Deployed and checked`.
2. The app's log has `started:` and no `IsolationError`. At start-up the app checks both logins and refuses to run if either can do more than it should.
3. In the app: sign out, sign in, open the inbox, change a setting.

## If something is wrong: go back to one login

```
.venv/bin/python scripts/set_secrets.py --project YOUR_PROJECT --one-login
gh variable delete DB_LOGINS
```

Then run the deploy again. The roles can stay; they do nothing while unused. To remove them too, after the app is back on one login:

```
psql "$DATABASE_OWNER_URL" --single-transaction -v ON_ERROR_STOP=1 -f scripts/db_logins_undo.sql
gh secret delete DATABASE_OWNER_URL
```

## Later changes

- A migration that adds a table with a person's data needs nothing here (`protect_user_table` covers it).
- A migration that adds a sign-in or payment table must add its rights to `scripts/db_logins.sql`, and you run that script again (with the same passwords).
- After updating the app to a version that changes `scripts/db_logins.sql`, run it again. Migrations `0022` (people's own AI accounts) and `0023` (the hosted AI) are such versions: run `db_logins.sql` again after them, or the clean-up may not delete old OpenRouter sign-in values or the hosted AI's old daily figures.
- Migration `0024` (jobs for a model on a person's own computer) is one too: run `db_logins.sql` again **after** it has been applied, never before. The clean-up function it writes names the new table, so run too early it fails at the next clean-up and the app won't start.
- Migration `0026` (runs kept 30 days) needs nothing: it replaces the clean-up function itself, keeping who may call it.
- Running `db_logins.sql` again sets the passwords to what you give it, and takes billing away unless you add `-v billing=1`.

## Rolling back migrations

Only when going back to an older version of the app. Take a backup, stop the app or deploy the old version first, run `db_logins_undo.sql` if you have separate logins, then go from the newest down. Each script says what data it deletes.

```
for n in 0026 0025 0024 0023 0022 0021 0020 0019 0018 0017 0016 0015 0014 0011 0010 0009 0008 0007 0006; do
  psql "$DATABASE_OWNER_URL" --single-transaction -v ON_ERROR_STOP=1 -f scripts/rollback_$n.sql || break
done
```

`0026` has to be undone when going back past it **with one login too** (docs/SETUP.md, "Going back to an older version"): without it an unfinished Fresh Start run that has expired can block a new one. Stop at the version you need. The current app applies them again when it starts (one login) or deploys (separate logins).
