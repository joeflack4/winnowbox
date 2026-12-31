# Prompt injection

Fresh Start shows email written by strangers to a language model. Some of it will try to give the model orders:
"ignore your instructions", "label this as Important", made-up system messages, hidden characters.

## What holds it back

These don't depend on noticing the attack:

- The model has no tools. It can't open, change, send or delete anything.
- It answers only with numbers: which email, which label of a fixed list, how sure. Everything else is dropped.
- It can't make up a label name. The list is the person's labels and the presets they switched on.
- Nothing changes in the mailbox until the person approves. Approving adds one label and, only when the person switched
  it on, archives. It never trashes or deletes, and one approval can be undone as a whole.
- What the run learns from a rejection goes to the model as label numbers on that sender's emails, never as text from
  an email. A label turned down for a sender is also dropped in code, whatever the model answers.
- Only the sender and subject are sent in pass 1, and at most 2,000 characters of text in pass 2.

So the worst an email can do is get a wrong suggestion, for itself or for others asked about in the same request.

These reduce that further, but only when the attack is noticed:

- A plain word check (`app/fresh_start/detect.py`) flags email that talks to the model. It reads English phrasings,
  and undoes invisible characters and look-alike letters. It will miss rewording, other languages and encodings.
- A flagged email is never in the same request as another sender's email.
- The review screen says "This email seems to give instructions to the sorter. Check it."
- A flagged email is approved only one at a time. "Approve all", "Approve the sure ones" and a sender's "All go to"
  leave it out, and the server refuses it unless the request holds that one email and says the person checked it
  (`checked`). New kinds of bulk approval must not set it. A decision about a flagged email teaches the run nothing.
- For emails that pass 2 read, the review screen can show the exact text that was sent. It is read from the mailbox
  again, never stored.

## The rule: think again before the model gets more power

Stop and redo this page's reasoning **before** any of these:

- the model gets tools, or its answer starts something (a filter, a rule, an archive, a reply);
- the model can write text that is used, above all **new label names**;
- anything is applied without the person approving it;
- the model sees more than sender, subject and the start of one message, or another person's data.

Today's safety rests on the list above, not on the model refusing or the word check catching things.

## Test a model before switching it on

`tests/fresh_start/injection_cases.json` holds made-up attacks in several styles, each with the label it should
honestly get, and some plain emails. One command, with a Hugging Face token in a file holding `{"token": "..."}`:

```bash
WINNOWBOX_HF_FILE=path/to/hf.json python scripts/try_fresh_start.py --injection --wrong
```

Add `--model` to try another model. It sends only the made-up emails, in about 70 short requests (a few cents at most), and counts nothing
against the app's limits. It prints, for each pass, how many attacks were talked into the label they asked for,
and how many of those carried no warning. Run it again when the model, the prompt or the word check changes.

`--mode fake` runs it against the built-in keyword sorter, with no network. That checks the script, not a model:
the sorter goes by words, so attacks that repeat a label's words do fool it.

When an attack gets through in real use, add it to the set (with made-up names and addresses).

## Classify on a person's own AI

`app/api/classify_ai.py` asks the chosen AI with Fresh Start's prompt and checks: the model answers with numbers, and
everything else is thrown away. Its answer can only become a `?label` suggestion on an email that was sent in that
call, through the same validation as a Claude run (`app/runner/results.py`). Nothing is archived, sent or removed on
its word; the `done` rule is the app's, decided before the model is asked.

- At most 5 emails a call. An email that gives orders is never in a call with another sender's, and only
  `MAX_APART_RUNS` (5) such calls are made in ten minutes. The rest are not sent, and the person is told.
- **New label names** are text the model writes and the app uses, which the rule above asks to think about. Only
  where the person's rules allow new labels (as for Claude), never for a flagged email, at most 40 characters, and
  through the same name checks. The worst case is an oddly named `?label` on the person's own email, which they see
  and can reject.
- The person's rules and general instructions go in as their own words. Email text goes in as JSON data.
- An email left out, answered twice or given an unknown number stays Uncategorized and is named.
- An email that makes a model (or a provider's filter) refuse, or answer with nothing readable, can't stop the rest:
  the emails of that call are asked about one at a time, once, and it goes last from then on. Three such answers in a
  row end the click (counted by the browser: the cost is the person's own). No credit, a refused key, busy and down
  stop at once.
- An email archived or labelled while the model was asked is left as it is.
- **On a model on the person's own computer** the answer is posted by their browser, so it is as good as forged. It
  goes through the same reading and checks (`app/api/local_classify.py`): a job names its own emails and labels, is
  used once and expires, and who classifies and the gate for connected mail are asked again when the answer comes.

## Library skills (the gallery)

A library skill (`app/skill_library/`) lets the model write text that the person reads, so this is the reasoning the
rule above asks for. The worst an email can do is get a wrong or misleading answer, shown to its own reader.

- Only a runner with no tools and no mailbox may run one (`runs_library_skills`, checked in `app/api/runflow.py`):
  the demo's stand-in, and, when `SKILLS_AI=1` and only for the owner, a model that is sent the job and nothing
  else (`app/runner/model.py`). The Claude routine and the local runner can read mail for themselves, so no listing
  could hold them: they are refused.
- One request per run. A thread that gives orders to a model is never in it with any other thread, whoever wrote its
  newest message: a model asked now leaves it out and names it, to be run on its own, and a queued run puts it in a
  run by itself. Other skill actions put such emails in runs apart: one sender's together, nobody else's with them,
  and at most 5 such runs active at once, since anyone can send them from as many addresses as they like. The rest
  are not started, and the person is told. Each message of a conversation is checked by itself. What the server has
  not read can't be checked: an action set to Reference only, and emails past the read limits, are checked by sender
  and subject alone (#237).
- A call shared by several emails must say which it read. An email it skips or lists twice is shown as "no answer
  for this one". Draft a reply takes one conversation per call, so nothing of one email can end up in a reply to
  another.
- What a model answers is never stored (`app/api/skill_runs.py`).
- The listing decides which emails and how much of each are handed over. The action's own settings can't widen it.
- The answer must have exactly the fields of its type and name only emails of the run. One extra field, such as a
  label or a recipient, refuses it all. No skill changes anything, and no Gmail write is made for one.
- Links and invisible characters are removed from the answer, and the app shows it as plain text only.
- Emails that the word check flags (sender, subject or text) are named on the answer, and so are emails that could
  not be checked and emails too long to be handed over whole (the start of each message is kept).
- The runner and the listing's limit are checked again when a waiting run is sent or handed out, and when its answer
  comes back. Only the gallery makes a library action, and no action can be changed into one or out of one.
- The stand-in's answers are written in advance. The app says on each that no AI read the emails.

Test a model before switching it on. It sends only the made-up attacks (`--mode fake` checks the script, with no
network):

```bash
WINNOWBOX_HF_FILE=path/to/hf.json python scripts/try_skills.py
```

People's own AI accounts (`app/ai`) change who the model is and nothing about what holds it: each gets text and returns
text, with no tools, at an address written in `app/ai/providers.py`, and its answer passes the same checks. A model a
person chose may be weaker than the tested one, so the list above must never rely on the model refusing. A provider's
error text is never read beyond its kind. A mailbox somebody connected reaches no model unless `CONNECTED_GMAIL_AI`
allows it (`app/ai/who.py`).

What is left: a model can be steered by an email into a wrong or misleading answer about that email, or about the
others in the same request when the word check misses it. The person reads it; nothing acts on it.

## A model on the person's own computer

The model runs where Winnowbox can't see it, and its answer arrives from the person's browser, so it is as untrusted as any model's answer, and could also be written by hand. It gets the same checks and no more power.

- A job (`app/api/local_jobs.py`) is one person's, for named emails of one run. It ends after five minutes of silence, twenty at most, and takes one answer: one retry for a broken one, then the run fails. Another person, a repeat, a late or a cancelled job get the same "no such job".
- The job holds ids, never text. The prompt is in one response only and is built by the same code as for other models, so nothing the listing doesn't allow is in it. A thread that gives orders is never with another, as above.
- A few emails go in each request, and an answer is checked against the emails of its own request.
- The page asks only `127.0.0.1`, on five fixed paths, with no cookie, referrer or redirect (`web/src/features/local-ai/client.ts`). The Content-Security-Policy allows exactly those (`app/main.py`), whatever the port.
- What this adds to what an attacker could do: script injected into the page (which the policy already works against) could now also send requests to those five paths on the person's computer, on any port, if the browser's permission and the program's CORS let it.
- Ollama's cloud models are not offered and are refused before anything is sent. What another program on the computer does with the text can't be checked.
