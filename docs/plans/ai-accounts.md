# Which AI answers: plan (2026-12-31)

Tickets: epic #51. Earlier research: `docs/research/providers.md`, `docs/research/google-ai-tools-rule.md`.

## 1. The choice

Each person has one saved choice of who answers their skills and Fresh Start:

| Choice | Who runs the model | Who pays | Email text goes to |
|---|---|---|---|
| `none` (default) | nobody | - | nobody |
| `own` + a connection | a provider they connected | the person | our server, then that provider |
| `local` | a program on their computer | - | our server and their browser only |
| `hosted` | our provider (Hugging Face) | us, within limits | our server, then our provider |

Rules, enforced on the server:

1. **Never fall back from one to another**, and never use the deployment's token for a person who didn't choose `hosted`.
2. A provider gets text and returns text. No tools. Answers are checked as today (`app/runner/model.py`, `app/skill_library/answers.py`).
3. What a model writes about real mail is not stored.
4. A flagged email never shares a request with other senders' mail.
5. Sample mailboxes with `none` keep the built-in examples, labelled as such.
6. **A mailbox somebody connected gets no AI unless `CONNECTED_GMAIL_AI` allows it:** `off` (default), `clicks` (only Classify and library skills on emails the person ticked or clicked; no Classify all), `all`. The owner decides (winnowbox-private#22).
7. The owner's Claude routine for Classify and their own skills stays as it is. The owner can switch Classify to their chosen AI (off by default).

## 2. Providers

One adapter for OpenAI-style chat completions, one for Anthropic, one for Gemini. Base addresses are constants; nobody can type one. No redirects are followed. HTTPS only.

| Provider | Base | Auth | Check a key (no content sent) | Default model | Notes |
|---|---|---|---|---|---|
| OpenAI | `https://api.openai.com/v1` | Bearer | `GET /models` | `gpt-6-luna` | no training by default; ask `store: false` |
| Anthropic | `https://api.anthropic.com/v1` | `x-api-key`, `anthropic-version` | `GET /models` | `claude-haiku-5-5` | workspace-scoped key; subscriptions are not allowed |
| Gemini | `https://generativelanguage.googleapis.com/v1beta` | `x-goog-api-key` | `GET /models` | `gemini-2.5-flash-lite` | person must confirm it's a paid project: free use may train |
| Hugging Face | `https://router.huggingface.co/v1` | Bearer | `GET https://huggingface.co/api/whoami-v2` | `openai/gpt-oss-20b:deepinfra` | pin the host in the model name |
| OpenRouter | `https://openrouter.ai/api/v1` | Bearer | `GET /key` | `openai/gpt-oss-20b` | always send `provider: {zdr: true, data_collection: "deny", require_parameters: true}` |
| Groq | `https://api.groq.com/openai/v1` | Bearer | `GET /models` | `openai/gpt-oss-20b` | |
| Together | `https://api.together.ai/v1` | Bearer | `GET /models` | `Qwen/Qwen3.5-9B` | |
| DeepInfra | `https://api.deepinfra.com/v1/openai` | Bearer | `GET https://api.deepinfra.com/v1/me` | `openai/gpt-oss-20b` | refuse its Google and Anthropic models: other data rules |
| Fireworks | `https://api.fireworks.ai/inference/v1` | Bearer | `GET /models` | check its list | JSON schema support not confirmed |
| Mistral | `https://api.mistral.ai/v1` | Bearer | `GET /models` | Mistral Small, check the id | person must confirm training is off |

Not offered: DeepSeek (allows training), SambaNova (no clear policy). Later: Cerebras, xAI, Nebius, Azure, Bedrock, Vertex.

**Errors**, by body code first, then status:

| Kind | Signs |
|---|---|
| bad key | 401, 403; Gemini 400 `API_KEY_INVALID` |
| out of credit | 402; OpenAI 429 `credit_balance_exhausted`, `*_spend_limit_exceeded`; Anthropic `billing_error`, `enforced_spend_limit_reached`; OpenRouter `openrouter_credits`, `openrouter_key_limit` |
| busy | other 429, with `retry-after`; OpenRouter `openrouter_in_flight_budget` (also as a 402) |
| down | 5xx, Anthropic 529, timeout, an error inside a 200 |

**OpenRouter sign-in** needs no registration. `https://openrouter.ai/auth` with `callback_url`, `code_challenge`, `code_challenge_method=S256`, `limit`, `expiration`, `state`; then `POST https://openrouter.ai/api/v1/auth/keys` with `code`, `code_verifier`, `code_challenge_method`. Bind `state` to the session, as the Gmail connect flow does.

**Subscriptions.** ChatGPT Plus and Pro: possible after OpenAI accepts us (#223). Claude: forbidden for other apps; through a connector instead (#229). Gemini: not possible.

## 3. Keys

`ai_connections`: person, provider, sealed key, last 4 characters, model, what they confirmed, state, dates. Row-level security like every person's table. AES-256-GCM bound to person and provider, with a key derived (HKDF, its own label) from the secret that already protects Gmail connections, so no new secret is needed. Never logged, exported or sent to the browser. Deleted with the account. Without that secret, connecting is switched off.

## 4. Local AI

The browser calls `http://127.0.0.1:<port>`; the person types a port, never an address. The server makes a single-use job that expires, the browser asks the model with `redirect: "error"`, and posts back the raw answer, which the server treats as hostile. Any key for the local server stays in the browser. Desktop Chrome, Edge and Firefox only: Safari blocks it.

- Ollama: its own `/api/chat` with `format` and `options.num_ctx`, because its OpenAI-style route can't set the size and long prompts are cut silently. Hide models that run in its cloud.
- LM Studio and others: `/v1/chat/completions` with a JSON schema.
- First choice of model: `qwen3.5:4b` (3 to 4 GB). Few emails per request, with progress shown.

## 5. Hosted AI

Off for everyone until they switch it on in Settings, Privacy. We save when they agreed, and to which version of the text.

Cost of a request = tokens it reports × our price list, in millionths of a dollar. It is reserved at the highest possible cost before asking and corrected after. If the answer was lost, the reservation stays.

| Limit | Default | Setting |
|---|---|---|
| Each person, each day (free account) | $10 | `HOSTED_AI_DAILY_USD` |
| Everyone together, each day | $10 | `HOSTED_AI_DAILY_USD_ALL` |
| The owner | none, but counted | |

Days are UTC. The provider account's prepaid credit is the last stop.

## 6. Several emails in one request

100 emails of 2,000 characters: about $0.0078 as 100 requests, $0.0020 as one, $0.0022 as four (estimates on the default model). So small groups keep nearly all of the saving, and small models make fewer mistakes with them. One click may be several requests; the person sees one result (#232). Sizes are to be measured (#233).

## 7. Order

1. #219 the base, with #220 and #221. In parallel: #232
2. #230 and #231 (hosted), and #225 (local)
3. #156 Classify on the chosen AI, #222 Hugging Face sign-in, #233 measuring
4. #226, #227, #228, #229; #223 when OpenAI accepts us
