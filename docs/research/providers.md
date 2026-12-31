# "Bring your own AI account" for Winnowbox: provider research (checked 2026-12-23)

Marks: **[2nd]** = secondary source or search summary only. **[unverified]** = background knowledge, not checked today.

## Corrections since (2026-12-31)

The plan that was built is [ai-accounts.md](../plans/ai-accounts.md). Where it differs from what follows, the plan is right:

- **Ollama and other local servers** can be used from the hosted app: the person's browser calls the program on their computer (plan, section 4). Self-hosting is not needed.
- **Keys** are sealed with a key derived from an existing secret, not Cloud KMS.
- **Checking a key** sends no text at all. The "Test" button sends a made-up question to the chosen model.
- **Also offered:** Together, DeepInfra (without its Google and Anthropic models) and Fireworks. **Not offered:** DeepSeek (allows training), SambaNova (no clear policy), Nebius for now.
- **Anthropic:** API version `2026-10-21` takes no `temperature`; the default model is `claude-haiku-5-5`, with structured output in `output_config.format`. A spending cap can answer 429 with `enforced_spend_limit_reached`, and a workspace's own limit answers 400, which looks like any refused request.
- **Sample accounts** never use the deployment's Hugging Face token.

## 0. Read first: Gmail data rule
Google's [Workspace API user data policy](https://developers.google.com/workspace/workspace-api-user-data-developer-policy) allows sending Gmail data to an AI service only for a visible, user-consented feature, and bars using it to train generalized models. So avoid any route where the provider may train on inputs: Gemini unpaid tier, Google AI Ultra pilot, Mistral free tier, opt-in logging on routers. Disclose the chosen provider in-app before consent.

## 1. Summary

| Provider | OAuth that bills the user | Consumer subscription from a third-party web app | Route |
|---|---|---|---|
| Hugging Face | Yes: HF OAuth, scope `inference-api` | n/a (PRO is just credits on the account) | OAuth |
| OpenRouter | Yes: OAuth PKCE, returns a user-owned key | n/a | OAuth |
| Anthropic | None | **Not allowed** | API key |
| OpenAI | Sign in with ChatGPT plan usage: hosted apps need approval | Only approved apps (Plus/Pro) | API key; apply for SIWC |
| Google Gemini | OAuth bills a Cloud project, not an AI Pro plan | Not allowed for unlisted apps | API key (paid tier) |
| Mistral, Groq | None found | n/a | API key |
| Azure OpenAI | Entra multitenant app + customer-assigned role | n/a | Key or Entra |
| AWS Bedrock | None | n/a | Bedrock API key or IAM role |
| Vertex AI | Google OAuth (`cloud-platform`) on user's project | No | OAuth or service account; defer |
| Ollama | None | n/a | Self-host only |

## 2. Hugging Face (deep dive)
- **OAuth:** `inference-api` = "Make inference requests to Inference Providers on behalf of the user" ([OAuth docs](https://huggingface.co/docs/hub/oauth)). Supports PKCE, confidential or public apps, `/oauth/revoke`. Usage is charged to the token owner. Check `expires_in` and refresh-token behaviour in a spike: classification in the background needs a valid token.
- **API:** `https://router.huggingface.co/v1`, OpenAI-compatible `/chat/completions`; `GET /v1/models` lists per-provider price, latency, throughput, `supports_structured_output` ([docs](https://huggingface.co/docs/inference-providers/index)).
- **Change to note:** routing is now "powered by OpenRouter". OpenRouter may route to providers not listed in HF settings (all zero-data-retention) unless the user turns off "Other OpenRouter providers" ([routing](https://huggingface.co/docs/inference-providers/routing)).
- **Restrict providers:** suffix on the model id (`model:deepinfra`) pins one with no failover; `:cheapest`, `:fastest`; per-user or per-org on/off list in settings. **Pin in code** so you control who sees mail. The cost is no automatic failover, so keep your own short fallback list.
- **Structured output:** `response_format: {type: "json_schema", json_schema: {name, schema, strict: true}}` ([guide](https://huggingface.co/docs/inference-providers/guides/structured-output)). Support is per model and provider; read the flag from `/v1/models`. Still validate the JSON yourself.
- **Billing:** PRO $2/month included, Team/Enterprise $2/seat, Free none (buy credits); no markup ([pricing](https://huggingface.co/docs/inference-providers/pricing)). At $0 balance Inference Providers stop ([billing](https://huggingface.co/docs/hub/billing)). Org billing: `X-HF-Bill-To` header.
- **Exhausted:** HTTP 402 ([forum reports](https://discuss.huggingface.co/t/hugging-face-payment-error-402-youve-exceeded-monthly-quota/144968)) **[2nd]**.
- **Manual token fallback:** fine-grained token with only "Make calls to Inference Providers". No per-token spend cap found.
- **Privacy:** request and response bodies are not stored when routing; debug logs up to 30 days without user data or tokens; each provider's own policy also applies ([security](https://huggingface.co/docs/inference-providers/security)).

### Candidate models (from `https://router.huggingface.co/v1/models`, fetched today)
Price is USD per million tokens, input/output. Latency is time to first token; throughput is tokens/s. All rows report structured output support.

| Model:provider | Price | TTFT | Tok/s | Note |
|---|---|---|---|---|
| `openai/gpt-oss-20b:deepinfra` | 0.03 / 0.14 | 181 ms | 127 | Default pick |
| `openai/gpt-oss-20b:groq` | 0.17 / 0.36 | 113 ms | 557 | Fast fallback |
| `google/gemma-4-26B-A4B-it:coreweave` | 0.10 / 0.30 | 224 ms | 152 | Different model family (`:deepinfra` 0.07 / 0.34, 402 ms) |
| `Qwen/Qwen3.5-9B:primeintellect` | 0.085 / 0.125 | 310 ms | 88 | Cheapest output |
| `openai/gpt-oss-120b:crusoe` | 0.05 / 0.25 | 257 ms | 222 | Step up if 20b accuracy is short |

"Strong" is not benchmarked here. Run these on a labelled set of your own (synthetic) mail before choosing. gpt-oss and Qwen may emit reasoning tokens billed as output: set low reasoning effort and check token counts.

## 3. Other providers

### Anthropic (Claude)
1. OAuth: none for third parties.
2. Subscription: no. Anthropic "does not permit third-party developers to offer Claude.ai login" or route via Free/Pro/Max/Ultra credentials ([legal and compliance](https://code.claude.com/docs/en/legal-and-compliance)). Developers should use API keys.
3. Key: scoped to a workspace or org, expiry at creation, optional IP allowlist (beta) ([keys](https://platform.claude.com/docs/en/manage-claude/api-keys)). Spend limits are per org/workspace, not per key: ask users for a dedicated workspace with a limit.
4. Data: inputs/outputs deleted within 30 days, longer if flagged or legally required ([retention](https://privacy.claude.com/en/articles/7996866-how-long-do-you-store-my-organization-s-data)); not used for training without express permission ([API retention](https://platform.claude.com/docs/en/manage-claude/api-and-data-retention)).
5. Errors ([docs](https://platform.claude.com/docs/en/api/errors)): credit/billing 402 `billing_error`; an empty balance has also been seen as 400 `invalid_request_error` "credit balance is too low" **[2nd]**; user-set spend limit 400; tier spend cap 429 with no `retry-after`; rate 429 `rate_limit_error` with `retry-after`; down 500 `api_error`, 504 `timeout_error`, 529 `overloaded_error`.

### OpenAI
1. OAuth: "Sign in with ChatGPT" plan usage is open to open-source and locally hosted apps; hosted commercial apps are in a limited trial via an interest form ([guide](https://developers.openai.com/siwc/token-sharing-open-source), [quickstart](https://developers.openai.com/siwc/quickstart)). Identity sign-in alone does not authorize spending.
2. Subscription: yes only through that approved mechanism (Plus/Pro). Winnowbox is remotely hosted, so it needs approval. Never reuse Codex tokens.
3. Key: "Restricted" per-endpoint permissions ([help](https://help.openai.com/en/articles/8867743-assign-api-key-permissions)) **[2nd]**; hard monthly spend limit per key and per project ([spend limits](https://developers.openai.com/api/docs/guides/spend-limits)).
4. Data: not used for training by default; abuse logs up to 30 days ([your data](https://developers.openai.com/api/docs/guides/your-data)).
5. Errors ([codes](https://developers.openai.com/api/docs/guides/error-codes)): all 429, branch on `error.code`: out of credit `credit_balance_exhausted`; caps `*_spend_limit_exceeded`, `organization_usage_limit_exceeded`; rate `rate_limit_exceeded`, `slow_down`; down 500, 503 `server_is_overloaded`. Bad key 401.

### Google Gemini
1. OAuth: exists, but usage attaches to a Cloud project (`x-goog-user-project`), and the docs present it as a testing setup ([OAuth](https://aistudio.google.com/docs/oauth)). Not a way to use a consumer plan.
2. Subscription: a pilot (to 2027-01-09) lets AI **Ultra** users connect seven listed coding agents; other apps, plugins or proxies risk loss of access, and pilot traffic may be used for training ([pilot terms](https://aistudio.google.com/docs/google-ai-plan-in-other-apps)). Not open to Winnowbox.
3. Key: new keys are service-account-bound "auth keys"; restrict to Gemini API, IP/app restrictions ([keys](https://aistudio.google.com/docs/api-key)). Project spend cap (experimental, about 10 min lag) and account tier caps ([billing](https://aistudio.google.com/docs/billing)).
4. Data: paid tier not used to improve products; unpaid tier is, with human review; EEA/UK/Swiss users require paid ([terms](https://aistudio.google.com/docs/terms)). Abuse logs 55 days ([usage policies](https://aistudio.google.com/docs/usage-policies)). An app cannot assume a key is paid-tier: require a user attestation.
5. Errors ([billing](https://aistudio.google.com/docs/billing), [troubleshooting](https://aistudio.google.com/docs/troubleshooting)): prepay empty 402; billing problem 403; rate 429 (`RESOURCE_EXHAUSTED` **[unverified]**); down 500/503.

### OpenRouter
1. OAuth PKCE: send to `https://openrouter.ai/auth` (S256), exchange at `POST /api/v1/auth/keys` for a user key; `limit` and `expiration` can be prefilled, user can change them; defaults are no cap and no expiry ([OAuth](https://openrouter.ai/docs/guides/overview/auth/oauth)).
2. n/a. 3. Per-key credit limit with daily/weekly/monthly reset; `GET /api/v1/key` shows remaining ([limits](https://openrouter.ai/docs/api/reference/limits)).
4. Prompts not stored unless opted in; training off by default; some "Safety Retention" endpoints keep data, so select ZDR only ([data](https://openrouter.ai/docs/guides/privacy/data-collection)).
5. 402 `payment_required` (credits or key cap), 429 `rate_limit_exceeded`, 502 `provider_unavailable`, 503 `provider_overloaded`; errors can arrive inside a 200 body ([errors](https://openrouter.ai/docs/api/reference/errors-and-debugging)).

### Mistral
No third-party OAuth found. Spend limits per org, workspace, user or key ([limits](https://docs.mistral.ai/admin/billing-usage/limits)). Outputs kept 30 rolling days ([privacy](https://legal.mistral.ai/terms/privacy-policy/)) **[2nd]**; free plan may train on data, opt-out in admin; paid default is stated inconsistently ([help](https://help.mistral.ai/en/articles/347617-do-you-use-my-user-data-to-train-your-artificial-intelligence-models)) **[2nd]**. Errors: 402 spend limit or credits, 429 rate (code 1300) or capacity (3505, 3801) ([glossary](https://docs.mistral.ai/resources/error-glossary)) **[2nd]**.

### Groq
No OAuth found. Org-wide spend limit, not per key: hit gives 400 `blocked_api_access` ([spend limits](https://console.groq.com/docs/spend-limits)). No inference data retained by default; abuse/reliability logs up to 30 days, ZDR available ([your data](https://console.groq.com/docs/your-data)); that page does not state a training policy. Errors: 429 rate, 498 flex capacity, 500/502/503 ([errors](https://console.groq.com/docs/errors)).

### Azure OpenAI
OAuth: a multitenant Entra app that the customer grants "Azure OpenAI User" ([architecture](https://learn.microsoft.com/en-us/azure/architecture/guide/multitenant/service/openai)) **[2nd]**. Keys are per resource, without scopes or a hard spend cap **[unverified]**. Not used to train foundation models; abuse monitoring may sample and store flagged content ([privacy](https://learn.microsoft.com/en-us/azure/ai-foundry/responsible-ai/openai/data-privacy)). Errors: 429 rate/quota, 401/403, 5xx **[unverified]**.

### AWS Bedrock
No OAuth. Long-term Bedrock API keys map to an IAM user, can be limited by IAM policy and lifetime; AWS prefers short-term credentials ([permissions](https://docs.aws.amazon.com/bedrock/latest/userguide/api-keys-permissions.html)). No hard spend cap **[unverified]**. Providers have no access to prompts in Bedrock; third-party gateway endpoints are an exception ([data protection](https://docs.aws.amazon.com/bedrock/latest/userguide/data-protection.html)). Errors: 429 `ThrottlingException`, 503 `ServiceUnavailableException`, `ServiceQuotaExceededException` ([Converse](https://docs.aws.amazon.com/bedrock/latest/APIReference/API_runtime_ConverseStream.html)) **[2nd]**.

### Vertex AI
OAuth scope `cloud-platform` is very broad; expect Google app verification **[unverified]**. Restrict with IAM roles; budgets alert rather than cap **[unverified]**. No training without permission; some models log prompts up to 30 days ([ZDR](https://docs.cloud.google.com/gemini-enterprise-agent-platform/resources/zero-data-retention)). Errors: 429 quota, 403, 5xx **[unverified]**.

### Ollama
No OAuth, no billing. Local server ignores the key; Ollama Cloud uses `OLLAMA_API_KEY` at `https://ollama.com/v1`; docs list JSON mode but not `json_schema` ([compat](https://docs.ollama.com/api/openai-compatibility)). Cloud Run cannot reach a user's localhost: support only when self-hosting. Do not accept arbitrary base URLs (SSRF).

## 4. Recommendation

| Order | Provider | Route | Why |
|---|---|---|---|
| 1 | Hugging Face | OAuth `openid profile inference-api`; pasted fine-grained token as fallback | Same code and models as today |
| 2 | OpenRouter | OAuth PKCE with prefilled `limit` and expiry; force ZDR-capable providers | One click, user-visible cap |
| 3 | OpenAI | Restricted API key with key spend limit; apply for SIWC now | Widely held; OpenAI-compatible |
| 4 | Anthropic | API key in a dedicated capped workspace | No subscription route |
| 5 | Gemini | Paid-tier auth key only | Training risk on unpaid tier |
| 6 | Groq, Mistral | API key (Mistral paid, training off) | Cheap to add once adapters exist |
| Later | Azure, Bedrock, Vertex, Ollama | Only on demand | Heavy setup or unreachable |

**One adapter:** map each response to `ok | out_of_credit | rate_limited | provider_down | bad_credential`, using the body code, not just the status. Retry only `rate_limited` and `provider_down`, with backoff and `retry-after`. On `out_of_credit` or `bad_credential`, pause that user and notify. **Never fall back silently to the owner's token** or to another provider.

**Credential storage**
- Envelope encryption: a fresh AES-256-GCM data key per secret, wrapped by a [Cloud KMS](https://docs.cloud.google.com/kms/docs/envelope-encryption) key with rotation. Store ciphertext, nonce, wrapped key and key version in the database.
- Bind `user_id|provider` as additional authenticated data, so a row copied to another user fails to decrypt.
- Only the runtime service account gets encrypt/decrypt on that one key; turn on KMS data access audit logs.
- Decrypt just before the call; never log headers or secrets; never send them back to the browser (show last 4 characters only).
- OAuth: `state` + PKCE, client secret in Secret Manager, minimal scopes, encrypt refresh tokens too.
- On disconnect or account deletion: revoke where the provider allows it, then delete the row.
- Test on save with a tiny call using synthetic text, and show provider, model and data policy before mail is sent.
