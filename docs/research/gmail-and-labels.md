# Google OAuth for Gmail, and a label preset (checked 2026-12-23)

"(inference)" marks my reasoning rather than a statement in a cited source. Pages were read through a summarising fetch tool, so re-read the exact wording before putting it in a policy.

## 0. Read first: new rule for AI tools, 2027-02-01
- The Workspace AI Tools Addendum (last modified 2026-12-21) requires a tool that is, or is driven by, an AI agent, harness or model to use a Google MCP server or the Workspace CLI, not direct REST. Only stated exception: admin-certified internal use. https://workspace.google.com/terms/ai-tools/
- Enforcement starts 2027-02-01. External agents on REST get Standard Tier quotas; quota billing starts 2027-04-01. https://developers.google.com/workspace/tools-safety
- It also: limits stored user data to active user-authorized tasks; caps storage of "Google Technical Information" (embeddings, memory indexes, profiles) at 30 days; bans training, fine-tuning, eval-dataset building and distillation; requires deletion on disconnect. The blog adds dedicated OAuth client IDs for agents. https://workspace.google.com/blog/product-announcements/built-for-trust-and-control-new-ai-agent-protections-and-developer-tools-in-google-workspace
- **Whether this covers Winnowbox is unclear.** The rule applies to a tool that "is or is driven by" a model, or that "systematically retrieves user data for" querying by one. In Winnowbox the model has no tools and never calls Gmail, but subjects are fetched and sent to it. The text says nothing about consumer @gmail.com accounts. Settle it before building "Connect your Gmail".
- Gmail MCP server (asks for gmail.readonly, compose, modify): https://developers.google.com/workspace/gmail/api/guides/configure-mcp-server

## A1. Scope classes
| Scope | Class |
|---|---|
| openid, email, profile | Non-sensitive |
| gmail.labels | Non-sensitive (label create/read/update/delete only) |
| gmail.metadata | Restricted |
| gmail.readonly | Restricted |
| gmail.modify | Restricted |

(gmail.send is Sensitive.) Source: https://developers.google.com/workspace/gmail/api/auth/scopes

**Login only (openid/email/profile):** can go live for everyone without verification.
- Verification is not mandatory for non-sensitive scopes: https://support.google.com/cloud/answer/13463073
- The unverified-app screen and 100-user cap are tied to unapproved sensitive/restricted scopes: https://support.google.com/cloud/answer/7454865 , https://support.google.com/cloud/answer/15549945
- Set Audience = External and publish ("In production").
- Brand verification is optional, but needed to show your app name and logo on the consent screen. Automated check takes minutes, manual 2-3 business days. Needs a verified domain, home page and privacy policy on that domain. https://developers.google.com/identity/protocols/oauth2/production-readiness/brand-verification

## A2. gmail.* scopes by stage
**Testing**
- Only listed test users, max 100; adding one uses up quota. https://support.google.com/cloud/answer/15549945
- Consent and refresh tokens expire after 7 days. Does not apply if only name/email/profile/openid are requested. https://developers.google.com/identity/protocols/oauth2
- Testers see a warning screen.

**In production, unverified**
- "Unverified app" warning, and 100 new users total over the life of the project (not resettable). https://support.google.com/cloud/answer/15549945
- No 7-day expiry. Refresh tokens can still die: revocation, 6 months unused, password change (Gmail scopes), 100 live tokens per account per client. https://developers.google.com/identity/protocols/oauth2
- Fewer than 100 users is an accepted "no verification needed" case (limited audience / personal use). https://support.google.com/cloud/answer/13464323
- Google may revoke tokens with unapproved scopes in production apps at any time. https://developers.google.com/identity/protocols/oauth2/policies

**Owner's existing client:** if it is in Testing, he must re-consent weekly; publishing fixes that. (inference) His account counts toward the 100.

**Restricted-scope verification** https://developers.google.com/identity/protocols/oauth2/production-readiness/restricted-scope-verification
- Public home page describing the app and linking the privacy policy; policy on the same domain, linked from consent screen, with Limited Use compliance.
- Authorized domain verified in Search Console. (inference) Use a custom domain, not the run.app address.
- Brand verification published first.
- Unlisted YouTube demo: full consent flow in English, app name, client ID in address bar, each sensitive/restricted scope in use, every client.
- Justification for each scope; app must be a permitted Gmail type (email client, backup, productivity incl. AI summaries, reporting/monitoring). https://developers.google.com/workspace/workspace-api-user-data-developer-policy
- CASA security assessment if restricted data is stored on or passes through your server. Done by an authorized lab; repeated every 12 months. https://support.google.com/cloud/answer/13465431 , https://www.appdefensealliance.org/standards/casa
- Cost (not set by Google; secondary source, confirm with labs): TAC Security AL1 about $675-855, AL2 about $5,400; other labs quote per engagement. Lab turnaround about 1-3 weeks (AL1), 2-4 (AL2). https://deepstrike.io/blog/google-casa-security-assessment-2025 . The lab/Google assigns the level.
- Time: restricted review "several weeks"; (inference) plan 1-3 months end to end.

## A3. Limited Use: LLMs, training, human reading
Sources: https://developers.google.com/terms/api-services-user-data-policy , https://developers.google.com/workspace/workspace-api-user-data-developer-policy , https://support.google.com/cloud/answer/13463817
- Use data only to provide or improve prominent user-facing features.
- Transfers only for that feature with user consent, security, law, or merger with prior consent. No selling; no ads, credit decisions or data brokers.
- (inference) Sending subject/body to an LLM API for a feature the user asked for fits, if disclosed and consented and the provider does not train on or reuse it.
- No using Workspace data (raw, aggregated, anonymised or derived) to train or improve generalized/foundation models. Only per-user personalised models. https://support.google.com/cloud/answer/13805798
- Humans may not read user data except: user's affirmative agreement for specific messages, security/abuse, legal duty, or aggregated data for internal operations. So no operator browsing of users' mail, including via logs or admin pages.
- Publish a statement such as: "The use of information received from Google Workspace scopes will adhere to the Google User Data Policy, including the Limited Use requirements." Name the LLM provider in the privacy policy.

## A4. Least scope
| Need | Scope |
|---|---|
| Read sender + subject only | gmail.metadata (restricted) |
| Create/rename labels | gmail.labels (or gmail.modify) |
| Put a label on a message (messages.modify/batchModify) | gmail.modify |
| Read bodies | gmail.readonly, or gmail.modify |

- **metadata + labels does NOT allow messages.modify.** The reference lists mail.google.com, gmail.modify and gmail.modify.restricted. https://developers.google.com/workspace/gmail/api/reference/rest/v1/users.messages/modify
- gmail.modify.restricted is described there in an admin / domain-wide delegation context and is not on the scopes page; do not design a consumer app on it.
- labels.create accepts gmail.labels: https://developers.google.com/workspace/gmail/api/reference/rest/v1/users.labels/create
- metadata cannot use `q` in messages.list or format=full/raw: https://developers.google.com/workspace/gmail/api/reference/rest/v1/users.messages/list , https://developers.google.com/workspace/gmail/api/reference/rest/v1/Format
- So the minimum for "read sender+subject and add labels" is gmail.modify alone (restricted). The app can still fetch format=metadata only, to limit what it reads.

## A5. Console steps
1. Create or pick a project: https://console.cloud.google.com/projectcreate
2. Gmail project only: enable Gmail API: https://console.cloud.google.com/apis/library/gmail.googleapis.com
3. Branding: https://console.cloud.google.com/auth/branding . "Get Started" if unconfigured: app name, support email, Audience = External, contact email, accept the data policy, Create. Then add home page, privacy policy, terms, authorized domain.
4. Audience: https://console.cloud.google.com/auth/audience . Under Test users, "Add users", enter addresses, Save. "Publish app" moves to In production.
5. Data access: https://console.cloud.google.com/auth/scopes . "Add or Remove Scopes": openid, userinfo.email, userinfo.profile (login) or gmail.modify (Gmail). Save.
6. Clients: https://console.cloud.google.com/auth/clients . "Create client", type Web application, Authorized redirect URI `https://<app>/api/auth/google/callback`, Create.
7. Copy the secret immediately (shown only once) into Secret Manager. https://support.google.com/cloud/answer/15549257
- Guides: https://developers.google.com/workspace/guides/configure-oauth-consent , https://developers.google.com/identity/protocols/oauth2/web-server
- Redirect must match exactly (scheme, case, trailing slash); changes take 5 minutes to hours. Unused clients are deleted after 6 months.
- Local development: a separate testing project with `http://localhost:<port>/api/auth/google/callback`.
- Gmail connect: `access_type=offline` (add `prompt=consent` to re-issue a refresh token), `state`, its own callback path (e.g. `/api/gmail/callback`).

## A6. Separate clients/projects?
**Yes: separate projects, not just clients.** Consent screen, publishing status, verification and the user cap belong to the project.
- Project 1 "login": openid/email/profile, published, brand-verified, open to all.
- Project 2 "gmail connect": gmail.modify, under 100 users until verified and CASA'd.
- Project 3 (or the existing one) for dev/testing. Google requires separate projects per deployment tier: https://developers.google.com/identity/protocols/oauth2/policies
- Separate projects per feature is my recommendation (inference), not a Google requirement. Use the same brand in both.
- Login security (inference): key accounts on the ID token `sub`; do not auto-link Google sign-in to a password account unless that account's email was verified, or someone can pre-register another person's address.

## B1. What others use
- Gmail: Primary, Social, Promotions, Updates, Forums; Purchases searchable. https://support.google.com/mail/answer/3094499
- SaneBox: SaneLater, SaneNews, SaneCC, SaneBlackHole, optional SaneReceipts. https://sanebox.zendesk.com/hc/en-us/articles/203095496-Beyond-SaneLater-More-Sane-Folder-Choices
- Superhuman: Marketing, Pitch, Social, News, plus custom. https://techcrunch.com/2025/02/19/superhuman-introduces-ai-powered-categorization-to-reduce-spammy-emails-in-your-inbox
- Shortwave: label bundles (Newsletters, Promotions, Travel...). https://shortwave.com/docs/guides/labels
- Fyxer: To Respond, FYI, Comment, Notification, Meeting Update, Awaiting Reply, Actioned, Marketing. https://support.fyxer.com/en/articles/13107658-fyxer-email-categorization-handbook (seen via search only)
- Inbox Zero: To Reply, Newsletter, Marketing, Calendar, Receipt, Notification, Cold Email; also Awaiting Reply, FYI, Actioned; opt-in OTP. https://github.com/elie222/inbox-zero/blob/main/apps/web/utils/rule/consts.ts
- GTD: @Action, @Waiting, Read/Review, Reference. https://gettingthingsdone.com/2012/01/cool-gtd-tip-for-tracking-waiting-for-items-in-outlook/
- Outlook: user-defined colour categories (default names not verified). Popular Gmail guides suggest starting with a few broad labels (Work, Action, Finance) and adding filters.

## B2. Preset: 22 topic labels (12 on by default)
Reply-state labels (To reply, Waiting) are left out: they need the thread, not just sender+subject. Offer them later as a separate axis.

| Label (ON = default) | Definition | Example subjects | Synonyms |
|---|---|---|---|
| People (ON) | A person writing to you about non-work life | "Dinner Saturday?"; "Photos from the weekend" | Personal, Friends, Family |
| Work (ON) | Colleagues, clients, employer, work projects | "Q3 roadmap draft"; "Can you review the proposal?" | Office, Business, Clients, Projects |
| Account & security (ON) | Codes, sign-ins, passwords, account changes | "Your verification code"; "New sign-in on a laptop" | Security, Logins, OTP, Accounts |
| Bills & invoices (ON) | Money you owe or a charge coming up | "Invoice #1042 due Friday"; "Your plan renews soon" | Bills, Invoices, Payments due, Subscriptions |
| Receipts & orders (ON) | Proof you paid or ordered | "Your receipt"; "Order #5521 confirmed" | Receipts, Purchases, Orders, Expenses |
| Banking & investments (ON) | Bank, card, brokerage, retirement | "Your statement is ready"; "Deposit received" | Finance, Money, Bank, Investing |
| Travel (ON) | Flights, lodging, car hire, itineraries | "Your itinerary to Lisbon"; "Check in now" | Trips, Flights, Reservations |
| Events & calendar (ON) | Invites, meetings, tickets, appointments not medical or travel | "Invitation: planning sync"; "Your tickets for Friday" | Calendar, Meetings, Invites, Tickets |
| Notifications (ON) | Automated alerts from apps and tools | "Build failed"; "Someone commented on your doc" | Alerts, Updates, Automated, System |
| Newsletters (ON) | Content you subscribed to read | "The Weekly Digest #88"; "5 stories this morning" | News, Reading, Read later, Subscriptions |
| Promotions (ON) | Sales and offers from brands | "40% off ends tonight"; "A coupon for you" | Marketing, Deals, Offers, Shopping |
| Social & communities (ON) | Social networks, forums, groups, lists | "You have 3 new followers"; "[garden-list] Seed swap" | Social, Forums, Groups, Mailing lists |
| Shipping & delivery | Tracking and delivery status (else Receipts) | "Your package is out for delivery"; "Delivered" | Packages, Tracking, Deliveries |
| Health & medical | Providers, pharmacy, health insurance claims | "Appointment reminder: dental"; "Prescription ready" | Medical, Doctor, Health, Fitness |
| Taxes & government | Tax forms, agencies, licences, voting | "Your tax form is available"; "Licence renewal notice" | Taxes, Gov, Official |
| Insurance & legal | Policies, contracts, signature requests | "Please sign: lease agreement"; "Policy documents" | Legal, Contracts, Insurance, Documents |
| Home & utilities | Landlord, building, repairs, service notices (bills go to Bills) | "Water shutoff Tuesday"; "Technician visit scheduled" | House, Utilities, Rent, HOA |
| School & learning | Your own courses and classes | "Assignment 3 posted"; "Course certificate" | School, University, Courses, Education |
| Kids & family admin | Children's school, childcare, activities | "Field trip permission slip"; "Practice moved to 5pm" | Kids, Daycare, Parenting |
| Job hunt | Applications, recruiters, job alerts | "We received your application"; "10 new jobs for you" | Jobs, Careers, Recruiting |
| Sales pitches | Unsolicited outreach to you | "Quick question about your team"; "Following up on my last note" | Cold email, Pitch, Outreach |
| Donations & causes | Charities, campaigns, petitions | "Your donation receipt"; "Sign the petition" | Charity, Nonprofits, Giving, Politics |

**Tie-breaks** (one label per message): security beats all; owed = Bills, paid = Receipts; a topic label (Travel, Health, Kids, Job hunt) beats generic Receipts/Events/Notifications when enabled; Newsletters = to read, Promotions = to buy; if unsure, leave unlabelled.

**Synonym matching:** normalise case, punctuation and plurals, match name or synonym, then ask the user to confirm the mapping. "Subscriptions" is ambiguous (Bills or Newsletters): always ask. Reuse their label; never rename it silently.

## B3. Grouping thousands of unlabelled emails
| Idea | Seen in |
|---|---|
| Group by sender, domain, subject, date, size | Clean Email Smart Views https://clean.email/features ; Mailstrom https://mailstrom.co/articles/best-email-cleanup-tools-2026/ |
| One decision per sender, applied to past and future | SaneBox training, Mailstrom Auto Clean, Shortwave per-sender rules https://www.shortwave.com/docs/how-tos/manage-auto-apply-labels/ |
| Subscription list ranked by volume | Gmail Manage subscriptions https://blog.google/products-and-platforms/products/gmail/new-manage-subscriptions-unsubscribe/ ; Unroll.Me, Leave Me Alone |
| Plain-language rules, preview on sample mail | Shortwave AI filters, Inbox Zero rules |

Design ideas (mine):
- Start with a free deterministic pass: List-Unsubscribe / List-Id headers, Gmail CATEGORY_* labels, noreply senders, calendar senders.
- Sender queue sorted by unlabelled count, so the first decisions clear the most mail; show "this labels N messages".
- One LLM call per sender cluster (a few sample subjects), not per message. Split mixed senders (shops: receipts vs promos) by subject pattern.
- Confidence bands: high = pre-checked batch approve; middle = review; low = leave alone.
- Learn from the user's existing labels: what each sender mostly got before.
- Dry run, apply with batchModify, keep an undo log; label only, no archive or delete by default.
