# Privacy

Winnowbox helps people sort their email. The copy at one address has an **owner**, whose Gmail is connected, and other people can make accounts when the owner allows it. New accounts work on a **sample mailbox of made-up emails**: connecting your own Gmail isn't possible yet.

**Accounts.** We store your email address, a one-way hash of your password, and which features you chose. To stop password guessing we keep keyed hashes of the addresses that wrong sign-ins come from, for up to a day, and a cookie marks browsers that signed in, for 90 days. We don't send email, so your address isn't confirmed. Each person's data is kept apart by the database itself: nobody can see another account's emails, labels or settings. The owner can see a list of accounts (email address, when each was made and last signed in, which features it uses and how many emails Fresh Start has read), and can switch an account off.

**Bot check.** If the owner turns it on, the sign-up page loads [Cloudflare Turnstile](https://www.cloudflare.com/turnstile-privacy-policy/), which looks at your browser to tell people from bots.

**What it uses from Google (the owner's account only).** With the owner's permission, it reads and changes the owner's own Gmail: it shows the inbox, adds and removes labels, archives, moves email to the trash, and sends replies and forwards. Emails are sent or deleted only when the owner asks for it in the app. It can't delete email permanently.

**What it stores.** Subjects, sender names, dates and labels, so that the page loads quickly, plus the owner's settings and a history of actions. These are in a private database. The text of emails is read from Gmail when it's needed and isn't stored in the database.

**What it shares.** Nothing is sold, used for advertising, or used to train AI models by this app. If the owner connects Claude and presses a button that uses it, the emails chosen are sent to the owner's own Claude account (Anthropic) to do that task. The app runs on Google Cloud, and its database is hosted by Neon.

**Fresh Start: what goes to an AI model.** Only when a person starts a Fresh Start run, and only for the emails in that run, Winnowbox sends these to [Hugging Face](https://huggingface.co/docs/inference-providers/security), which passes them to the company that runs the chosen AI model:

- the sender and subject of each email;
- if the person chose "bodies", also the start of the newest message (at most 2,000 characters) of the emails that were still unclear. Never attachments;
- the names of the person's labels, and what they wrote about those labels on the Classification page.

Not sent: the person's name, address or account, or anything that links the emails to them other than what the emails say. Winnowbox pays for this with its own Hugging Face account. Hugging Face says it does not keep the content of these requests; the company running the model has its own rules. The model can only answer with a label for each email. It can't open, change or send email.

Winnowbox keeps the sender, subject, date and suggested label of the emails in a run, so that the person can review them. They are deleted 90 days after the run ends, or sooner when nine newer runs exist, or with the account. The text of emails is never kept or written to logs. When the person asks to see what was read, it is read from the mailbox again.

**The sample mailbox.** People who haven't connected Gmail work on made-up emails. The labels and changes they make there are kept. The text of replies they write there is not.

**Removing access.** The owner can end the app's access at any time at [myaccount.google.com/connections](https://myaccount.google.com/connections), and can delete the stored data by deleting the database.

Winnowbox's use of information received from Google APIs follows the [Google API Services User Data Policy](https://developers.google.com/terms/api-services-user-data-policy), including its Limited Use requirements.

Questions: open an issue at [github.com/joeflack4/winnowbox](https://github.com/joeflack4/winnowbox/issues).
