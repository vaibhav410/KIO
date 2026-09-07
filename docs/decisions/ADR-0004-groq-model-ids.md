# ADR-0004: Replace retired Groq Llama model ids with gpt-oss models

- **Status:** Accepted
- **Date:** 2026-09-04
- **Affects:** `backend/app/core/config.py` defaults, `backend/.env.example`, AI Engine Spec v1.0 §3 model table

## Context

AI Engine Spec v1.0 named `llama-3.3-70b-versatile` (review / fix) and `llama-3.1-8b-instant`
(classification / docs) as the Groq models. On 4 Sep 2026 the Groq free tier no longer serves
either id: `GET /openai/v1/models` returns 404 for them and lists `openai/gpt-oss-120b`,
`openai/gpt-oss-20b`, `qwen/qwen3.8-27b`, `groq/compound` and others instead.

## Decision

- Review + fix generation default to `openai/gpt-oss-120b`; classification / docs / reports default
  to `openai/gpt-oss-20b`. Both support `response_format: json_object`, which the reviewer relies on.
- Ids stay in `Settings` (`GROQ_REVIEW_MODEL`, `GROQ_FAST_MODEL`) and are overridable from `.env`,
  as CLAUDE.md requires ("model ids in config, not code").
- Prompt version, output schemas, token budgets and the ~12K per-call budget are unchanged.

## Consequences

- The spec's model table is updated in place; everything else in §3 still applies.
- Any future retirement is a one-line `.env` change plus a note here; no code change.
- Ollama fallback ids (`qwen2.5-coder:14b`, `llama3.1:8b`) are unaffected.
