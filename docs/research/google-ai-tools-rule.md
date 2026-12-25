# Does Google's AI tools rule cover Winnowbox? (checked 2026-12-24)

Research for [issue #50](https://github.com/joeflack4/winnowbox/issues/50). Not legal advice. **[Google]** marks what Google's own pages say, in my words. **[Reading]** marks my interpretation. **[Others]** marks developers or press.

## 1. Short answer

**Recommendation: a mix.** Keep the Gmail API for everything a person sees and clicks. Move the reading that feeds an AI model to Google's Gmail MCP server. Shorten what we keep, and delete it on disconnect.

| Part of Winnowbox | Must it use Google's MCP server? | How sure |
|---|---|---|
| Inbox screen, sync, labels, archive, send, when a person clicks | Probably not | About 80% |
| Fresh Start on real mail (not live yet) | Probably yes, since the edit of 2026-12-21 | About 80% |
| "Classify" today: the app reads the email and hands the text to the owner's Claude routine | Probably yes | About 75% |
| Claude reading mail itself, through a Gmail connector | Yes, and it complies if the connector runs on Google's server | About 85% |
| Ordinary @gmail.com accounts | Assume the rule applies to them | About 80% |

The percentages are my judgement, not measurements. Google has not answered these questions in public.

**The argument that "the model has no tools" got much weaker with that edit.** See section 2.

## 2. What the rule says

The rule is the [Workspace AI Tools Addendum](https://workspace.google.com/terms/ai-tools/), an addition to the Google APIs terms. It was published 2026-11-24 and changed 2026-12-21. The [first version](https://workspace.google.com/terms/ai-tools-20261124/) is still online, so I compared the two.

**Who must use Google's MCP server or CLI [Google].** Clause 1 now has two triggers:

1. The tool is, or is driven by, an AI agent, an AI harness or an AI model.
2. New on 12-21: the tool "systematically retrieves user data for indexing, embedding, or querying by an AI model".

Clause 1 also bans disguising a tool to avoid the rule. A tool is exempt if a Workspace administrator certifies it for internal use. The November wording about a "service employing an AI model" is gone.

**What it forbids for any tool that reads Workspace data [Google]** (clause 2, shortened):

| Clause | Rule |
|---|---|
| 2(a) | Don't store user data in ways the API policies ban. Use it only for active tasks the user authorized |
| 2(b) | Keep "Google Technical Information" that an AI read at most 30 days from when it was first obtained |
| 2(c) | Use that information only for active tasks the user authorized |
| 2(d) | Keep neither kind of data after the tool is disconnected or its access is revoked |
| 2(e) | No scraping or systematic probing beyond the user's task |
| 2(f) | No training, fine-tuning, distillation or building of evaluation datasets |
| 2(g) | Don't use the data to develop a product similar to a Workspace service |

**The 30-day limit is narrower than it sounds [Google].** "Google Technical Information" means things derived from access, such as embeddings, memory indexes, profiles and "findings". The definition leaves out user data. So subjects and senders are not under the 30 days, but they are under 2(a) and 2(d).

**Dates and enforcement [Google]** ([usage tiers page](https://developers.google.com/workspace/tools-safety), [announcement](https://workspaceupdates.googleblog.com/2026/11/mcp-servers-cli-standardized-usage-tiers-now-available.html)):

- 2027-02-01: the rule takes effect and "technical enforcement" starts. The only stated effect is that AI tools still calling the Gmail API directly are held to the free Standard quotas.
- 2027-04-01: standard limits are enforced on all projects, and billing starts for the paid tier.
- Google may ask for an audit of how user data is handled.
- Clause 3 lets Google cut off access at once for breaking 2(a) to 2(g). It does not mention clause 1, but the [API terms](https://developers.google.com/terms) let Google end access for any reason.

**Older rules that still apply [Google]:**

- The [Workspace user data policy](https://developers.google.com/workspace/workspace-api-user-data-developer-policy) allows email clients and tools that improve email, including AI summaries. It bans permanent copies of user data and training general models on it.
- Restricted Gmail scopes such as `gmail.modify` need verification for a public app, and may need a security assessment. MCP does not remove that: AI-marked sign-in clients still [go through verification](https://support.google.com/cloud/answer/15549257).

## 3. Does it cover us?

### (a) Ordinary @gmail.com accounts: assume yes

- **[Google]** The Addendum covers use of the Workspace APIs, Gmail's included. It has no exception for personal accounts, and does not mention them.
- **[Google]** The MCP server supports them. Google documents [default approval rules for @gmail.com accounts](https://developers.google.com/workspace/guides/mcp-elicitation) and a [personal setup](https://developers.google.com/workspace/gmail/api/guides/configure-mcp-server) for a single user.
- **[Reading]** The rule follows the API, not the account type. The internal-use exception needs a Workspace administrator, so a personal account can't use it.
- **[Others]** Developers have asked this [several](https://discuss.google.dev/t/417265) [times](https://discuss.google.dev/t/425755) on Google's forum, with no answer from Google in the threads I read.

### (b) Fixed code, and a model with no tools: probably covered for the AI part

- **[Reading]** Under trigger 1 we have a fair case: code makes every Gmail call, and the model only returns numbers.
- **[Reading]** Trigger 2 has no such way out. Fresh Start lists up to 3,000 emails and sends each sender and subject to a model for a label. That looks like systematic retrieval for querying by a model. "Querying" isn't defined, so some doubt remains.
- **[Google]** A Google employee gave [unofficial guidance](https://discuss.google.dev/t/423194) on 2026-12-15: a calendar sync with **no AI** can stay on the ordinary API. They also said clarifications were being worked on. The edit came six days later. I assume the two are linked; Google hasn't said so.
- **[Google]** The [sign-in client page](https://support.google.com/cloud/answer/15549257) expects apps with both kinds of feature. It requires a standard client for human-driven features and a separate one marked for AI agents. This is the best support for the mix.
- **[Others]** The closest match to us is a [label-sorting service](https://discuss.google.dev/t/418398) with a fixed path and a model that only picks a label. Its question has no Google answer.

### (c) The owner's own Claude routine today: partly covered

The routine is an AI agent, so trigger 1 fits it. Mail reaches it in two ways:

1. **The app reads it through the Gmail API and puts the text in the job.** This is the default for "Classify" and "Classify all" (newest message) and for the job-posting actions (whole thread). **[Reading]** Probably covered from 2027-02-01.
2. **Claude reads it through its Gmail connector,** when a job arrives without text. **[Reading]** Fine if the connector uses Google's server. Anthropic's [connector page](https://claude.com/docs/connectors/google/gmail.md) doesn't say which server it uses, so this needs checking.

Being the only user doesn't exempt the owner. It does make things simpler: Google's Personal audience, which our setup guide already uses, needs no verification.

## 4. What we keep, against the rules

Read from the code on `main` (`migrations/`, `app/core/lifecycle.py`, `app/gmail/sync.py`, `app/fresh_start/store.py`, `app/runner/store.py`). I did not look at the live database. Today only the owner's mail is real; other accounts have made-up mail.

"OK" means I see no conflict. It doesn't mean Google agreed.

| Data | Where | How long now | Compliant? | Change needed |
|---|---|---|---|---|
| Inbox cache: subject, sender, other person, date, labels, ids | `threads_cache` | While the thread is in the inbox; removed at the next sync after it leaves. Up to 300 threads in a full sync | OK while connected. **Not on disconnect:** nothing deletes it | Delete on disconnect |
| Label names; sync position and a hash of the address | `labels_cache`, `sync_state` | Until replaced, or another mailbox is connected | Same | Delete on disconnect |
| Subjects and thread ids of Claude runs | `runs`, `run_threads` | 90 days after the run ends | Unclear: hard to call 90 days an "active task" | 30 days; delete on disconnect |
| Job postings found in emails (title, company, link), and Claude's questions | `runs.result` | 90 days after the run ends | **Risky:** made by an AI, so it may count as "findings" with a 30-day limit | 30 days from reading; delete on disconnect |
| Fresh Start: sender, subject, date, suggested label, confidence | `fresh_start_emails` | 90 days after the run ends, or once 10 newer runs push it out | **Risky** for label and confidence, same reason. Unclear for the rest | 30 days from reading; delete on disconnect |
| **Unfinished** Fresh Start runs | Same | **No limit.** Clean-up only looks at finished runs | **No** | Expire them too |
| Email text sent to a model | Memory only | Not stored or logged by us | OK here. The model's host has its own rules | Pin a host that keeps nothing and doesn't train; name it in the privacy page |
| Email text sent to Claude | The owner's Claude account | Set by Anthropic and the owner; not checked | Unclear on disconnect | Owner: check history settings |
| Saved answers to repeated requests | `idempotency_keys` | 48 hours, then removed at start-up or during use | OK | Delete on disconnect |
| Sorting rules and examples the person typed | `classification_rules` | Until changed | OK: typed by the person, not read from Gmail | Ask people not to paste real emails |
| Gmail sign-in token | Secret Manager | Until replaced | OK while connected | Revoke and delete on disconnect |
| Database backups and history | Database host | Not checked | Unclear | Find the period; keep it to 30 days or less |

Three gaps matter most:

1. **There is no disconnect step.** If Google refuses the token, the app says Gmail is disconnected but deletes nothing. The privacy page tells the owner to delete the database.
2. **The 90-day clean-up runs only when the app starts.** A long-running copy can go past its limit.
3. **Test sets** ([#52](https://github.com/joeflack4/winnowbox/issues/52)) must use made-up mail only, because of 2(f).

## 5. What Google's MCP server and CLI offer

| Question | Answer |
|---|---|
| Who | Workspace and personal accounts. Needs a sign-in client marked for AI agents |
| Read | Search threads (up to 50 a page, with sender, subject and a short snippet), read a thread or message, list labels |
| Change | Add and remove labels, create and rename labels, drafts, filters, trash, spam |
| Send | Send, reply, forward. Google asks the person to approve mail to others |
| Missing for us | No change history (our quick sync uses it), no push, no batch change, no label delete in the [tool list](https://developers.google.com/workspace/gmail/api/guides/configure-mcp-server) |
| Free limit | [5,000 requests a day](https://developers.google.com/workspace/gmail/api/guides/quotas) **for the whole project, all users together**. A search page counts as 10, most others as 1 |
| Paid tier | Every MCP request is billed from 2027-04-01, with no free daily part |
| CLI | [`gwscli`](https://developers.google.com/workspace/guides/workspace-cli) is for a terminal: one signed-in account per computer user. A poor fit for a web app with many users |

**What that means for Fresh Start [Reading, from the numbers above].** A run of 3,000 emails costs about 600 requests to list (60 pages of 10). Labelling every one through MCP adds 3,000. So the free tier fits about **one** full run a day for everybody. If approved labels go through the Gmail API instead, it fits about **eight**, before any body reads.

**Archiving through MCP is a problem [Others].** One developer [tested it](https://discuss.google.dev/t/418398) on a personal and a Workspace account. Labels worked without a prompt, but each archive needed its own approval in Google's dialog. I haven't tested this.

## 6. Options

| Option | Effort | Risk |
|---|---|---|
| **A. Stay on the Gmail API as is** | None | **High.** Breaks the likely meaning of clause 1 for the AI parts, and we'd have to explain it at verification. The disconnect gap remains |
| **B. Stay, but fix retention and disconnect** | Low to mid | **Medium.** Fixes clause 2, which is what clause 3 punishes. Leaves clause 1 open. Fine as a first step |
| **C. Move everything to MCP** | High | **Medium.** Safest on clause 1, but we lose quick sync, archiving may need a prompt each time, and all users share 5,000 requests a day |
| **D. Mix: people's clicks on the Gmail API, AI reading on MCP** | Mid | **Low to medium.** Matches Google's advice on separate clients. Two connections to maintain, and Google could still say the whole app counts |

## 7. Recommendation: D, starting with B

How sure: about 80% that this is the right direction, and about 60% that Google would accept every detail, mainly the label step in item 4.

1. **Before 2027-02-01, fix what we keep.** 30 days instead of 90, unfinished runs included, clean-up on a schedule, and a real "Disconnect Gmail" that revokes the token and deletes the data. This is right under every reading, so it needs no answer from Google.
2. **Before 2027-02-01, change the owner's "Classify".** Send Claude only thread ids, and let it read them through its Gmail connector. The routine's prompt already handles a job without text. First check that the connector uses Google's server. The cost: slower runs, and Claude opens the mail itself.
3. **Build Fresh Start on real mail with MCP from the start** ([#49](https://github.com/joeflack4/winnowbox/issues/49)), on its own AI-marked client. Our code would still call the server in fixed steps, and the model would still get no tools. Drop the snippet that search returns.
4. **Apply approved labels through the Gmail API,** because a person clicked. This is the least certain part. If Google says no, labels can move to MCP.
5. **Don't open Gmail to other people yet.** Ask Google first (section 9).

Why not wait: the edit of 12-21 moved towards covering apps like ours, and items 1 and 2 are small.

What would change my mind: Google saying that fixed code with a tool-less model may stay on the Gmail API (then B is enough), or that one AI feature makes the whole app an AI tool (then C).

**The owner decides:**

- Take option D, or B only until Google answers?
- Is 30 days of suggestions and run history enough?
- Post the question in section 9, and where?

## 8. Still unclear, as of 2026-12-24

| Question | Best evidence so far |
|---|---|
| Does the rule cover personal accounts? | No exception in the text; asked on the forum, unanswered |
| Does "querying by an AI model" include sorting by a model with no tools? | Undefined; the wording is three days old |
| Can one app keep a Gmail API part and an MCP part? | The sign-in client page suggests yes; the Addendum doesn't say |
| Is a label chosen by a model but approved by a person "driven by" the model? | Nothing found |
| Are suggested labels user data or "findings" (30 days)? | The definition can be read both ways |
| Is a list waiting for review an "active task", and for how long? | Undefined |
| What does "technical enforcement" do to a client not marked as AI? | Only the quota limit is described |
| Does an email client conflict with 2(g)? | Email clients are an approved use, and 2(g) is about using data to develop a product; asked on the forum, unanswered |
| Does Claude's Gmail connector use Google's MCP server? | Anthropic's page doesn't say |
| How long may the Gmail API's answers be cached? | The API terms point to the cache header; I didn't check what Gmail sends |

Check the Addendum again before 2027-02-01. It has already changed once.

## 9. Draft question to Google (NOT sent)

Where it could go:

- **Google's [developer forum](https://discuss.google.dev/):** public, and the one place I found a Google employee answering. Unofficial.
- **A Workspace support case:** needs a Workspace administrator. Forum users recommend it for a written answer.
- **The verification team:** only once an app has been submitted.

> **Subject: Workspace AI Tools Addendum (2026-12-21): a Gmail labelling app where the model has no tools**
>
> We run a small web app that helps a person label their own Gmail (`gmail.modify`). It has two parts:
>
> - **Inbox.** The person reads, labels, archives and sends by clicking. No AI is involved.
> - **Label suggestions.** When the person starts it, fixed code lists up to 3,000 of their emails and sends sender and subject (for unclear ones, up to 2,000 characters of text) to a hosted model. The model has no tools and no Google access, and only picks from a list of labels. Nothing changes in Gmail until the person approves.
>
> 1. Does clause 1 require a Google MCP server for the suggestions part?
> 2. If so, may the inbox part stay on the Gmail API with a separate standard OAuth client?
> 3. May labels the person approved be applied through the Gmail API?
> 4. Does the Addendum apply to personal @gmail.com accounts?
> 5. Are suggested labels "user data" or "Google Technical Information" with the 30-day limit? May sender and subject be kept while the person reviews the suggestions?
>
> A yes or no to each would be enough for us to plan. Thank you.

## 10. Sources

All read 2026-12-24.

- **Google, terms and policy:** [Addendum](https://workspace.google.com/terms/ai-tools/), [November version](https://workspace.google.com/terms/ai-tools-20261124/), [API terms](https://developers.google.com/terms), [API user data policy](https://developers.google.com/terms/api-services-user-data-policy), [Workspace user data policy](https://developers.google.com/workspace/workspace-api-user-data-developer-policy)
- **Google, technical:** [usage tiers](https://developers.google.com/workspace/tools-safety), [Gmail MCP setup](https://developers.google.com/workspace/gmail/api/guides/configure-mcp-server), [search tool](https://developers.google.com/workspace/gmail/api/reference/mcp/tools_list/search_threads), [Gmail quotas](https://developers.google.com/workspace/gmail/api/guides/quotas), [approval prompts](https://developers.google.com/workspace/guides/mcp-elicitation), [CLI](https://developers.google.com/workspace/guides/workspace-cli), [Gmail scopes](https://developers.google.com/workspace/gmail/api/auth/scopes), [OAuth clients](https://support.google.com/cloud/answer/15549257), [when verification isn't needed](https://support.google.com/cloud/answer/13464323)
- **Google, news:** [Workspace blog](https://workspace.google.com/blog/product-announcements/built-for-trust-and-control-new-ai-agent-protections-and-developer-tools-in-google-workspace), [Workspace Updates](https://workspaceupdates.googleblog.com/2026/11/mcp-servers-cli-standardized-usage-tiers-now-available.html)
- **Forum:** [reply from Google staff](https://discuss.google.dev/t/423194), [labelling service](https://discuss.google.dev/t/418398), [model on fetched data](https://discuss.google.dev/t/417489), [productivity apps](https://discuss.google.dev/t/417265), [where to ask](https://discuss.google.dev/t/416951)
- **Others:** [comparison of the two versions](https://dev.to/dudko-dev/googles-30-day-rule-and-your-drive-index-what-the-december-21-edit-changed-5561), [guide for app makers](https://www.soloop.io/blog/google-workspace-ai-tools-addendum) (written before the edit), [Android Authority](https://www.androidauthority.com/google-ai-agent-rules-gmail-drive-mcp-30-day-limit-3747088/)
