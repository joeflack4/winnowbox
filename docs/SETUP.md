# Set up your own Winnowbox

Winnowbox is a private inbox manager for one Gmail account. This page takes you from nothing to your own copy on Google Cloud Run, using a free Postgres database. Allow about an hour. You can stop after step 7: that gives you a working copy in **demo mode**, with made-up emails and nothing connected to your mailbox. Gmail (step 8) and Claude (step 9) are separate, later steps.

**What it costs:** usually nothing. It runs one small container that sleeps when idle, and never more than one at a time. Set a [budget alert](https://console.cloud.google.com/billing/budgets) anyway.

**Where secrets live.** Your login password and the agent token are made on your Mac and kept in its Keychain. Google Secret Manager keeps only their hashes. GitHub holds six deploy settings (not passwords), because a public repository's logs are public. No password, token or key is ever a GitHub secret, a file in the repository, or Terraform state.

## 1. What you need

- A Mac (the scripts keep your password in the Keychain; see the note in step 5 for other systems), with Python 3.13, [Terraform](https://developer.hashicorp.com/terraform/install) 1.9 or newer, [gcloud](https://cloud.google.com/sdk/docs/install) and the [GitHub CLI](https://cli.github.com).
- A GitHub account, and a [Google Cloud](https://console.cloud.google.com) project with billing turned on.
- A free [Neon](https://neon.com) account (or any Postgres that Cloud Run can reach over the internet).
- For step 8, the Google account that owns the mailbox. For step 9, a Claude account that can create routines.

## 2. Make the database

In Neon, create a **new** project (so that nothing is shared with another app) and copy its connection string. It ends in `?sslmode=require`. Put it in your Keychain without typing it on a command line (a value after `-w` would show in the process list; with nothing after `-w`, the command asks you, hidden):

```bash
security add-generic-password -U -s winnowbox-neon-url -a "$USER" -w
```

The app creates its own tables on first start. You don't run any SQL.

## 3. Copy the repository and sign in to Google

```bash
gh repo fork OWNER/winnowbox --clone && cd winnowbox
gh repo set-default YOUR_GITHUB_NAME/winnowbox   # so later commands use your copy
python3.13 -m venv .venv && .venv/bin/pip install -r requirements.txt
gcloud auth login --update-adc
gcloud auth application-default set-quota-project YOUR_PROJECT
gcloud services enable cloudresourcemanager.googleapis.com serviceusage.googleapis.com --project YOUR_PROJECT
```

The last line turns on two free services that Terraform needs. On GitHub, open your copy's **Actions** tab and turn workflows on.

## 4. Create the Google Cloud side with Terraform

```bash
cp terraform/example.tfvars terraform/winnowbox.tfvars     # git ignores it
gh api repos/{owner}/{repo} --jq .id                        # your copy's numeric ID, for the settings file
```

Fill in `winnowbox.tfvars`. Then read the plan before you apply it:

```bash
terraform -chdir=terraform init
terraform -chdir=terraform plan -var-file=winnowbox.tfvars -out=setup.tfplan
terraform -chdir=terraform apply setup.tfplan
```

Terraform **only adds**. It never holds a secret's value. Keep `terraform.tfstate` private and backed up; git ignores it.

**Is this a new project with no GitHub deploys set up?** Set `create_deployer = true`. The plan adds:

| What | Why |
|---|---|
| The accounts `winnowbox-runtime`, `winnowbox-deployer`, `winnowbox-builder` | The app, the deploys and the container builds each get their own account |
| The three secrets `winnowbox-core`, `winnowbox-gmail`, `winnowbox-claude`, all empty | Values come in step 5 |
| For the runtime account, the right to read those three secrets and nothing else | Least privilege |
| Project roles for the deploy and build accounts, and the right for the deployer to act as the other two | So a deploy can build and run the service |
| A workload identity pool and a provider that trusts **only your repository's numeric ID, on `main`, for a push** | Keyless deploys: no key file exists |
| The Google APIs these need | Already-on is fine, and nothing is turned off later |

**Does the project already deploy from GitHub without keys** (for example for another app)? Set `create_deployer = false` and fill in the three existing values in `example.tfvars`: the pool's name, the deploy account and the build account. Terraform then **does not manage or change any of them**. The plan adds only:

| What | Why |
|---|---|
| The account `winnowbox-runtime` | The app's own account |
| The three empty secrets, and the right for that account to read those three only | Same as above |
| The right for the existing deploy account to act as `winnowbox-runtime` | Needed to deploy a service that runs as it |
| One **new provider** in the existing pool, trusting only this repository's ID, on `main`, for a push | The existing provider admits one other repository and is left alone |
| A grant that lets identities from this repository (by ID) act as the existing deploy account | Additive: its other grants stay |
| The Secret Manager API (already on is fine) | |

Two things to know about sharing a deploy account. It already holds project-wide Cloud Run rights, so this repository's `main` branch could deploy any service in the project. Only you can merge to `main`, but treat that branch as trusted. And the existing deploy account needs no other change.

## 5. Add the secrets

```bash
.venv/bin/python scripts/set_secrets.py --project YOUR_PROJECT
```

It reads the database address from the Keychain item `winnowbox-neon-url` (or asks, hidden), makes a login password (24 random bytes) and an agent token, and saves both in your Keychain as `winnowbox-password` and `winnowbox-agent-token`. Google receives only their hashes, in `winnowbox-core`, together with the database address and a session key. The two other secrets get an empty `{}` so that the service can start.

Running it again is safe: it changes only what is missing or wrong, keeps your other fields, and adds a new secret version only if something changed. Old versions are disabled and then destroyed, but only after the new one has been read back and checked. That keeps you inside the free allowance of six active versions. Add `--keep-old-versions` to keep the disabled ones.

It prints only field names. To copy your password: `security find-generic-password -s winnowbox-password -w | pbcopy`.

*Not a Mac?* The Keychain is a Mac feature. Add `--show-once` and the script prints the new password and agent token one time, for your password manager. Nothing is kept for later runs, so each run then makes new ones.

## 6. Give GitHub the settings

Six deploy settings (secrets, because a public repository's logs are public) and four variables:

```bash
terraform -chdir=terraform output -json deploy_settings |
  python3 -c 'import json,sys; [print(f"{k}={v}") for k, v in json.load(sys.stdin).items()]' | gh secret set -f -
gh variable set GMAIL_MODE --body demo
gh variable set RUNNER_MODE --body demo
gh variable set RUNNER_DELIVERY --body callback
```

| Secret | Holds |
|---|---|
| `GCP_PROJECT_ID`, `GCP_REGION` | Where the service runs |
| `GCP_WIF_PROVIDER` | The keyless trust entry from step 4 |
| `GCP_DEPLOYER_SA`, `GCP_BUILDER_SA`, `GCP_RUNTIME_SA` | The three accounts |

| Variable | Values | Meaning |
|---|---|---|
| `DEPLOY` | `true` | Turns deploys on. Anything else, or unset, tests only |
| `GMAIL_MODE` | `demo`, `real` | `demo` is a fake mailbox of made-up emails |
| `RUNNER_MODE` | `demo`, `disabled`, `routine`, `local` | `demo` returns canned results; `disabled` turns skill actions off |
| `RUNNER_MAX_FIRES_PER_HOUR` | whole number, 1 to 10000 | Optional. Only the fallback for how many AI skill runs may start per hour (default 600). The **Claude runs per hour** setting on the Settings page overrides it, so you rarely need this |
| `RUNNER_MAX_CONCURRENT_RUNS` | whole number, 1 to 100 | Optional. Only the fallback for how many AI skill runs may be active at once (default 5); the rest are queued. The **Claude runs at once** setting on the Settings page overrides it |
| `PAYMENTS_MODE` | `off`, `test`, `live` | Payment. Leave it unset (off). Turning it on needs a Stripe account, the secret `winnowbox-stripe` and deploy changes ([plan](plans/accounts-and-fresh-start.md)) |
| `SIGNUPS_OPEN` | `0`, `1` | `1` lets anyone make an account (step 11). Unset means closed |
| `GOOGLE_SIGN_IN` | `0`, `1` | `1` turns on "Continue with Google" on the sign-in page. Needs the secret `winnowbox-google` first (step 11). Unset means off |
| `LLM_MODE`, `LLM_MODEL` | `off`, `huggingface`; a model name | Who suggests labels in Fresh Start. `huggingface` needs the secret `winnowbox-hf` |
| `SKILLS_AI` | `0`, `1` | `1` lets the model of `LLM_MODE` answer the owner's gallery skills. Needs `LLM_MODE=huggingface`. Unset means off (see below) |
| `HOSTED_AI` | `0`, `1` | `1` lets every account switch on the hosted AI, on your Hugging Face token. Unset means off. Needs `LLM_MODE=huggingface` (see below) |
| `HOSTED_AI_DAILY_USD`, `HOSTED_AI_DAILY_USD_ALL` | dollars, such as `10` or `0.50` | The hosted AI's limit per UTC day for one person, and for everyone together. Default 10 each. `0` lets nobody but you use it |
| `RUNNER_DELIVERY` | `callback`, `connector` | `callback` (the default) has Claude report back and the app make the Gmail change itself |

Before the first deploy, check that the planned address is free, so that no other service is replaced. The service is called `winnowbox`, and its address is `https://winnowbox-PROJECTNUMBER.REGION.run.app`. Request it and expect a 404:

```bash
curl -s -o /dev/null -w '%{http_code}\n' "https://winnowbox-$(gcloud projects describe YOUR_PROJECT --format 'value(projectNumber)').YOUR_REGION.run.app/"
```

## 7. Deploy and sign in

```bash
gh variable set DEPLOY --body true
git commit --allow-empty -m "Deploy" && git push
```

Every push to `main` is tested, and **after all the tests pass** it is deployed, only when `DEPLOY` is `true`. The deploy job never runs for a pull request, so a change that isn't merged can't reach your Google account. After the deploy it requests three things and nothing else, and never signs in: `/api/health` (expects 200), `/` (the login page) and `/api/inbox` (expects 401).

Find the address and open it (use the Keychain command from step 5 for the password):

```bash
echo "https://winnowbox-$(gcloud projects describe YOUR_PROJECT --format 'value(projectNumber)').YOUR_REGION.run.app"
```

Use exactly this address: Cloud Run also gives the app a second one, and signing in there is refused. The address contains your Google project number. The deploy log hides it; don't paste it in public places. Every page then shows "Demo mode: made-up emails."

## 8. Connect Gmail

You do this once, and only the mailbox's owner can.

1. Signed in to Google **as the mailbox account**, create a new Google Cloud project for the sign-in. It needs no billing. Choose the **Personal** audience when asked: such an app works only for your own account, shows no warning screen, and its refresh token does not expire after 7 days. The choice can't be changed later. (If it is not offered, use an External app, publish it to "In production" and accept one unverified-app warning. Never leave it in "Testing": its tokens die after 7 days.)
2. In that project, enable the **Gmail API**, then create an OAuth client of type **Desktop app** and download its JSON file.
3. Run, using that file's path:

   ```bash
   .venv/bin/python scripts/gmail_connect.py --project YOUR_PROJECT --client-file PATH_TO_CLIENT_FILE.json
   ```

   It asks which mailbox you expect, opens Google's consent page, and receives the answer on a loopback address of your computer (random port, one-time state, PKCE). It asks for one permission, `gmail.modify`, which can read, label, archive, trash and send but can never delete permanently. If the mailbox that signed in differs from the one you typed, nothing is saved. Otherwise it saves the client ID and secret, the refresh token and the address to `winnowbox-gmail`, and prints `Saved. Mailbox matches.` It offers to delete the client file at the end; say yes.
4. Switch to real mode. A fake runner may never act on real mail, so set the runner at the same time:

   ```bash
   gh variable set GMAIL_MODE --body real
   gh variable set RUNNER_MODE --body disabled
   git commit --allow-empty -m "Switch to real mode" && git push
   ```

Secrets are read when an instance starts, so a deploy is how a change takes effect at once. If Gmail later stops working, the refresh token has probably been revoked, unused for six months, or invalidated by a password change: run the script again.

**Running the script again with the same mailbox deletes nothing.** With **another address**, nothing is deleted either: the app reads no mail until you answer in **Settings**, then **Gmail**. Either delete what was stored (the history of actions and runs, Fresh Start runs, saved subjects and labels, your agreement to the hosted AI), or keep it because it is the same mailbox with a new address. Labels, actions, rules and settings stay either way.

**To disconnect,** open **Settings** in the app, then **Gmail**, then **Disconnect**. It ends the permission at Google, deletes the same, and stops using the key, also after a deploy. To connect again, run the script and deploy. Do this **before** you remove the secret or set `GMAIL_MODE` back to `demo`: without the key the app has no Disconnect button, and removing the access at Google or the secret deletes nothing by itself.

### Clearing old runs while the server sleeps (optional)

Runs are deleted 30 days after they were started. The app clears them when it starts, about every quarter of an hour while it is in use, and, for the person asking, before their request. The database also leaves expired runs out of everything read for a person: one is never shown or used, deleted or not. The server sleeps when nobody uses it, though, and then nothing is deleted until the next visit. To limit that to about a day, have something ask for `/api/health` once a day, which wakes the app. With Google's Cloud Scheduler (it has a small free allowance per billing account; check the current price):

```bash
gcloud services enable cloudscheduler.googleapis.com --project YOUR_PROJECT
gcloud scheduler jobs create http winnowbox-daily-wake --project YOUR_PROJECT --location YOUR_REGION \
  --schedule "17 4 * * *" --uri "https://YOUR-ADDRESS/api/health" --http-method GET
```

## 9. Connect Claude (optional)

Skill actions (classify, organize, list job postings, apply to jobs) need a Claude Code routine. Create one by following `docs/runner/ROUTINE_PROMPT.md` and `docs/runner/SKILL_CONTRACT.md` (written with the runner package), and give its environment the agent token:

```bash
security find-generic-password -s winnowbox-agent-token -w | pbcopy
```

Then store the routine's fire URL and token. The script asks for both with hidden input:

```bash
.venv/bin/python scripts/set_secrets.py --project YOUR_PROJECT --claude
gh variable set RUNNER_MODE --body routine
```

Deploy again. Another computer can run the skills instead: set `RUNNER_MODE=local` and follow the instructions in `scripts/local_runner.py`.

## 10. Switching modes

Change a variable with `gh variable set NAME --body VALUE`, then deploy again (push to `main`, for example an empty commit).

| `GMAIL_MODE` | `RUNNER_MODE` | Result |
|---|---|---|
| `demo` | `demo` | Made-up emails, canned results. The first deploy |
| `real` | `disabled` | Your mailbox, no skill actions. After step 8 |
| `real` | `routine` or `local` | Your mailbox and skill actions. After step 9 |
| `real` | `demo` | **Refused at start-up**: a fake runner must never seem to act on real mail |

If `GMAIL_MODE=real` but nothing is connected, the app starts and shows "Gmail is not connected". Nothing ever switches from real to demo on its own after an error.

## 11. Sign-in address and password

The first time, sign in as `owner@localhost` with the password from step 5. Then set your own address:

```bash
.venv/bin/python scripts/owner_account.py email
```

**Forgot the password?** This makes a temporary one, saves it in your Keychain as `winnowbox-temp-password`, and signs you out everywhere. The app asks for a new password at the next sign-in:

```bash
.venv/bin/python scripts/owner_account.py temporary-password
```

Once the app has a password for you, the one in `winnowbox-core` is no longer used.

**Other people** can make accounts when `SIGNUPS_OPEN` is `1` (a repository variable; anything else means closed). They get a sample mailbox of made-up emails, and never your Gmail, Claude or settings.

### Accounts nobody used

People can delete their own account in Settings. Removing accounts that were never used is **switched off**: nothing runs it by itself. This lists what it would remove, and changes nothing:

```bash
.venv/bin/python scripts/remove_unused_accounts.py --months 6
```

To remove them, run it again with `--delete`. It shows the list and the database host, and asks you to type the number of accounts. This can't be undone, so take a database backup first. To have it happen regularly you would have to set up a schedule yourself; there is none. Before you do, say in the privacy policy (`docs/PRIVACY.md`) how long unused accounts are kept.

### Sign in with Google (optional)

Off until you do all of this. Nothing in the app changes before the last step. It lets people choose **Continue with Google** on the sign-in page instead of a password. It only learns who they are: it asks Google for `openid`, `email` and `profile`, never for mail. Use a client of its own, not the Gmail one from step 8.

1. [Create a Google Cloud project](https://console.cloud.google.com/projectcreate) for the sign-in, separate from the Gmail one, for example "Winnowbox sign-in". It needs no billing and no APIs.
2. In that project, open [Google Auth Platform](https://console.cloud.google.com/auth/overview) and choose **Get started**. Give the app name people will see ("Winnowbox") and a support email, choose the audience **External**, give a contact email, and agree to the policy. Don't upload a logo: a logo needs Google's brand review, and without one nothing is reviewed.
3. On [Audience](https://console.cloud.google.com/auth/audience), choose **Publish app**, so that the status is **In production**. In "Testing" only the people you list can sign in, and their sign-in ends after 7 days.
4. On [Data access](https://console.cloud.google.com/auth/scopes), choose **Add or remove scopes** and tick only these three, then save: `openid`, `.../auth/userinfo.email`, `.../auth/userinfo.profile`. All three are non-sensitive, so Google asks for no verification and shows no warning screen. Never add a Gmail scope here.
5. On [Clients](https://console.cloud.google.com/auth/clients), choose **Create client**, type **Web application**. Leave "Authorised JavaScript origins" empty. Under **Authorised redirect URIs** add exactly this, with the address from step 7:

   ```
   https://YOUR-ADDRESS/api/auth/google/callback
   ```

   Create it and keep the page open: it shows the client ID and the client secret.
6. Make the secret, and let the app's account (and nothing else) read it. This is the project the app runs in, not the new one:

   ```bash
   gcloud secrets create winnowbox-google --project YOUR_PROJECT --replication-policy automatic
   gcloud secrets add-iam-policy-binding winnowbox-google --project YOUR_PROJECT \
     --member "serviceAccount:winnowbox-runtime@YOUR_PROJECT.iam.gserviceaccount.com" \
     --role roles/secretmanager.secretAccessor
   ```

7. Store the two values. The script asks for each with hidden input, and they are never arguments or output:

   ```bash
   .venv/bin/python scripts/set_secrets.py --project YOUR_PROJECT --google
   ```

8. Turn it on and deploy. The deploy names the secret only when this variable is `1`, because a deploy fails when a secret it names doesn't exist:

   ```bash
   gh variable set GOOGLE_SIGN_IN --body 1
   git commit --allow-empty -m "Turn on Google sign-in" && git push
   ```

To turn it off again, set the variable to `0` and deploy.

**Who gets in.** Someone who signed in with Google before gets their account back, found by Google's own id for them and not by their address. Someone new gets an account only while `SIGNUPS_OPEN` is `1`, with the sample mailbox. An address that already has a password account is **never** linked because the addresses match: that person sees a page that says to sign in with the password. An account made with Google has no password and can't set one yet.

**Your own account** is linked only by this command, which you run. It asks for your Google address and opens a window of 30 minutes. Choose **Continue with Google** with that address in that time, and from then on Google opens your account too. Your password keeps working.

```bash
.venv/bin/python scripts/owner_account.py link-google
.venv/bin/python scripts/owner_account.py unlink-google   # undo
```

To replace the agent token, delete its Keychain item, run the script without options (it makes a new one and stores its hash), then update the routine's environment:

```bash
security delete-generic-password -s winnowbox-agent-token
.venv/bin/python scripts/set_secrets.py --project YOUR_PROJECT
```

### Let people connect their own Gmail (optional)

Off until you do all of this. Without it, everybody but you works on the sample mailbox. With it, Settings shows them **Connect Gmail**. Your own connection from step 8 stays as it is and isn't part of this.

**Who can use it.** `gmail.modify` is one of Google's restricted permissions, and Google hasn't verified this app. So only people you put on a test list (100 at most) can connect, Google shows them a warning first, and each connection ends after 7 days. Then the app says so and offers **Reconnect**. Verification for everybody costs money and a yearly outside check ([issue #49](https://github.com/joeflack4/winnowbox/issues/49)).

1. [Create a Google Cloud project](https://console.cloud.google.com/projectcreate) for it, for example "Winnowbox Gmail". Not the sign-in one: the test list and the warning belong to a whole project. It needs no billing.
2. In that project, [enable the Gmail API](https://console.cloud.google.com/apis/library/gmail.googleapis.com).
3. Open [Google Auth Platform](https://console.cloud.google.com/auth/overview), choose **Get started**: app name "Winnowbox", a support email, audience **External**, a contact email, and agree to the policy.
4. On [Audience](https://console.cloud.google.com/auth/audience), leave the status on **Testing** and add each person's Google address under **Test users**.
5. On [Data access](https://console.cloud.google.com/auth/scopes), choose **Add or remove scopes**, add only `https://www.googleapis.com/auth/gmail.modify`, and save.
6. On [Clients](https://console.cloud.google.com/auth/clients), create a client of type **Web application** with this **Authorised redirect URI**, and keep the page open:

   ```
   https://YOUR-ADDRESS/gmail/callback
   ```

7. Make the secret and let the app's account read it, as in step 6 of the sign-in above, but with the name `winnowbox-gmail-connect`. Then store the client. The script asks with hidden input, and makes the key that people's tokens are encrypted with:

   ```bash
   .venv/bin/python scripts/set_secrets.py --project YOUR_PROJECT --gmail-connect
   ```

8. Turn it on and deploy:

   ```bash
   gh variable set GMAIL_CONNECT --body 1
   git commit --allow-empty -m "Let people connect their Gmail" && git push
   ```

**To turn it off**, set the variable to `paused` and deploy: connected mailboxes are no longer used, people see the sample mailbox, and they can still disconnect. With `0` the app has no key any more, so it can't revoke anything at Google: use that only when nobody is connected.

**What is kept.** One row for each person in `gmail_connections`: Google's refresh token and the mailbox's address, encrypted with AES-256-GCM and tied to that person, plus a keyed hash of the address. The key is only in Secret Manager. If it is lost or replaced, everybody has to connect again. Disconnecting, and deleting the account, revoke the token at Google and delete the row (with `GMAIL_CONNECT` at `1` or `paused`).

**No AI on connected mail, unless you say so.** Claude skills stay off for these mailboxes. Whether a person's own AI may read their connected Gmail is the repository variable `CONNECTED_GMAIL_AI`: `off` (the default), `clicks` (only Classify and gallery skills on emails they tick or click) or `all` (Classify all and Fresh Start too). Read [Google's rule for AI tools](research/google-ai-tools-rule.md) before you change it, then deploy.

**Try it on your computer** without Google: `e2e/fake_google.py` stands in for it, with made-up people and mail (`npm test -- gmail-connect` in `e2e/`).

### Bot check on sign-up (optional)

Off until you do all of this. With it off, the sign-up page shows nothing extra and the app never contacts Cloudflare. With it on, making an account with a password needs a passed [Cloudflare Turnstile](https://developers.cloudflare.com/turnstile/) check. Signing up with Google doesn't, because Google does its own checks. Turnstile is free; you need a Cloudflare account, but your app doesn't have to be hosted there.

1. In the Cloudflare dashboard, open **Turnstile** and choose **Add widget**. Name it "Winnowbox sign-up", add your app's hostname (from step 7, without `https://`), and keep the mode **Managed**.
2. Keep the page open: it shows the **site key** and the **secret key**.
3. Make the secret, and let the app's account (and nothing else) read it:

   ```bash
   gcloud secrets create winnowbox-turnstile --project YOUR_PROJECT --replication-policy automatic
   gcloud secrets add-iam-policy-binding winnowbox-turnstile --project YOUR_PROJECT \
     --member "serviceAccount:winnowbox-runtime@YOUR_PROJECT.iam.gserviceaccount.com" \
     --role roles/secretmanager.secretAccessor
   ```

4. Store the two keys. The script asks for each with hidden input:

   ```bash
   .venv/bin/python scripts/set_secrets.py --project YOUR_PROJECT --turnstile
   ```

5. Turn it on and deploy:

   ```bash
   gh variable set TURNSTILE --body 1
   git commit --allow-empty -m "Turn on the sign-up bot check" && git push
   ```

Then make a test account. If nobody can sign up, set the variable to `0`, deploy, and check the two keys. The check fails closed: when Cloudflare doesn't answer, no account is made.

### The Accounts page, and switching an account off

Signed in as the owner, open **Settings**, then **Accounts** (`/owner`). It lists every account with when it was made, when it last signed in, its features and its Fresh Start use. The switch turns an account off: it is signed out at once and can't sign in by password or Google until you switch it on again. Nothing is deleted. Your own account can't be switched off. Each switch is recorded in the `account_switches` table. For everyone but you, the page and its API answer "not found".

### Cap what Fresh Start can cost (do this at Hugging Face)

The app's limits (`FRESH_START_DEMO_LIMIT`, `FRESH_START_DAILY_LIMIT`) are its own. For a limit it can't get past, set one at Hugging Face: keep the account on prepaid credit with auto-recharge off, or set a spending limit for Inference Providers in [billing settings](https://huggingface.co/settings/billing), and give `winnowbox-hf` a token that may only make inference calls.

### Turn on gallery skills with a real AI

Off by default. With it on, the subject and text of the emails you run a skill on (and, for some skills, the sender or date) go to Hugging Face and the company running the model ([privacy](PRIVACY.md)); the answer is not saved. Sample accounts and connected mailboxes are not affected.

1. Set up the model as for Fresh Start: a Hugging Face account with a limit (above), the secret `winnowbox-hf`, and the repository variable `LLM_MODE=huggingface`. `LLM_MODEL` chooses another model. This also gives Fresh Start a real model.

   What starts costing you: `LLM_MODE=huggingface` makes your own Fresh Start runs use your token, and `SKILLS_AI=1` your own skill runs. Neither lets anyone else spend it: that takes `HOSTED_AI=1` (below).
2. Before switching on, test the model with made-up attacks: `WINNOWBOX_HF_FILE=path/to/hf.json python scripts/try_skills.py`, and read what it prints.
3. Set the repository variable `SKILLS_AI=1`, then deploy. To turn it off, set `SKILLS_AI=0` and deploy. A run is one call to the model: a skill on several emails can share one, but one set to **One email at a time**, or Draft a reply, takes a run for each email.

Each run is one request, at most two are answered at once, and each has about 50 seconds in all. You have no daily limit; what your runs cost is counted. With the default model a run costs about 0.03 of a cent, and at most about 0.2 of a cent (very long emails).

### Offer the hosted AI to other people

Other people can switch on **Use Winnowbox's hosted AI** under Settings, Privacy: your Hugging Face token answers for them, within a daily limit in dollars. It is off for each of them until they agree to the text shown there. It is off for the whole deployment until you set `HOSTED_AI=1`; until then, or without a token, the switch shows as not available.

What starts costing you: from `HOSTED_AI=1` on, other accounts that switch it on spend your Hugging Face credit, up to `HOSTED_AI_DAILY_USD_ALL` (10 dollars) a day for all of them together. `LLM_MODE=huggingface` alone costs only for your own use.

1. Set up the model as for Fresh Start: the secret `winnowbox-hf` and the repository variable `LLM_MODE=huggingface` (this also gives Fresh Start on your own mailbox the real model). Then set the repository variable `HOSTED_AI=1`.
2. `LLM_MODEL` must be a model with a price in `app/ai/hosted.py` (`PRICES`): today only the default, `openai/gpt-oss-20b:deepinfra`. Another one is not offered, because it would look free. Check the price there against the provider's before switching on.
3. Set `HOSTED_AI_DAILY_USD` (each person) and `HOSTED_AI_DAILY_USD_ALL` (everyone) if 10 dollars a day is not right, then deploy.
4. Cap the spending at Hugging Face as well (above).
5. People who connected their own Gmail also need `CONNECTED_GMAIL_AI`; without it no AI reads their mail, switch or not.

The cost of each request is counted from the tokens the provider reports, reserved at the most it can be before asking. You are alerted when half of everyone's limit is used, and when all of it is (once a day each). You have no limit, and your use doesn't count towards everyone's. `FRESH_START_DEMO_LIMIT` and `FRESH_START_DAILY_LIMIT` now limit only the built-in sorter of sample mailboxes, which costs nothing.

### People's own AI accounts

People can connect their own AI account under **Your AI** in Settings ([plan](plans/ai-accounts.md)): an API key of OpenAI, Anthropic, Google Gemini, Hugging Face, OpenRouter, Groq, Together, DeepInfra, Fireworks or Mistral, or a sign-in with OpenRouter, which needs no registration. They choose who answers; nothing changes that by itself. Their provider bills them, and your daily limits don't apply to them. Each person has one request to their provider under way at a time, and six at once for everyone but you.

**It needs the secret `winnowbox-gmail-connect`** (step 7 of the section above): their keys are encrypted with a key derived from it, so there is no new secret. The app is given that secret only when `GMAIL_CONNECT` is `1` or `paused`; without it, Settings says accounts can't be connected. If the secret is replaced, people have to enter their keys again.

On a sample mailbox, a person who chose no AI gets the built-in examples and keyword sorter. Your `LLM_MODE` model, on your token, is used for you only.

For your own computer, `e2e/fake_ai.py` stands in for every provider (`npm test -- own-ai` in `e2e/`).

### Separate database logins (optional)

To give requests and sign-in database logins of their own, so that the running app never holds the database owner's, follow [runbooks/separate-db-logins.md](runbooks/separate-db-logins.md). It is off until you do.

### Going back to an older version

Deploying an older version of the app does not undo the database changes of a newer one. Most need nothing, but **version 0026 (runs kept 30 days) has to be undone, with one database login too.** Without that, the older app can't see an expired Fresh Start run that is still stored, and an unfinished one then stops you starting a new one. Take a backup, deploy the older version, then run, with the database's owner address (`DATABASE_URL`, or `DATABASE_OWNER_URL` with separate logins):

```bash
psql "$DATABASE_URL" --single-transaction -v ON_ERROR_STOP=1 -f scripts/rollback_0026.sql
```

The newer version applies it again when it is next deployed. What was deleted can't be brought back. [Separate database logins](runbooks/separate-db-logins.md#rolling-back-migrations) has the order for undoing several.

## 12. Error alerts and the error log

The app logs every unhandled error with its stack frames and exception type only (no message text, request, or variables, so no email content). Google Error Reporting groups them, and Terraform sets up an email alert.

- Put `alert_email = "you@example.com"` in your private `winnowbox.tfvars` (never in the repository) and apply as in step 4. It adds the Error Reporting and Monitoring APIs, an email notification channel "Winnowbox error alerts (email)" and an alert policy "Winnowbox: error in logs". The policy fires on any log entry of severity ERROR or worse from the `winnowbox` service, sends at most one email per 30 minutes, and closes itself after a day. Leave `alert_email` empty to skip the alert.
- Look at the errors: [jf4.dev/winnowbox-logs](https://jf4.dev/winnowbox-logs) opens Error Reporting for the service. For raw logs, use Logs Explorer with `resource.type="cloud_run_revision" resource.labels.service_name="winnowbox" severity>=ERROR`.
- **Alerts to you** use the same policy, as entries that start "Winnowbox owner alert:". One is sent when the daily AI limit for everyone is reached (once a day), two for the hosted AI (at half and at all of everyone's limit, once a day each), and one when sign-ups jump: more than 10 new accounts in an hour, at most once an hour. Change the 10 with `gh variable set SIGNUP_ALERT_PER_HOUR --body 25` and deploy. Because the policy emails at most once per 30 minutes, an alert right after another error may not send its own email: the entry is still in the log.
- Test the alert without touching the app (this sends one email): `gcloud logging write winnowbox-test-error --project YOUR_PROJECT --severity ERROR --payload-type json --monitored-resource-type cloud_run_revision --monitored-resource-labels service_name=winnowbox,revision_name=test,location=YOUR_REGION '{"severity":"ERROR","message":"TEST: winnowbox error alert check\nTraceback (most recent call last):\n  File \"/app/x.py\", line 1, in f\nRuntimeError","serviceContext":{"service":"winnowbox"}}'`

## 13. Remove everything

1. Delete the Cloud Run service: `gcloud run services delete winnowbox --region YOUR_REGION --project YOUR_PROJECT`.
2. Run `terraform -chdir=terraform destroy -var-file=winnowbox.tfvars`. It removes only what it created, including the three secrets and their stored values. With `create_deployer = false`, the shared deploy accounts and pool stay as they were.
3. Delete the Neon project, and the Gmail sign-in project in Google Cloud. Remove the app at [myaccount.google.com/permissions](https://myaccount.google.com/permissions). If you set up Google sign-in (step 11), delete its project too, and its secret, which Terraform doesn't know: `gcloud secrets delete winnowbox-google --project YOUR_PROJECT`. Likewise `winnowbox-agents-app-key`, if you turned on the help assistant (delete the `HELP_URL` variable and deploy first).
4. Delete the Claude routine.
5. Delete the Keychain items: `for s in winnowbox-password winnowbox-agent-token winnowbox-neon-url; do security delete-generic-password -s $s; done`.
6. Delete the GitHub secrets and variables, or the repository.

## A model on your own computer

Each person can have Classify, their skills and Fresh Start answered by a model on their own computer, with Ollama, LM Studio or another OpenAI-style program. There is nothing for you to deploy. The person sets it up in Settings, under **Your AI**, which shows these steps with your site's own address filled in.

- It works in Chrome, Edge and Firefox on a computer. Safari blocks it. The browser may ask permission to reach apps on the computer.
- The page talks to the program at `127.0.0.1`; the person chooses only the port. Your server never contacts it.
- **Ollama:** `ollama pull qwen3.5:4b`, then allow your site's address only, never `*`, and restart Ollama. Mac: `launchctl setenv OLLAMA_ORIGINS "https://your-address"`. Windows: a user environment variable `OLLAMA_ORIGINS`. Linux: `sudo systemctl edit ollama.service`, add `Environment="OLLAMA_ORIGINS=https://your-address"` under `[Service]`, reload and restart. This opens Ollama's whole API to your site, not only asking a model (its pages could also list, download and delete models). If `OLLAMA_ORIGINS` already has a value, add your address after it with a comma instead of replacing it. To undo: Mac, `launchctl unsetenv OLLAMA_ORIGINS` (or set it again without your address); Windows, take the address out of the variable; Linux, take it out in `sudo systemctl edit ollama.service`. Then restart Ollama.
- **LM Studio:** start the server, switch on both **Enable CORS** and **Require Authentication**, and paste an API token in Settings. CORS alone lets any website ask the model. To undo, switch CORS off and delete the token. LM Link can answer with a model on another linked computer: turn it off to keep email on this one.
- Classify on it asks for up to 5 emails a request, and the page has to stay open. Classify all says first about how many requests, then roughly how long is left, and can be stopped. There is no cost and no daily limit. The owner's Classify stays with Claude until they switch it over in **Your AI**.
- Classify, a gallery skill or Fresh Start reads a connected Gmail only as far as `CONNECTED_GMAIL_AI` allows, as for every AI.

## The help assistant (optional)

Off until you do all of this. With it off there is no robot, no switch and no help pages, and the app calls no help service. See [what it does](help-assistant.md) and [what is sent](PRIVACY.md#the-help-assistant).

It needs a help service that answers the `/v1/help` requests Winnowbox makes. The service is not part of this repository, so you need one that has been set up for your copy, under the client name `winnowbox`, and its address and app key.

| Setting | Where it goes | Value |
|---|---|---|
| `HELP_URL` | GitHub repository variable | The service's `https://` address |
| `HELP_APP_KEY` | Google Secret Manager, secret `winnowbox-agents-app-key` | The app key the service gave you: the value alone, not JSON |

1. Make the secret, and let the app's account (and nothing else) read it. The second command asks for the key without showing it:

   ```bash
   gcloud secrets create winnowbox-agents-app-key --project YOUR_PROJECT --replication-policy automatic
   read -rs KEY && printf %s "$KEY" | gcloud secrets versions add winnowbox-agents-app-key --project YOUR_PROJECT --data-file=-; unset KEY
   gcloud secrets add-iam-policy-binding winnowbox-agents-app-key --project YOUR_PROJECT \
     --member "serviceAccount:winnowbox-runtime@YOUR_PROJECT.iam.gserviceaccount.com" \
     --role roles/secretmanager.secretAccessor
   ```

2. Give the address and deploy:

   ```bash
   gh variable set HELP_URL --body https://YOUR-HELP-SERVICE
   git commit --allow-empty -m "Turn on the help assistant" && git push
   ```

   A repository variable can show in the deploy log, so don't use an address that is itself a secret.

When the app starts, it sends the service the pages it answers from: the user parts of the README, this guide, the privacy policy, the terms and a few more (`app/help/pages.py` lists them). It sends them again only when they have changed. To turn the assistant off again, run `gh variable delete HELP_URL` and deploy. To remove it for good, do that first, and only then delete the secret: a deploy that still names a missing secret fails.

**When the service's scripts change,** the app stops passing them on (its log says which one, and there is no robot) until you take in the new version. Read the changes to the four scripts, then, from a copy of them that you trust, write their checksums and deploy:

```bash
.venv/bin/python scripts/help_checksums.py PATH_TO_THE_SCRIPTS > app/help/scripts.sha256
```

On your own computer, set `HELP_URL` (plain `http` is accepted for `localhost`) and `HELP_APP_KEY` in the environment.

## What was tested

The scripts and Terraform files were tested with fakes only: a fake `gcloud`, a fake Keychain, a fake Google sign-in and a fake `curl`. Nothing here was run against a real Google project when this page was written. Terraform was formatted but not validated or applied. The first real deploy is the first real test of step 4 onward.
