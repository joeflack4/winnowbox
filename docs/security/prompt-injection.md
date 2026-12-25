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
