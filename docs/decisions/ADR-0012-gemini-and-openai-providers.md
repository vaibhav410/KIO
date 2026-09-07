# ADR-0012: Gemini and OpenAI as provider slots; paid providers are opt-in by name

- **Status:** Accepted
- **Date:** 2026-09-07
- **Affects:** `core/config.py`, `main.py::_build_llm`, `api/health.py`, `scripts/llm_probe.py`
- **Touches:** CLAUDE.md invariant 4 ("Free tier only: no paid service, no trial")

## Context

The chain was `groq -> openrouter -> aimlapi -> ollama`. Measured on 2026-09-07, only two of
those could actually serve: AIMLAPI is out of funds (403), so there was **one** real fallback.
The product owner asked for Gemini and OpenAI to be added.

Two things had to be settled.

**Neither needs a new dependency.** `GroqProvider` is a generic OpenAI-compatible client that
already takes a base URL, model and key. OpenAI is native to that shape, and Google publishes an
OpenAI-compatible endpoint at `generativelanguage.googleapis.com/v1beta/openai`. So both are
configuration, not code.

**OpenAI costs money, and invariant 4 says KIO runs on free tiers.** The naive wiring - "build
the provider when its key is set" - is actively dangerous here: `OPENAI_API_KEY` is one of the
most commonly exported environment variables on a developer machine. It was already set on the
build machine. Pydantic reads ambient environment variables, so that wiring would have silently
routed every review through a paid account that nobody chose to use.

## Decision

1. **Two new slots**, both through the existing OpenAI-compatible client: `gemini`
   (`GEMINI_API_KEY`, default `gemini-2.0-flash`) and `openai` (`OPENAI_API_KEY`, default
   `gpt-4o-mini`). Each gets its own circuit breaker, like every other provider.
2. **Free-tier providers are enabled by their key.** `DEFAULT_LLM_ORDER` is
   `groq, gemini, openrouter, ollama`. Gemini has a free tier, so it joins the default order.
3. **Paid providers are opt-in by name.** `PAID_PROVIDERS = {openai, aimlapi}` are selectable
   but never in the default order: a key alone does nothing, and the provider is used only when
   `LLM_PROVIDER_ORDER` names it (`groq,gemini,openai`). Invariant 4 holds - KIO never requires
   a paid service and never spends money the operator did not ask it to spend.
4. **One Gemini compatibility adjustment.** Google answers an invalid key with HTTP 400
   `"Please pass a valid API key"`, where Groq and OpenAI use 401/403. It is classified as
   `credentials_or_billing` like the others, so a wrong key fails on the first attempt instead
   of being retried as a transient fault. Nothing else about the failure handling differs.
5. **An exhausted balance is not retried.** OpenAI reports a spent balance as HTTP 429
   `insufficient_quota` / `credit_balance_exhausted`, which the retry policy treated as
   transient: three attempts with backoff, ~20s burned per call on a provider that can never
   succeed. A 429 whose body names a quota or billing problem now fails on the first attempt
   and is reported as `credentials_or_billing`. Genuine `rate_limit_exceeded` still retries.

## Consequences

- Adding a working Gemini key is a one-variable change and it takes effect immediately.
- Using OpenAI is a two-variable change, which is the point: the second variable is the consent.
- `/healthz` and `scripts/llm_probe.py` report both new providers.
- Measured state at the time of writing: `groq` healthy, `openrouter` healthy and proven to take
  over, `gemini` unconfigured, `openai` key valid but zero credits, `aimlapi` out of funds. The
  runbook records this so nobody assumes more redundancy than exists.
