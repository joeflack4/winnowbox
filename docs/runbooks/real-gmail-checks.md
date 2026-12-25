# Real Gmail checks

`scripts/check_real_gmail.py` tries what the app assumes about Gmail on the real mailbox, with the app's own Gmail
client. Run it once after connecting Gmail, and again after changing `app/gmail/` or `app/domain/mime.py`.

## Run it

You need `gcloud` signed in with access to the `winnowbox-gmail` secret, and the Python environment from
CONTRIBUTING.md. `--to` must be an address of yours, ideally not the connected mailbox.

```sh
# See what it would do. Nothing is read or called.
.venv/bin/python scripts/check_real_gmail.py --to you@example.com --dry-run

# Run everything.
.venv/bin/python scripts/check_real_gmail.py --project YOUR_PROJECT --to you@example.com --i-own-this-address

# Only some checks. 1, 2 and 5 send nothing.
.venv/bin/python scripts/check_real_gmail.py --project YOUR_PROJECT --to you@example.com --only 1,2,5
```

`--to` is always required. Checks 3 and 4 also need `--i-own-this-address`, because they send mail.

## What it changes

- Creates one label, `?winnowbox-check-` plus 8 random characters (not for `--only 5` or `--only 3`).
- Sends up to 3 messages to `--to` with the subject `Winnowbox check ...`: a message, a reply and a forward.
  Check 4 on its own sends just the first.
- Adds that label to that test conversation and takes it off again.

It never deletes or trashes, and never changes your other labels or mail. It prints counts and ids, not subjects,
senders, text or tokens. Check 5 only reads and stores nothing.

## Read the result

Each check prints `PASS` or `FAIL`, then a count. The exit code is 0 only if all passed (2 means it refused to start).

| Check | A FAIL means |
| --- | --- |
| 1. Label names with `?` | AI labels cannot be created as the app names them. |
| 2. Name already exists | The app will report an error where it should reuse the label. The line shows what Gmail raised. |
| 3. Reply and forward | The line says which one left the conversation or was refused. The app expects both to stay in it. |
| 4. Label change | The app would misread Gmail's answer to adding or removing a label. |
| 5. First sync | Reading the inbox stopped. The line says how far it got. |

Check 5 makes the same Gmail calls as the first full sync, but does not write to a database, and runs in one go
rather than in 20-second chunks. Its duration includes the app's own limit of 4,000 quota units a minute (about 100
conversations a minute). It reads at most 300 conversations unless you pass `--limit`.

`refused by the safety guard` means the script tried something outside the list above. That is a bug: do not work
around it.

## Clean up

The script prints the label name and the test conversation ids it leaves behind. In Gmail, delete the label
(Settings, Labels) and delete the `Winnowbox check` conversations, both here and in the `--to` mailbox.
