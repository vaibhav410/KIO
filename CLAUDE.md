# KIO — AI Coding Agent Instructions

KIO is an AI engineering-intelligence platform: context-aware PR review, functional issue
detection, fix generation with sandboxed verification (team workflow), plus a public
open-source explorer with mind maps and contribution matching. Solo project by
Vaibhav Kumar Kanojia, 8-week build to v1.0.0.

## Documents of record (read before inventing anything)

| Doc | Answers | Path |
|---|---|---|
| PRD v1.1 | What & why — features, personas, milestones | `docs/KIO_PRD_v1.1.pdf` |
| Technical Design v1.0 | Architecture, DB schema, UI/UX tokens, free-tier map | `docs/KIO_Technical_Design_v1.0.html` |
| SRS v1.0 | Numbered requirements (FR-A1…FR-F6, NFR-1…13), API contracts, test plan, build order | `docs/KIO_SRS_v1.0.html` |
| AI Engine Spec v1.0 | Context Engine retrieval/budgets, prompts & output schemas, verification sandbox | `docs/KIO_AI_Engine_Specification_v1.0.html` |

Conflict order: AI Engine Spec > SRS > Technical Design > PRD. If code must deviate,
write a one-page ADR in `docs/decisions/` first.

## Hard invariants — never violate, never "temporarily" relax

1. **Approval gate** (NFR-7 as amended by ADR-0006): KIO never writes to GitHub without an
   explicit per-action human approval. The only writes are one review comment (Phase 3) and,
   in Phase 4, a commit on a KIO-owned `kio/fix-*` branch plus the pull request that opens it.
   Never the default branch, never force-push, never merge, no scheduled or batched writes.
   `GITHUB_WRITES_ENABLED=false` must turn every write endpoint into a 409.
2. **Secrets**: GitHub tokens are Fernet-encrypted at rest; never logged, never sent to
   the LLM, never reach the frontend. Browser-exposed env vars are only `NEXT_PUBLIC_API_URL`
   and `NEXT_PUBLIC_CLERK_PUBLISHABLE_KEY` (public by design) — no secrets ever. The one
   server-only exception is `CLERK_SECRET_KEY`, which Clerk's Next.js middleware needs on the
   Vercel server (ADR-0001); it must never be prefixed `NEXT_PUBLIC_`.
3. **Sandbox**: AI-generated code/commands never execute on the host. Verification runs
   only the repo's detected `test_command` in an ephemeral workspace with an empty env
   (see AI Engine Spec §4).
4. **Free tier only**: no paid service, no trial. Budgets: Neon 0.5 GB, Upstash 500K
   cmd/mo, Render 512 MB RAM, Clerk 10k MAU, ~12K tokens per review call.
5. **AI output is untrusted**: validate with Pydantic, drop hallucinated file paths,
   label everything AI-generated until a human approves.

## Stack & layout

- Monorepo: `frontend/` (Next.js App Router, TS, Tailwind), `backend/` (FastAPI, Python 3.12),
  `docs/`. Full folder trees: Design §3.1 (backend) and §4.1 (frontend).
- Postgres via **Neon** (SQLAlchemy + Alembic), Redis via Upstash (RQ jobs),
  LLM via Groq free API behind `LLMProvider` (Ollama fallback). Model ids in config, not code.
- **Auth**: user login/session via **Clerk** (backend verifies Clerk JWTs). GitHub OAuth is
  used *only* to connect repositories (repo access tokens) — it is not the login mechanism.
  Do NOT enable GitHub social login inside Clerk; repo connection is KIO's own
  `/api/auth/github` flow, kept fully separate.
- **DB resilience**: Neon follows the standard failure path — connection failure → retry
  with backoff → circuit breaker → graceful degraded state (honest 503 + re-queued jobs) →
  auto-recover. Neon's idle autosuspend is NORMAL (compute wakes on next connection);
  the retry path absorbs the slow first connect — never write custom DB wake-up/keep-alive logic.
- **Verdicts are deterministic**: the Verdict Engine combines patch-validation, static-check,
  test, regression, and re-review evidence with pure rules (AI Engine Spec §4.3). Never let
  an LLM confidence score decide PASS/FAIL.
- Backend layering: routers = I/O only → `services/` = logic → injected clients for
  GitHub/LLM/DB/Redis so everything unit-tests with fakes.
- Frontend: Server Components by default; client components only for diff viewer, mind map,
  approval actions. TanStack Query for server state; minimal Zustand for UI state.
- UI must use the design tokens from Design §6 as amended by ADR-0002 (dark-first: surface
  `#1A181D`, primary green `#30A46C`, secondary `#FFC53D`, Geist + Geist Mono, 4px spacing
  scale). Token names live in `frontend/src/app/globals.css`. No ad-hoc colors/spacing.

## Component inventory (everything v1.0 contains — build against this list)

- **Core platform**: Next.js frontend · UI component system · FastAPI + API routers ·
  Clerk authentication · GitHub client · Neon PostgreSQL · Upstash Redis · job workers ·
  health checks (`/healthz`) · retry system (backoff) · circuit breaker (GitHub/LLM calls) ·
  cache/resilience layer
- **Intelligence**: Repository Analyzer → `analysis_json` · Context Engine · Token Budget
  Manager · Prompt System (versioned) · LLM Provider · AI Reviewer · Pydantic validation ·
  Finding Engine
- **Fix pipeline** (strict stage order, AI Engine Spec §4): Fix Generator → Patch Validator
  (`git apply --check`) → Static Checks (syntax/type/lint/import) → Baseline Runner →
  Sandbox (patch + tests) → Regression Detector → AI Re-review → Verdict Engine
  (PASS/PARTIAL/FAIL/NEEDS_MANUAL) → Human Approval Gate
- **Product features**: Documentation Generator · Weekly Reports · OSS Explorer · Mind Map ·
  Contribution Detector · Difficulty Classifier · Skill Matcher · Contribution Guidance
- **Engineering**: audit logging · testing · CI/CD · deployment · observability
  (structured logs + free-tier monitoring)

## Conventions

- Branches: `feat/<fr-id>-slug` (e.g. `feat/fr-c5-context-retrieval`), `fix/...`; `main` protected.
- Commits: Conventional Commits, reference FR ids: `feat(pr-review): draft generation [FR-C1]`.
  Author is Vaibhav Kumar Kanojia — do not add AI co-author lines.
- Every feature lands with its SRS acceptance criteria automated as tests.
  Backend: ruff + mypy + pytest (≥80% on `services/`). Frontend: eslint + tsc + vitest.
- Migrations: Alembic, one per change, reversible.
- API shapes must match SRS §5; breaking change ⇒ `/api/v2/`.
- `.env.example` stays complete; real values only in dashboards / untracked `.env`.

## Build order

Follow the SRS §10 traceability matrix top-to-bottom (W1: FR-A OAuth → W2: FR-B analysis →
W3: FR-C review/findings → W4: FR-D fixes + FR-E docs/reports → W5–6: FR-F explorer →
W7: test harness → W8: deploy). Tag milestones v0.1.0 … v1.0.0.

## Definition of done (per feature)

FR acceptance criteria pass in CI · lint/types green · no secret-leak paths ·
approval gate intact · UI matches tokens · docs/OpenAPI updated if behavior changed.
