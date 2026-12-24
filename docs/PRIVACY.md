# Privacy

Winnowbox helps people sort their email. The copy at one address has an **owner**, whose Gmail is connected, and other people can make accounts when the owner allows it. New accounts work on a **sample mailbox of made-up emails**: connecting your own Gmail isn't possible yet.

**Accounts.** We store your email address, a one-way hash of your password, and which features you chose. To stop password guessing we keep keyed hashes of the addresses that wrong sign-ins come from, for up to a day, and a cookie marks browsers that signed in, for 90 days. We don't send email, so your address isn't confirmed. Each person's data is kept apart by the database itself: nobody can see another account's emails, labels or settings.

**What it uses from Google (the owner's account only).** With the owner's permission, it reads and changes the owner's own Gmail: it shows the inbox, adds and removes labels, archives, moves email to the trash, and sends replies and forwards. Emails are sent or deleted only when the owner asks for it in the app. It can't delete email permanently.

**What it stores.** Subjects, sender names, dates and labels, so that the page loads quickly, plus the owner's settings and a history of actions. These are in a private database. The text of emails is read from Gmail when it's needed and isn't stored in the database.

**What it shares.** Nothing is sold, used for advertising, or used to train AI models by this app. If the owner connects Claude and presses a button that uses it, the emails chosen are sent to the owner's own Claude account (Anthropic) to do that task. The app runs on Google Cloud, and its database is hosted by Neon.

**Removing access.** The owner can end the app's access at any time at [myaccount.google.com/connections](https://myaccount.google.com/connections), and can delete the stored data by deleting the database.

Winnowbox's use of information received from Google APIs follows the [Google API Services User Data Policy](https://developers.google.com/terms/api-services-user-data-policy), including its Limited Use requirements.

Questions: open an issue at [github.com/joeflack4/winnowbox](https://github.com/joeflack4/winnowbox/issues).
