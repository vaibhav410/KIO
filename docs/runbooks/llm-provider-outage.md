# Runbook: the LLM provider is failing in production

**Symptom:** reviews, fixes, docs or reports fail with `DependencyUnavailable`, or every review
is slow because a dead provider is tried first.

The point of this runbook: **none of these steps need a code deploy.** Model ids, API keys and
the provider order are all environment variables (ADR-0004), so the fix is an env change and a
restart from the Render dashboard.

## 1. Find out what is actually broken (10 seconds)

```bash
curl -s https://<backend>/healthz?fresh=1 | jq '{status, checks, breakers}'
```

The `llm` check names the chain and annotates any provider whose circuit breaker is open:

| `checks.llm` | Meaning | Action |
|---|---|---|
| `groq->openrouter->aimlapi` | All healthy. | None. |
| `groq(open)->openrouter->aimlapi` | Groq is failing; **OpenRouter is serving requests.** | Reviews still work. Consider step 3 to stop paying the failed Groq attempt. |
| `groq(open)->openrouter(open)->aimlapi(open)` | Every provider is failing. | This is an outage - step 2, then 4. |
| `unconfigured` | No key is set. | Set `GROQ_API_KEY`. |

A breaker reopens on its own after `LLM_BREAKER_RECOVERY_SECONDS` (45s), so a brief blip needs
no action at all.

## 1b. Ask each provider directly (30 seconds)

A key being *set* is not the same as a key that *works*. This probes every configured provider
with one tiny completion and reports which can actually serve:

```bash
cd backend && python scripts/llm_probe.py
```

```
order: groq -> openrouter -> aimlapi
  OK    groq         openai/gpt-oss-120b        in 1093ms
  OK    openrouter   openrouter/free            in 3000ms
  FAIL  aimlapi      refused the request (403) - check its API key and account balance
2/3 provider(s) can serve a review.
```

Exit code 0 while at least one provider can serve, 1 when none can.

## 2. Read what the provider actually said

The logs carry the provider's own words, which usually name the problem outright:

```
LLM groq unavailable (LLM provider groq returned 400) - trying next. provider said: {"error":{"code":"model_decommissioned"...
```

| What the provider said | Cause | Fix |
|---|---|---|
| `model_decommissioned` / `model_not_found` / 404 | Groq retired the model id. This has happened before - see ADR-0004. | Step 3a. |
| `json_validate_failed` | **Ours, not theirs**: the reply did not fit the response budget. | Step 3c. |
| `rate_limit_exceeded` / 429 | Free-tier limit hit. | It self-recovers; if constant, step 3b. |
| `invalid_api_key` / 401 | Key revoked or rotated. | Replace the provider's `*_API_KEY`. |
| 429 `insufficient_quota` / `credit_balance_exhausted` | A **paid** provider is out of credits. Not a rate limit - it never recovers, and KIO fails it on the first attempt rather than retrying. | Top it up, or leave it out of `LLM_PROVIDER_ORDER`. |
| 403 `You've run out of funds` | A **paid** provider's balance is exhausted. It will never recover on its own, and KIO is a free-tier product (CLAUDE.md invariant 4). | Step 3b - take it out of the order. |
| Timeouts | Provider is slow. | Raise `LLM_TIMEOUT_SECONDS`, or step 3b. |

## 3. Fix it from the dashboard

Set the variable in Render → Environment. Render restarts the service on save; no deploy.

**a. The model was retired** - point at a current one from https://console.groq.com/docs/models:

```
GROQ_REVIEW_MODEL=openai/gpt-oss-120b
GROQ_FAST_MODEL=openai/gpt-oss-20b
```

**b. The whole provider is unhealthy** - demote or drop it. `LLM_PROVIDER_ORDER` decides which
providers are used and in what order; **a provider left out of the list is not used even though
its key is still set**, so nothing has to be deleted:

```
LLM_PROVIDER_ORDER=openrouter,groq           # keep Groq, but stop trying it first
LLM_PROVIDER_ORDER=gemini,openrouter         # take Groq out entirely
LLM_PROVIDER_ORDER=groq,gemini,openai        # opt in to a PAID provider (never automatic)
```

Free-tier providers (`groq`, `gemini`, `openrouter`, `ollama`) are used whenever their key is
set. **Paid providers (`openai`, `aimlapi`) are never used unless you name them here**, even
with a key present.

Put it back by clearing the variable, which restores the built-in order.

**c. `json_validate_failed`** - the model's answer is being cut off. Lower `REVIEW_MAX_FINDINGS`
(fewer findings per call) rather than raising the response slot, which would push the request
past the 8K free-tier limit. `test_the_token_budget_fits_the_free_tier` guards that ceiling.

## 4. If every provider is down

KIO degrades rather than lying:

- Static checks still run, so a review returns its deterministic findings with the AI marked
  unavailable.
- A review that produced nothing is still stored, and its summary says the code was **NOT**
  reviewed - an empty finding list never reads as "clean".
- Jobs fail with a reason rather than hanging; the user can retry.

So the honest action is usually to wait. To add capacity, get a key for any OpenAI-compatible
API and add it as the OpenRouter or AIMLAPI slot (`*_API_KEY`, `*_BASE_URL`, `*_MODEL`) - the
provider class is generic.

## 5. Confirm

```bash
curl -s https://<backend>/healthz?fresh=1 | jq '.checks.llm'   # no "(open)" markers
```

Then run one review end to end. If it passes, you are done.

## Prevention

- `LLM_PROVIDER_ORDER` and the model ids are config, never code (ADR-0004).
- Each provider has its own circuit breaker, so one failing provider cannot exhaust retries for
  the others.
- The chain is `groq -> openrouter -> aimlapi` by default: two independent fallbacks before any
  user sees an error.

## Known state of the fallbacks (2026-09-07)

Measured with `scripts/llm_probe.py` and an outage drill that revoked the Groq key:

| Provider | Status | Notes |
|---|---|---|
| groq | Healthy | Primary. Free tier, 8K tokens per request. |
| openrouter | Healthy | **Verified to take over**: with Groq's key revoked, 3/3 reviews were served by OpenRouter through the real review path. Routes to whatever free model is available, so the model name varies between calls. |
| gemini | Untested - no key configured | Free tier. In the default order, so it activates as soon as `GEMINI_API_KEY` is set. |
| openai | **Valid key, zero credits** | The key on the build machine authenticates (119 models listed) but every completion returns 429 `credit_balance_exhausted`. Paid, and opt-in only. |
| aimlapi | **Out of funds (403)** | Effectively not a fallback. Being a paid service it does not belong in a free-tier deployment; either top it up or remove it from `LLM_PROVIDER_ORDER`. |

So the live answer today is: **one real fallback (OpenRouter), proven to work.** Adding a second
means another OpenAI-compatible free key in the AIMLAPI slot, or reordering with
`LLM_PROVIDER_ORDER`.
