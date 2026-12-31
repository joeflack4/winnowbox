# Privacy policy

> **DRAFT. Not in force.** The owner has not approved this text, and no lawyer has checked it. It describes what the code does today.

Winnowbox helps people sort their email. This page is about a hosted copy of it: one that somebody, the **owner**, runs on the internet, and that other people can make accounts on when the owner allows it. The owner's own Gmail is connected. Other accounts work on a **sample mailbox of made-up emails**, unless the owner allows people to connect their own Gmail and you do so.

## What is kept, and for how long

"Until you delete your account" also covers an account the owner removes.

**Your account**

| What | How long |
| --- | --- |
| Email address, the features you chose, when you made the account and last signed in | Until you delete your account |
| If the owner switches your account off or on: when, and who did it, with account numbers and no address | Kept, also after you delete your account |
| A one-way hash of your password (never the password itself) | Until you delete your account |
| If you use "Sign in with Google": your email address and Google's own number for you. Not your name, picture or password | Until you delete your account |
| Sign-ins: a hash of the sign-in cookie | 14 days, or until you sign out or change your password |
| Browsers you signed in from: a hash of a cookie, and when | 90 days after the last sign-in there |

We don't send email, so your address isn't confirmed. Each person's data is kept apart by the database itself: no other account can see your emails, labels or settings. The owner can see a list of accounts (email address, when each was made and last signed in, which features it uses and how many emails Fresh Start has read), and can switch an account off. A switched-off account can't sign in, export or delete itself. The app has no way to message the owner: ask the person who gave you its address.

**Bot check.** If the owner turns it on, the sign-up page loads [Cloudflare Turnstile](https://www.cloudflare.com/turnstile-privacy-policy/), which looks at your browser to tell people from bots.

**What you do in the app**

| What | How long |
| --- | --- |
| Settings, labels, actions, classification rules and what you wrote in them | Until you delete your account |
| The addresses of senders whose pictures you chose to always show | Until you take one back or delete your account |
| Sample mailbox: the labels and moves you made, and for replies you wrote there who they were to and their subject. The text of replies is not kept | Until you delete your account |
| History of actions and runs: which emails, their subjects, and the result (such as job postings found in them, or a skill's answer: a list, dates, a table or a draft). **What an AI writes about your mail is not kept**: for those runs, only which emails, how many, and whether it worked | 30 days after it was started, finished or not |
| Fresh Start: the sender, subject, date and suggested label of each email in a run | 30 days after the run was started, finished or not (then its suggestions and its Undo buttons are gone; labels you approved stay in your mailbox), or sooner when ten newer runs exist |
| How many emails AI has read for your account (a number) | Until you delete your account |
| While a model on your own computer is being asked: which emails the request is for (their numbers, never their text) | Until it is answered or stopped, else about half an hour at most while the server runs |
| If you switched on the hosted AI: when you agreed, and to which version of the text | Until you delete your account |
| What your requests to the hosted AI cost, a figure per day. Nothing about your email | 90 days, or until you delete your account |
| A record of each change you made, so that a double click doesn't do it twice: which emails (Gmail's numbers for them), and the names of your labels. For a skill run also the subjects, as in the history above | About 48 hours |
| If paid plans are on: the payment provider's number for you, your plan, its state and dates. Never card details | Until you delete your account |

**If you connect your own Gmail**

| What | How long |
| --- | --- |
| The key Google gives us for your mailbox, and the mailbox's address. Both are encrypted, with a key that is not in the database | Until you disconnect or delete your account |
| A keyed hash of the mailbox's address, so that one mailbox isn't connected to two accounts | The same |
| While you are at Google's page: a random value for that one trip | Ten minutes at most |

What the next paragraphs say about the owner's Gmail then goes for yours as well, except for AI: none reads it unless you connect and choose your own and the owner allows it for connected mailboxes (not at all by default; see [Your own AI account](#your-own-ai-account)). Where the owner allows it only for emails you choose, Classify works on the emails you tick or click and "Classify all" is off. When you disconnect, Winnowbox tells Google to end the permission, deletes the key, and deletes the history of that mailbox, its Fresh Start runs, its saved subjects and labels, what the records against double clicks held about it, and your agreement to the hosted AI. Connecting another mailbox in its place does the same; connecting the same one again deletes nothing. The addresses of senders whose pictures you chose to always show are a setting of yours and are kept. If Google can't be reached, the key is deleted all the same and the app says so: then also remove Winnowbox at [myaccount.google.com/connections](https://myaccount.google.com/connections). Do that too if your account is switched off, because you can't sign in to disconnect then.

**For a connected Gmail**, the server reads mail from Gmail and passes it to your browser. To show the inbox it holds the subject, sender name, the other person in the conversation, date and labels of inbox emails **in its memory only**. They are gone when the server stops, which it does by itself soon after nobody uses it. Your browser keeps a signed copy of the same data and gives it back when the server has started again.

In Settings the owner can choose "Also keep subjects and labels in Winnowbox's database", which is off at first. Then that data is stored in the database too, until the choice is turned off again. An email's entry is removed at the next sync after it leaves the inbox.

Two other places in the database do hold subjects, as the tables above say: the history of actions and runs, and Fresh Start runs. The key that gives access to the owner's mailbox is kept in the hosting company's secret store. The text of emails is read from Gmail when it's needed and isn't stored. A skill from the skill gallery can quote your email in its answer. When an AI wrote it, the answer is shown to you and not saved anywhere on the server, in the run history, the export or the logs. Only the made-up example answers about made-up sample mail are kept.

**If you connect your own AI account**

| What | How long |
| --- | --- |
| Your API key, encrypted with a key that is not in the database, its last 4 characters, the model, what you confirmed, and when | Until you remove it or delete your account |
| Which AI you chose to answer | The same |
| While you are at OpenRouter's page: a random value for that one trip | It works for ten minutes. Deleted when used, otherwise at a later clean-up |

The key is never shown again, never in your export, and never written to a log. Removing it deletes our copy; delete the key at the provider too.

**To stop abuse**

| What | How long |
| --- | --- |
| Wrong sign-ins: keyed hashes of the email address tried and of the internet address it came from | About a day at most |
| Sign-ups and sign-ins with Google: a keyed hash of the internet address | About a day at most |
| When an account is deleted within a day of being made: that time, with no name, so that the daily sign-up limit holds | About a day |
| A count of how much AI reading everyone did each day. It names nobody | Kept |
| What the hosted AI cost for everyone together each day. It names nobody | 90 days |
| If paid plans are on: the number and type of each message from the payment provider. It names nobody | Kept |
| If the help assistant is on: how many questions each account asked it that day, under the made-up id below, and how many everyone did. No question is kept with them | About two days |

Old records are cleared when the app starts, about every quarter of an hour while it is in use, or when the same kind of thing next happens, so some can stay a little longer than shown.

**Runs older than 30 days are never shown or used**: the database leaves them out of everything read for you, and they are deleted before your next request where possible. The server sleeps when nobody uses it, and deletes nothing while it sleeps: until somebody next uses the app, an expired run can still be in the database. No daily wake-up is set up today, so there is no fixed limit on how long that is.

Accounts that are never used are not removed today.

**Pictures in emails.** Pictures that come inside an email are shown with it. Pictures that are elsewhere on the internet, which often tell the sender that you opened the email, are not loaded until you choose "Show images", or "Always show" for that sender (which also needs Gmail's check that the email really is from their domain). The server then fetches them for you, so the sender's side sees the server, not your address or browser, and it sends them no cookies. They can still tell that the email was opened, and when. Winnowbox doesn't keep the pictures or log their addresses.

**Logs.** The app writes no list of page visits. Its own error log names the kind of error and the place in the code, never email content or addresses of people. The hosting company keeps its own request logs, which include internet addresses and the address of each page asked for. By default it keeps them for 30 days. When you come back from Google's page, that address contains Google's one-time code. It is used up at once, and is worth nothing without a secret that only the server has.

**Backups.** The database company keeps a history of the database, to restore it after a fault. Deleted data can stay in that history for a while. How long depends on the database host's plan, and has not been checked for this copy.

**In your browser.** Winnowbox sets cookies only to keep you signed in, to recognise a browser you used before, and for the few minutes of a Google sign-in. It remembers which inbox sections you folded away.

So that it opens quickly, it also saves mail in your browser, on your device. By default that is what the inbox shows: subjects, senders, dates and labels, with your label, action and settings lists and your account's email address. If you choose so in Settings, it also saves the text and formatting of emails and the names of attachments (not the files or pictures), up to the size you set. These copies are not sent anywhere, except the signed copy of the inbox list described above, which goes back to the server when it has started again. They are not encrypted by Winnowbox, so somebody who can use your browser profile could read them. They are erased when you sign out (in any tab), when your session has ended and you open the app again, when somebody else signs in, with "Erase saved mail", or when you choose to save nothing. In Settings you also choose when the app syncs with Gmail; those choices stay in your browser too.
There are no advertising or tracking cookies and no analytics.

## Who receives what

Nothing is sold, used for advertising, or used by Winnowbox to train AI models.

| Company | What it gets | When |
| --- | --- | --- |
| Google Cloud (hosting) | Everything you send to the app passes through it, and it keeps the request logs above and the app's error log | Always |
| Neon (database) | Stores everything in the tables above | Always |
| Cloudflare (bot check) | What its script reads from your browser, and your internet address | Only on the sign-up page, if the owner turns it on |
| Google (sign-in) | That you are signing in to Winnowbox. It tells us your email address and its number for you | Only if you choose "Continue with Google" |
| Google (Gmail) | The changes you make to your own mailbox | Only for a connected Gmail |
| Hugging Face, and the company that runs the AI model | See below | Only if you switched on the hosted AI and run Classify, a skill or Fresh Start; and for the owner's mailbox, when AI is switched on |
| The AI provider you connected (and, for Hugging Face and OpenRouter, the company that runs the model) | See below | Only if you chose it, when you run Classify, a skill or Fresh Start |
| The help service, and the AI model companies it uses | Your question to the help assistant and a made-up id for you. See below | Only if the owner turns the help assistant on, and you use it |
| Anthropic (Claude) | The emails chosen for a task, and the classification rules | The owner's account only, when the owner presses a button that uses Claude. The owner can move Classify from Claude to their own AI account |
| Stripe (payments) | Your email address and an account number of ours. You type card details on Stripe's own page | Only if paid plans are on and you choose one |

Each of these companies has its own privacy rules.

### Your own AI account

If you connect an AI account and choose it, the text described below under Classify, Fresh Start and gallery skills goes from our server to that provider, on your account: OpenAI, Anthropic, Google (Gemini), Hugging Face, OpenRouter, Groq, Together, DeepInfra, Fireworks or Mistral. Its own terms then apply to it, including how long it keeps it and whether it learns from it. Winnowbox asks OpenAI not to store the request, and asks OpenRouter to use only hosts that keep nothing and don't train. Google's free Gemini tier and some Mistral plans may train on what is sent, so those two ask you to confirm that yours doesn't. Winnowbox never switches from one AI to another by itself: a Fresh Start run that you started with one stops until you say, by name, that the rest may go to another.

While you have chosen none, nothing goes to an account of yours. For anyone but the owner, nothing then goes to an AI (the made-up sample mail has a built-in sorter). For the owner, the deployment's own setup answers as before: Fresh Start and gallery skills go to Hugging Face, as described below. The owner's own skills go to Claude whatever is chosen here, and so does the owner's Classify unless they switch on "Use it for Classify too".

### Classify: what goes to the AI

When you press Classify or Classify all and an AI account of yours is chosen (for the owner: only with the switch on), or you switched on the hosted AI, Winnowbox sends that AI, a few emails in each request:

- the sender and subject of each email, and the start of its newest message (at most 2,000 characters). Never attachments;
- the names of your labels, and what you wrote on the Classification page: your general instructions, and each label's description, keywords and examples.

On a model on your own computer the same goes to the program on that computer, through your browser, one request at a time, as described [below](#a-model-on-your-own-computer); for the owner, only with the switch on, and the switch holds only for the choice it was turned on for. The model can only answer with a label for each email, and, if your rules allow new labels, a short name for a new one. Each answer becomes a "?label" suggestion that you confirm. An email it gives no label stays Uncategorized. An email that seems to give orders to an AI is never sent with another sender's, gets no new label name, and only a few such requests are made in ten minutes, those tried least first. Before Classify all, the app says how many emails and about how many requests, and you can stop it part way. If the AI refuses a request or its answer can't be read, its emails are asked about again one at a time, once, which costs a request each. The answer itself is not stored, and nor are subjects: the run history keeps which emails, how many, and whether it worked.

### The hosted AI

Off for everyone until they switch it on in Settings, Privacy. Turning it on sends the emails you use it on through Winnowbox's servers to Hugging Face, and on to the company that runs the AI model (DeepInfra for the model used today). Winnowbox pays, within a daily limit per person and for everyone together, which the switch shows. What is sent is what the sections on Classify, Fresh Start and gallery skills list, for your emails. On the hosted AI each request is counted against the daily limit; when it is used up, Classify says so and stops. Switch it off and nothing more is sent; a request already on its way can't be called back. If the text you agreed to changes, another company runs the model, or you connect your own Gmail after agreeing on a sample mailbox, nothing is sent until you agree again. A skill's answer is not saved. The labels Fresh Start suggests are saved with its run, as in the table above.

### Fresh Start: what goes to an AI model

Only when you start a Fresh Start run, and only for the emails in that run, Winnowbox sends these to the AI that answers for you. That is the account you chose, a model on your own computer (see below), or the hosted AI if you switched it on. When the owner chose neither, it is [Hugging Face](https://huggingface.co/docs/inference-providers/security), which passes them to the company that runs the chosen AI model (the hosted AI goes the same way); when anyone else chose neither, it is nobody:

- the sender and subject of each email;
- if you chose "bodies", also the start of the newest message (at most 2,000 characters) of the emails that were still unclear. Never attachments;
- the names of your labels, and what you wrote about those labels on the Classification page.

Not sent: your name, address or account, or anything that links the emails to you other than what the emails say. For the owner who chose no account, this is paid with the deployment's own Hugging Face account. Hugging Face says it does not keep the content of these requests; the company running the model has its own rules. The model can only answer with a label for each email. It can't open, change or send email.

A sample mailbox whose person chose no AI uses a simple built-in sorter, and nothing is sent anywhere.

Winnowbox also marks an email that seems to give the sorting model orders, to warn you. When you ask to see what was read, it is read from the mailbox again: the text is not kept.

### Gallery skills: what goes to an AI model

For the owner: off unless switched on. For anyone else: only with an AI account of their own or a model on their own computer that they chose, or the hosted AI that they switched on. When a skill from the gallery runs on some emails, Winnowbox sends the AI that answers for you:

- the skill's instructions, and any extra text given to that button;
- the subject and text of those emails only (the newest message, or the whole conversation, as the skill's page says; very long ones are cut). Never attachments;
- with the text, only what that skill's page lists:

| Skill | Who sent each message (name and address; "me" for your own) | When each message was sent |
| --- | --- | --- |
| What needs me | no | yes |
| Find dates | no | yes |
| Job tracker | yes | no |
| Draft a reply | yes | no |

A name, address or date written inside an email's own text or subject goes with it. An email that seems to give orders to an AI is left out when others are sent with it. Before the first run, the app says that the emails go to Hugging Face and the company running the model.

The model has no tools: it can't open, change or send anything. Its answer is shown on the page and is not saved. Reload or sign out and it is gone; run the skill again to get one.

### A model on your own computer

If you choose a model on your own computer (Ollama, LM Studio or another program like them), Classify, your gallery skills and Fresh Start go to it, and to no AI company unless that program passes them on. (For the owner, Classify stays with Claude unless they switch it over.) Winnowbox's server never contacts your computer. It puts together what the model is to read (the same things as above, a few emails at a time) and sends it to the page you have open, and your browser hands it to the program on your computer. **What the model answers (labels, lists, tables, drafts) comes back through Winnowbox's server**, which checks it like any AI's answer. What it says for Classify can only become a "?label" suggestion on an email that was in that request. Answers of skills are not saved; the labels Fresh Start suggests are kept like any other suggestion.

The server notes which emails a request was for (their numbers, never their text). That note is deleted when the request is answered or stopped, or when you disconnect Gmail; one that is left behind ends at most 20 minutes after it was made and is cleared away within a quarter of an hour after that while the server runs, or when it next starts. The record of the run itself keeps the emails' numbers as for any run (see the table above), for up to 30 days. Which program, which port and which model you chose stay in your browser. A key for your own program stays in your browser too, and is erased when you sign out.

Winnowbox can't see what your program does with the text. A program that passes it on to another computer, or keeps it, does so under your settings, not ours. LM Studio's LM Link is one way it can: it answers at the same address with a model on another computer you have linked, so the text goes there. Turn it off to keep email on the computer you are using. Winnowbox leaves out models that a server says run in a cloud, but it can only go by what the server says.

### The help assistant

The owner can turn on a help assistant that answers questions about using Winnowbox. It is run by a separate, private help service that Winnowbox calls. The service uses hosted AI models to search the documentation and write the answers.

**It gets nothing from your mail or your account.** Winnowbox never gives it any email content, email address, label, setting, or the page you are on. The part of the server that talks to it is separate from the parts that read mail. What is sent:

- the question you type;
- with a follow-up question, the earlier turns of that same chat with the assistant: what you typed to it and what it answered;
- a made-up id for you, computed from your account number with a key that the service doesn't have, so that limits and ratings work without the service knowing who you are;
- what you type in the search box of the help pages, and which help page you open;
- whether an answer helped, if you say so;
- for the owner, in the help desk: the customer's message typed or pasted there, what was done with a draft, and the edited text;
- the documentation itself, which is public.

So **don't put private details, or parts of emails, in a question.** The service keeps questions, answers and drafts, so that the owner can see which questions no page answers. It deletes the text of questions and answers after 90 days, and the rest of each record after 365 days.

The robot, the help desk and the help pages are drawn by scripts that Winnowbox fetches from the help service and serves as its own. They run in the page like the rest of the app, so this copy passes on only the exact versions that were reviewed: it keeps a checksum (SHA-256) of each, and refuses a script that differs. Then there is no robot until the owner has reviewed the new version.

What you type into the search box of the help pages is part of the web address the page asks for, so it is in the hosting company's request log, which keeps it for 30 days. Questions to the robot are not.

In your browser, the robot keeps your conversation until you close the tab or sign out. You can hide it in Settings.

## Your choices

**See your data.** Settings, "Export my data", gives you a file with what the database holds about your account. It leaves out passwords, keys and their hashes, and the text of emails (which isn't stored, and nor is anything an AI wrote about it; the made-up example answers about sample mail are included). For the owner it doesn't read anything from Gmail.

**Delete your account.** Settings, "Delete my account". This removes the account and its data from the database at once and signs you out. It can't be undone. It does not remove:

- the logs and database history described above, until they age out;
- the records under "To stop abuse", until their time is up;
- the owner's record that an account was switched off or on, which names no address;
- the records a payment provider keeps if you ever paid.

If you have a paid plan, end it first. The owner's account can't be deleted this way.

**Your own Gmail.** You can disconnect it at any time in Settings, or at [myaccount.google.com/connections](https://myaccount.google.com/connections). Winnowbox asks for one permission. With it, it shows your inbox, and labels, archives, trashes and sends when you ask for it. It can't delete email permanently.

**The owner's Gmail.** With the owner's permission, Winnowbox reads and changes the owner's own Gmail: it shows the inbox, adds and removes labels, archives, moves email to the trash, and sends replies and forwards. Emails are sent or deleted only when the owner asks for it in the app. It can't delete email permanently. The owner can disconnect it in Settings: Winnowbox tells Google to end the permission, stops using the key, and deletes what it stored from that mailbox: the history of actions and runs, Fresh Start runs, saved subjects and labels, what the records against double clicks held about it, and the owner's agreement to the hosted AI. Labels, actions, rules, settings and counts stay, the addresses of senders whose pictures are always shown among them, and nothing in Gmail changes. When the app starts with a key for another address, it deletes nothing and reads no mail until the owner answers in Settings: delete the same things, or keep them because it is the same mailbox with a new address. Connecting the same mailbox again, an expired key or a new version of the app deletes nothing. Ending the access at [myaccount.google.com/connections](https://myaccount.google.com/connections) does not by itself delete anything: press Disconnect in Settings as well. The key stays in the hosting company's secret store until the owner deletes it there, unused.

Winnowbox's use of information received from Google APIs follows the [Google API Services User Data Policy](https://developers.google.com/terms/api-services-user-data-policy), including its Limited Use requirements.

## Questions

The app has no private way to reach whoever runs this copy: ask the person who gave you its address. For questions about the software itself, open an issue at [github.com/joeflack4/winnowbox](https://github.com/joeflack4/winnowbox/issues). Issues are public, so don't put personal details in them.

See also the draft [terms of use](TERMS.md).
