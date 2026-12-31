<p align="center">
  <img src="docs/media/logo.svg" alt="Winnowbox logo: a golden grain with a leaf pattern" height="96">
</p>

<h1 align="center">Winnowbox</h1>

<p align="center"><strong>Claude sorts your inbox. You have the last word.</strong></p>

<p align="center">
  <a href="docs/media/winnowbox-demo.mp4"><img src="docs/media/winnowbox-demo.gif" alt="Classify all is clicked in the Winnowbox inbox, and emails move to purple groups marked as AI suggestions, ready to confirm." width="880"></a>
</p>

<p align="center"><a href="docs/media/winnowbox-demo.mp4">Watch the 90-second walkthrough</a> · <a href="#what-you-can-do">What you can do</a> · <a href="#how-it-stays-safe">Safety</a> · <a href="#where-it-stands">Status</a> · <a href="#set-up-your-own">Set up your own</a></p>

Winnowbox is a web app for your Gmail inbox. It shows your mail in groups, one for each label, and puts buttons on every email. Some buttons do the usual things, like reply and archive. Others run your own [Claude skills](https://support.claude.com/en/articles/12512176-what-are-skills).

I made it because my inbox is really a to-do list. Most emails need one small job done: file this, pull the jobs out of that, turn this ramble into a list. Claude can do those jobs, but copying emails into a chat gets old fast. Here, the job is a button next to the email.

*Every picture and clip on this page was recorded in demo mode: the emails are made up, and the AI answers are stand-ins. Click a clip to open the full video.*

## What you can do

### See your mail in groups

Each Gmail label is a group, and new mail with no label starts at the top. Fold away what can wait.

Every email starts with the same three buttons: **Move to group**, **Label** and **Archive**. Your action buttons come next, and everything else, including Delete, is in the menu at the end. Settings choose how many buttons a row shows.

![The inbox. Groups named after labels, each email with a row of small buttons.](docs/media/inbox.webp)

**Label** opens one list of all your labels with tick boxes. Tick to add, untick to remove, and each click saves. You can make a new label from the same list. They are ordinary Gmail labels.

![The label list for one email, with tick boxes and a box to make a new label.](docs/media/label-menu.webp)

### Let AI suggest, then confirm

Claude never files an email by itself. It adds a label with a question mark, like `?finance`, and the email waits in a purple group. One click on **Confirm** turns it into `finance`. If Claude isn't sure, the email stays where it was.

The question mark is an ordinary Gmail label, so you can see what's waiting in Gmail as well.

Prefer another AI? [Connect your own account](docs/PRIVACY.md#your-own-ai-account) under **Settings, Your AI**, and **Classify** asks it instead, a few emails at a time, with the same question-mark suggestions. It can also be a model on your own computer (Ollama, LM Studio).

[![Morning briefing sits in the purple ?news group. Confirm is clicked and it moves to news.](docs/media/confirm.webp)](docs/media/confirm.mp4)

There's a shortcut too. If the newest message in an email is just "done", the next **Classify** archives it.

### Turn your own Claude skills into buttons

A button is a skill, some extra instructions if you want them, and the email. Fill in a short form and the button is on your emails. No code. Drag your favorites to the front.

Tick several emails and a button can take **several in one go** (faster and cheaper) or **one email at a time** (it can be more careful): you choose on the form. Before a click that takes more than a few AI calls, Winnowbox says how many.

[![A new button called Summarize is made from a skill by filling in a form.](docs/media/new-action.webp)](docs/media/new-action.mp4)

### Change many emails at once

Tick a few emails and a bar appears (at the top on a computer, at the bottom on a phone). Move, label, archive, delete or classify them together. If one fails, it stays ticked and tells you why.

[![Two emails are ticked and moved to the Family group together.](docs/media/bulk-move.webp)](docs/media/bulk-move.mp4)

### Read and reply in place

Click anywhere on an email and it opens right there in the list, with a reply box under it. Close it and you haven't lost your place.

![An open email with a reply typed underneath it.](docs/media/thread.webp)

### Turn an email into an outline

**Organize hierarchy** turns an email into a short indented outline and saves it as a reply to yourself. Click the same button again to copy it into your notes.

![An email about a contract, with an outline of it below: sign today, the fee, when it is due.](docs/media/outline.webp)

### Make sense of job emails

**List job postings** turns a job alert into a clean, numbered list. **Apply to jobs** then lets you choose which ones to work on, or set a minimum fit, before it starts your own application skills.

[![List job postings is clicked on a job alert, and a numbered list of five jobs appears in the email.](docs/media/list-jobs.webp)](docs/media/list-jobs.mp4)

### Use it on your phone

It's the same app in a phone's browser.

<p>
  <img src="docs/media/phone-inbox.webp" alt="The inbox on a phone" width="30%">
  <img src="docs/media/phone-suggestions.webp" alt="AI suggestions on a phone, in a purple group" width="30%">
  <img src="docs/media/phone-outline.webp" alt="An outline of an email on a phone" width="30%">
</p>

### Ask how it works

With a help service connected, a small robot answers questions about using Winnowbox from this documentation and links the pages it used. It never sees your mail. [More](docs/help-assistant.md).

## How it stays safe

Anyone can send you an email, including one that tries to give your AI orders. So the app is built not to trust the AI too much.

- **Claude proposes, the app decides.** For sorting, outlines and job lists, Claude sends back an answer. The app checks it, and the app makes the change in Gmail.
- **Suggestions only.** When it sorts, the AI can only add a label with a question mark, and only to the emails you sent it.
- **Email is data.** Text in an email is never treated as an instruction. Claude is told to treat it as something to read, and the app limits what its answer can change.
- **Nothing is called done too early.** The page shows a change after Gmail confirms it. If a send can't be confirmed, it says so, keeps your draft, and doesn't send again by itself.
- **No permanent deletes.** The app has no permission for that. Delete moves mail to Gmail's trash.
- **Little is stored.** Subjects, senders, dates and labels are kept in your own database. The text of your emails isn't.

This lowers the risk. It doesn't remove it, and skills you add yourself can do whatever those skills do. See the draft [privacy policy](docs/PRIVACY.md) and [terms](docs/TERMS.md), and the [security design](docs/IMPLEMENTATION_GUIDE.md#11-security).

## Where it stands

Winnowbox is new, and it's a personal project.

- **You run your own copy.** Each copy has one owner. You can let other people sign in with Google and [connect their own Gmail](docs/SETUP.md), each kept apart from the others. Both are off until you turn them on.
- **Gmail:** reading a real inbox works. Connecting, disconnecting and archiving have been tried with a real test account. Sending has only been tested in demo mode so far.
- **Claude:** connected, and a first test run took 31 seconds from start to finish. Sorting real email hasn't been tried yet, so treat the Claude buttons as new.
- **Google hasn't verified the app.** You connect your copy with your own Google project. Until Google verifies it, only people on your test list (at most 100) can connect their Gmail, and each connection ends after 7 days.
- **Not there yet:** attachments, formatted replies, and anything outside the inbox. It loads the newest 300 inbox emails.

## Set up your own

You need Google Cloud and GitHub accounts and a free Postgres database. Plan about an hour. It usually costs nothing to run, because it sleeps when you aren't using it.

1. Follow [the setup guide](docs/SETUP.md) to step 7. You'll have your own copy with made-up emails, to look around safely.
2. Connect Gmail (step 8).
3. Connect Claude (step 9, optional). Everything except the Claude buttons works without it.

### Just want to look around?

This runs the demo on your computer, with made-up emails and a throwaway database. You need Python 3.13, Node 22 and Postgres 16 installed.

```bash
git clone https://github.com/joeflack4/winnowbox.git && cd winnowbox
python3.13 -m venv .venv && .venv/bin/pip install -r requirements-dev.txt
(cd web && npm ci && npm run build)
E2E_PASSWORD="choose-a-long-password" E2E_PORT=8000 .venv/bin/python e2e/serve.py
```

Open `http://127.0.0.1:8000` and sign in with the password you chose (at least 16 characters). Press Ctrl+C to stop; everything is deleted.

## Development

FastAPI, React and Postgres. Needs Python 3.13, Node 22 and Postgres 16.

```bash
uv venv --python 3.13 .venv && uv pip install -r requirements-dev.txt   # or use venv and pip, as above
(cd web && npm ci && npm run build)
(cd e2e && npm ci && npx playwright install chromium && npm test)        # the app in a browser, with a throwaway database
```

To run the API and the web app separately while you work (needs `DATABASE_URL`; `scripts/test_db.sh COMMAND` gives any command a throwaway database):

```bash
.venv/bin/uvicorn app.main:create_app --factory --reload   # API and built web app on :8000
(cd web && npm run dev)                                    # Vite on :5173, proxies /api to :8000
```

### Checks

Day to day, the default commands run a small smoke set (about a tenth of each suite). The lists are `tests/smoke.txt`, `web/smoke-tests.json` and `e2e/smoke-tests.json`; naming files, `-k` or test IDs always runs exactly those.

```bash
.venv/bin/ruff check . && .venv/bin/ruff format --check .
.venv/bin/mypy
.venv/bin/pytest                      # smoke set; starts a throwaway Postgres, or set DATABASE_URL to use a server
(cd web && npm run lint && npm test && npm run gen:api:check && npm run build)   # npm test = smoke Vitest files
(cd e2e && npm test)                  # smoke Playwright: a few desktop tests and one phone test
```

Before a big release, run everything (pytest, Vitest, and Playwright on desktop and phone):

```bash
scripts/test-all.sh                   # or one part: scripts/test-all.sh pytest | web | e2e
```

On GitHub, pushes to `main` run the smoke checks and then deploy. The "Full tests" workflow (Actions tab, Run workflow; also on every push to `main`) runs everything, never deploys and never blocks a deploy; if it fails on `main` it opens a `priority:very-high` issue.

`npm run gen:api` regenerates `web/src/api/types.ts` from `docs/api/openapi.yaml`.

More: [implementation guide](docs/IMPLEMENTATION_GUIDE.md) · [API](docs/api/openapi.yaml) · [shared interfaces](docs/INTERNAL_INTERFACES.md) · [help assistant](docs/help-assistant.md) · [open questions](docs/QUESTIONS.md) · [Claude routine prompt](docs/runner/ROUTINE_PROMPT.md)

## License

Winnowbox is licensed under the [Functional Source License, version 1.1, MIT Future License](LICENSE) (FSL-1.1-MIT). You can use it, read it, change it, self-host it and contribute to it. What you can't do is offer it, or something substantially similar, as a competing commercial product or service. Each version automatically becomes available under the MIT License two years after its release. Versions up to the last MIT commit stay under MIT; see [LICENSE-HISTORY.md](LICENSE-HISTORY.md). Contributions are welcome: see [CONTRIBUTING.md](CONTRIBUTING.md).

## Issues

[Issues](https://github.com/joeflack4/winnowbox/issues). For Joe: the [board](https://jf4.dev/winnowbox-board), and the [private board](https://jf4.dev/winnowbox-private-board) with its [private repo](https://github.com/joeflack4/winnowbox-private) for security, accounts and hosting.
