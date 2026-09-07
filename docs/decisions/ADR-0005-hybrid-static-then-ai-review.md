# ADR-0005: Hybrid review - deterministic static checks first, AI sized to the free tier

- **Status:** Accepted
- **Date:** 2026-09-05
- **Affects:** AI Engine Spec v1.0 §2.3 (token budget), §3 (reviewer), `backend/app/services/static_checks.py`,
  `backend/app/services/review_service.py`, `backend/app/core/config.py`

## Context

1. Groq's free tier (`on_demand` service tier) rejects any single request above **8,000 tokens**
   with HTTP 413 (`tokens per minute (TPM): Limit 8000, Requested N`). The spec's 12K per-call
   budget (1K system + 4K diff + 6.5K context + 2K reply) therefore failed on real reviews.
2. Source code tokenizes denser than prose: Groq counted ~30K tokens for 36K characters of
   code, where the spec's chars/4 estimate predicted ~10K.
3. The product owner asked that KIO use Python libraries and rules wherever they apply, and the
   LLM only for what rules cannot decide, so that reviews stay useful even when the model is
   unavailable.

## Decision

- **Static layer first.** Every review (PR or repository scope) runs `static_checks` before the
  model: ruff (pyflakes, bugbear, syntax, bare except, selected security rules) on Python files
  via stdin, and regex rules for all languages (hardcoded credentials, eval / innerHTML, empty
  catch, debug leftovers, TODO markers). Files are parsed by KIO-side tools only; repository code
  is never executed (unchanged invariant, AI Engine Spec §4). PR mode keeps only findings on
  changed lines. Findings are stored with `source="static"` and an exact rule id.
- **Static findings feed the model as hints** in a labelled, size-capped block ("already
  reported - do not repeat") so the AI budget goes to logic and data-flow issues.
- **Budgets sized to the provider.** Defaults are 2,000 diff + 2,000 context + 1,000 system +
  2,400 reply ≈ 7.4K tokens; `estimate_tokens` uses chars/3 (+10%) instead of chars/4. Both remain
  `.env` settings (`DIFF_TOKEN_BUDGET`, `CONTEXT_TOKEN_BUDGET`).
- **413 handling.** A `LLMRequestTooLarge` error carries the provider's limit and requested
  counts; the review shrinks the context budget proportionally and retries (max three attempts).
- **Graceful fallback.** If the model is unavailable after retries, the draft is still created
  from static findings with `model="static-only"` and the error recorded in `llm_error`; the job
  fails only when there is nothing at all to show. The approval gate is unchanged.
- **Provider chain.** `FallbackProvider` is an ordered chain: Groq → OpenRouter (`openrouter/free`,
  routes to an available free model) → AIMLAPI (needs credit) → Ollama (if enabled). Each is an
  OpenAI-compatible endpoint behind its own circuit breaker; keys live only in `backend/.env`.
  A 413 from one provider is not final: a later provider may accept the request.
- **AI wins on overlap.** A static finding on the same file and line as an AI finding is
  dropped; the AI explanation carries more context.

## Consequences

- Reviews work on the Groq free tier again and degrade honestly instead of failing.
- Spec §2.3 table is superseded by the config defaults above; AI Engine Spec text to be updated
  at the next doc revision. Ollama fallback budgets are unaffected (local models take larger
  prompts; raise the budgets in `.env` when `LLM_PROVIDER=ollama`).
- The static layer adds ~1-3s per review (ruff subprocess per Python file, max 10 files).

## Amendment, 2026-09-07: the reply slot was too small

The reply slot was originally 1,500 tokens, sized before `review_v2` asked the model for a
verdict, testing notes, positives and up to `review_max_findings` findings each carrying the
problematic *and* the corrected code. A real review needs about 2,000 completion tokens, so the
model was being cut off mid-JSON.

That failed in a way that hid its own cause: Groq validates its own output in `json_object`
mode, so a truncated reply came back as **HTTP 400 `json_validate_failed`** - indistinguishable
in the logs from a provider outage. The chain fell through to OpenRouter, whose reply was also
unusable, and the review surfaced to the user as `DependencyUnavailable: AI output failed
validation twice`.

Changed:

1. Reply slot 1,500 → **2,400**; context budget 2,500 → **2,000** so the request still fits the
   8K free-tier limit (7.4K total). `test_the_token_budget_fits_the_free_tier` asserts both the
   ceiling and that the reply slot can hold `review_max_findings` findings.
2. `json_validate_failed` is recognised and reported as a response-budget problem of ours, not
   as the provider being unavailable.
3. Truncated JSON is **salvaged** rather than discarded - the findings that did arrive are kept
   and the half-written tail is dropped.
4. A single unusable answer no longer aborts a repository review: it is not an outage, so the
   remaining chunks are still reviewed.
5. When a review genuinely produces nothing, it is stored with the reason rather than raising,
   and its summary says the code was **not** reviewed - never an empty finding list that could
   read as "clean".
