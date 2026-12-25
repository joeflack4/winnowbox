# Plan: accounts, sign-up and Fresh Start

**Status:** being built (December 2026). Decisions and the shared API contract for the people and agents building it.

Winnowbox was made for one owner. This change lets other people sign up, and adds **Fresh Start**: sorting a mailbox with thousands of emails and no labels.

## What people get

At sign-up a person picks one or both, and can change it later in Settings:

| Feature key | Name | What it is |
|---|---|---|
| `inbox` | **Everyday inbox** | What Winnowbox already does: sections by label, row actions, Claude skills |
| `fresh_start` | **Fresh Start** | Suggests labels for a big pile of unlabelled email, which the person then approves |

New accounts work on a **sample mailbox** of made-up emails until Gmail can be connected for them (Google has to approve that). Every page says so. The owner keeps the real mailbox.

## Decisions

| Decision | Why |
|---|---|
| **Postgres row-level security keeps people apart**, on top of `user_id` in every key | A forgotten `where` then returns nothing instead of someone else's mail. It fails closed: with no user set, there are no rows |
| **A connection belongs to one user.** Each transaction starts with `set_config('role', 'winnowbox_app', true)` and `set_config('app.user_id', ..., true)` | Works through Neon's pooled endpoint, which keeps nothing between transactions. The app role can't bypass the rules or read `users` and `sessions` |
| **`get_config` returns the user's own settings.** The owner gets the deployed ones. Everyone else gets sample mail, the sample runner and no secrets | Existing code asks the config what it may do, so a new user can't reach the owner's Gmail, Claude routine or tokens |
| **Sessions are rows, not signed values** | They can be ended: at sign-out, and all of them at a password change |
| **The owner's row is made by the migration**, and all existing data goes to it | Nothing is lost, and the old password hash is copied in at first start |
| **Plain Python, not LangGraph or LangChain** | See "Orchestration" |
| **Suggestions wait in Winnowbox as `?Label`, not in Gmail** | Same look and approval as today. Gmail is untouched until approval, and 3,000 emails need one change each instead of two |
| **Payments follow [the MultiPaaS site](https://github.com/joeflack4/multi-paas-site)**: Stripe Checkout and portal, a signed message as the only proof, a stand-in without keys | One way of taking money in both apps. Off until Joe turns it on |

## Orchestration

A Fresh Start run is a fixed list of steps with no choices for the model and no tools:

1. **Collect:** list emails without a label, up to the chosen number.
2. **Pass 1:** sender and subject only, 25 emails per request, sorted by sender so that one sender's emails are judged together.
3. **Pass 2, only if the person chose it, and only for emails still unclear:** the text of the newest message, 5 per request, at most 2,000 characters each. Never attachments. The text is never stored or logged.
4. **Review:** the person approves, changes or rejects. Only then is a label added.

**More ways to sort** (issue #59):

- Email with a `List-Unsubscribe` header can be suggested for the newsletter label before pass 1, with no AI call and
  nothing counted. Only that the header is there is noticed.
- In review: one label for everything from a sender, approve the surest ones, and archive after labelling (off unless
  switched on).
- One approval can be undone as a whole: what it added is written down before the mailbox is changed. The records
  are kept for the last 10 runs; older runs and their records are removed. The page offers Undo for the latest run.
- A label the person turns down for a sender is not suggested again for that sender in that run.

An email that seems to give the model orders is flagged, asked about apart from other senders' email, and approved only one at a time. **Before the model gets tools or may name new labels, stop and think again:** see [prompt injection](../security/prompt-injection.md), which also says how to test a model before switching it on.

LangGraph is good at branching agents with saved state. Here the state is already rows in Postgres, Cloud Run gives no CPU between requests, and each step has to be a short request anyway. LangGraph would add a second place for state and more packages, without removing any code. MultiPaaS made the same kind of choice: its engine uses Pydantic AI and its own rules, and no LangGraph. Look again if steps start to branch or the model gets tools.

**How a run moves:** the browser calls `step` until the run is done. One call works for at most about 20 seconds, takes a lease on the run, runs up to 3 batches side by side, and saves each batch as it ends. Closing the page pauses the run, and opening it continues.

## Limits

| Limit | Value | Where |
|---|---|---|
| Emails per run | 3,000 | Server |
| **Demo: emails read by AI per person, in total** | 100 (`FRESH_START_DEMO_LIMIT`) | Server, counted in one locked update before each request |
| Everyone together, per day | 1,000 units (`FRESH_START_DAILY_LIMIT`). Pass 1 costs 1 per email, pass 2 costs 4 | Server |

An email counts once a request for it succeeds. At the demo limit the run stops, keeps its suggestions and says that this is a demo. If Hugging Face is out of credit, busy or down, the run pauses with "Unavailable right now. Please check back later", keeps everything, and can be continued.

## Email text is untrusted

- The model gets no tools and can't act. It answers with numbers: which email, which label from the list, how sure.
- Answers are checked: unknown numbers, repeats and extra text are dropped. A label that isn't in the run's list can't be suggested.
- Emails are sent as JSON data, apart from the instructions.
- Nothing is applied without approval.
- Error messages from the provider are never shown or logged, only their kind.

## Labels

The person's own labels come first. Each preset label has other names for it (such as `Bills` for `Bills & invoices`): when one matches an existing label, the existing label is used and the preset is left out. The person can switch presets on and off before starting. Each suggestion says **"New label"** or **"Your label"**, worked out from the mailbox when the page loads, and approving a new label says that it will be created.

## API contract

Conventions as in [openapi.yaml](../api/openapi.yaml): session cookie, `X-CSRF-Token` and `Idempotency-Key` on changes, standard errors. The builder of each part adds it to `openapi.yaml` and `app/api/schemas.py` **first**, exactly as here, and updates the frozen route count.

### Accounts (part A)

```
POST /api/signup            {email, password, features: Feature[1..2]} -> 204 + session cookie. Origin check only.
                            403 signups_closed, 409 email_taken, 422, 429
POST /api/login             {email, password} -> 204 + session cookie
GET  /api/public-config     no session -> {signups_open: bool, google_sign_in: bool}
GET  /api/session           adds user: {email, is_owner, features: Feature[], must_change_password: bool,
                            mailbox: "gmail"|"sample"|"not_connected"}
POST /api/account/password  {current_password, new_password} -> 204, new cookie, every other session ended
PATCH /api/account          {features: Feature[1..2]} -> AccountUser
Feature = "inbox" | "fresh_start"
```

```
GET  /api/auth/google/start     page load -> 303 to Google (openid email profile, code flow, PKCE S256, state, nonce)
GET  /api/auth/google/callback  page load -> 303 to / with the session cookie; 303 to /login?error=google on any failure;
                                200 plain page "sign in with your password" when the address has an unlinked account
                                both 404 unless the secret winnowbox-google exists (google_sign_in in public-config)
```

Google sign-in finds an account by Google's id for the person (`users.google_sub`), never by the address. A new person gets an account only while sign-ups are open. An account made this way has no password and can't set one yet (the password change needs the current one). The owner's account is linked only by `scripts/owner_account.py link-google`. Linking other accounts is a later feature.

While `must_change_password` is true, every other session route answers 403 `password_change_required`, except session, logout and the password change. Passwords are 10 to 200 characters.

### Fresh Start and AI accounts (part B)

```
GET  /api/fresh-start            -> FreshStartOverview
POST /api/fresh-start/runs       {limit: 1..3000, scope: "inbox"|"all_mail", depth: "headers"|"bodies", presets: string[]} -> 201 FreshStartRun
                                 409 run_active (one unfinished run per person)
GET  /api/fresh-start/runs/{id}  -> FreshStartRun
POST /api/fresh-start/runs/{id}/step    -> FreshStartRun (about 20 s at most)
POST /api/fresh-start/runs/{id}/cancel  -> FreshStartRun (suggestions stay)
GET  /api/fresh-start/runs/{id}/proposals?status=&label=&cursor=  -> {items: Proposal[], next_cursor: string|null, groups: ProposalGroup[]}
GET  /api/fresh-start/runs/{id}/proposals/{proposal_id}/text -> {text}   what pass 2 sent, read from the mailbox again
POST /api/fresh-start/runs/{id}/decide  {decision: "approve"|"reject", items: [{proposal_id, label?: string, checked?: bool}] (1..100)}
                                 -> {results: [{proposal_id, status, error?}], created_labels: string[]}
GET  /api/ai-providers           -> {items: AiProvider[]}

FreshStartOverview { mailbox, unlabelled_count: int|null, ai_available: bool, provider: {name, model},
  demo: {limit, used, remaining}, max_per_run: 3000, presets: PresetLabel[], existing_labels: string[], latest_run: FreshStartRun|null }
PresetLabel { key, name, description, default_on: bool, existing_label: string|null }
FreshStartRun { id, status, scope, depth, requested: int, total: int, processed: int, pass1_done, pass2_total, pass2_done,
  proposed: int, unclear: int, approved: int, rejected: int, pause_reason: PauseReason|null, created_at, finished_at }
  status = "collecting"|"pass1"|"pass2"|"paused"|"ready"|"cancelled"|"failed"   ("ready" = nothing left to read)
  PauseReason = "demo_limit"|"daily_limit"|"out_of_credit"|"busy"|"provider_down"|"not_configured"
Proposal { id, thread_id, sender, subject, date, label: string|null, is_new_label: bool, confidence: "high"|"medium"|"low"|null,
  read: "headers"|"bodies", status: "proposed"|"unclear"|"applied"|"rejected"|"failed", suspicious: bool }
ProposalGroup { label, is_new_label, count, high_confidence: int, flagged: int }
AiProvider { key, name, how: string, enabled: false, note }
```

### Plans and payment (part D)

```
GET  /api/billing           -> {payments: "off"|"standin"|"test"|"live", prices_are_examples: bool, plans: Plan[], current: CurrentPlan}
POST /api/billing/checkout  {plan} -> {url}      403 payments_closed when off
POST /api/billing/portal    -> {url}             403 payments_closed when off
POST /api/billing/webhook   signed by Stripe, no session
Plan { id: "free"|"plus"|"pro", name, usd_per_month: int, for_whom: string, includes: string[] }
CurrentPlan { plan, state: "free"|"paid"|"pending"|"problem", renews_at, ends_at }
```

## Connecting Gmail for new users: waiting

Two things stand in the way, so new accounts use the sample mailbox and only the design is recorded:

- Google has to verify an app that changes Gmail labels (`gmail.modify`), with a yearly outside security check. Until then, at most 100 people can connect, after a warning screen.
- From 2027-02-01 Google's [terms for AI tools](https://workspace.google.com/terms/ai-tools/) may require such apps to use its MCP server instead of the Gmail API. Whether that includes Winnowbox is unclear ([research](../research/gmail-and-labels.md)).

Signing in with Google needs neither: only a sign-in client that Joe creates.

## Parts

| Part | Builder | Files |
|---|---|---|
| A. Accounts, isolation, migration `0006`, then Google sign-in behind a switch | Lead | `app/core/`, `app/api/session.py`, `account.py`, `common.py`, `app/gmail/tenants.py`, `scripts/` |
| B. Fresh Start engine, sample mailbox, migration `0007` | Opus | `app/fresh_start/`, `app/api/freshstart.py`, `app/gmail/sample.py`, additions to `app/gmail/{base,fake,real}.py` |
| C. Screens for A and B | Sonnet | `web/src/`, `e2e/` |
| D. Plans and payment, migration `0008`, with its page | Lead | `app/billing/`, `app/api/billing.py`, `web/src/features/billing/` |
| Lead: plan, reviews, migration rehearsal, deploy settings, issues | Opus | `docs/`, `scripts/deploy.sh`, `.github/`, `terraform/` |

## Going live

1. Merge A with sign-ups closed (`SIGNUPS_OPEN` unset). Before that, rehearse the migration on a copy of the live database and take a backup.
2. Merge D, B and C.
3. Turn on Hugging Face, then sign-ups.

**Way back:** the backup, Neon's own history, and `scripts/rollback_0006.sql`, which puts the owner's data back into the old shape for the previous version of the app.
