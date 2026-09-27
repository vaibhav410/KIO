# KIO — AI Engineering Intelligence & Open-Source Contribution Platform

KIO reviews a pull request with the code *around* it, proves each fix in a sandbox, and never
changes your repository without you.

Two products in one codebase:

- **For engineering teams** — context-aware PR review, functional issue detection, and fixes
  that are verified against the repository's own tests before you are asked to approve them.
- **For open-source contributors** — paste any public GitHub URL and get a structure mind map,
  issues tagged by difficulty, and step-by-step contribution guidance. No account needed.

**Every repository-changing action requires an explicit human approval.** KIO never
auto-commits, auto-pushes, auto-merges, or opens a pull request on its own.

**Cost: $0.** Every dependency runs on a permanently free tier.

---

## What it does

| Capability | How it works |
|---|---|
| **Repository analysis** | Builds the import/symbol graph — files, functions, routes, tests, dependents — once, then reuses it. |
| **Context-aware review** | Sends the changed code *plus* its tests, imports, dependents and models, chosen by a deterministic graph and fitted to a token budget. Never the whole repository. |
| **Functional issue detection** | Findings carry severity, exact file and line range, what/where/why/impact, and the evidence used. Low-confidence findings are labelled *needs verification*. |
| **Verified fixes** | Nine stages: patch validation → static checks → baseline tests → sandboxed re-run → regression detection → AI re-review → a deterministic verdict. No model confidence ever decides PASS or FAIL. |
| **Docs & weekly reports** | README/API docs from the stored analysis, plus weekly engineering reports, exportable to PDF, on demand or on a schedule. |
| **Open-source explorer** | Public repo analysis cached 24 h, a D3 mind map, difficulty-classified issues, skill matching, and per-issue contribution guidance. |

### What it deliberately does not do

- It does not send your whole repository to a model.
- It does not execute AI-generated code. Verification runs only the repository's *own*
  declared test command, in an ephemeral workspace with a minimal environment.
- It does not treat model output as correct. Hallucinated file paths are dropped, out-of-range
  line numbers are cleared, and an empty result never reads as "no issues found".

---

## Status

Every functional requirement in the SRS (FR-A through FR-F) is built and tested.

| Area | State |
|---|---|
| Auth, GitHub connection, repository analysis | Complete |
| PR review, findings, approval gate | Complete |
| Fix generation, sandbox verification, verdicts | Complete |
| Documentation, weekly reports, scheduling | Complete |
| Open-source explorer, mind map, contribution guidance | Complete |
| Backend tests | 262 passing · 90.8% coverage on `services/` and `core/` |
| Browser tests | 21 passing (responsiveness at 375 / 414 / 768 / 1440 px) |
| Remaining | AI evaluation harness (SRS §8.2) and the first production deploy |

---

## Architecture

```
Browser → Next.js (Clerk session) → FastAPI (verifies the Clerk JWT) → services
                                        ↓
                    Neon Postgres · Upstash Redis · GitHub · LLM providers
```

The review path:

```
PR diff → diff parser → changed files → context retriever (imports, dependents, tests)
        → token-budgeted context → AI reviewer → validated findings
        → fix generator → sandbox verification → verdict → human approval
```

Every outbound dependency sits behind retry-with-backoff and its own circuit breaker, and
degrades honestly — an HTTP 503 with `Retry-After`, never a silent failure.

**LLM providers** form a configurable chain (`openrouter → groq → gemini` in production). Model
ids and provider order live in configuration, never in code, so a failing provider is routed
around with an environment change and no code deploy. Paid providers are opt-in by name, so a
stray API key can never bill a deployment.

---

## Stack

Next.js 15 (App Router, TypeScript, Tailwind v4) · Clerk · FastAPI (Python 3.12) ·
Neon Postgres (SQLAlchemy 2 + Alembic) · Upstash Redis · GitHub OAuth (repository access only,
never login) · Groq / OpenRouter / Google Gemini.

---

## Quick start

### 0. Accounts (all free)

Neon · Upstash · Clerk · a GitHub OAuth App · Groq. `backend/.env.example` and
`frontend/.env.example` list every variable, with placeholders only.

### 1. Backend

```bash
cd backend
py -3.12 -m venv .venv
.venv/Scripts/pip install -e ".[dev]"     # macOS/Linux: .venv/bin/pip
cp .env.example .env                       # then fill it in
alembic upgrade head
uvicorn app.main:app --reload
```

### 2. Frontend

```bash
cd frontend
npm install
cp .env.example .env.local                 # then fill it in
npm run dev
```

On Windows, `start-kio.cmd` launches both and `stop-kio.cmd` stops them.
`start-kio-mobile.cmd` binds them to your Wi-Fi address so you can open KIO on a phone.

### 3. Quality gates (identical to CI)

```bash
# backend
ruff check app tests alembic scripts && mypy app && pytest --cov=app/services --cov=app/core

# frontend
npm run lint && npm run typecheck && npm test && npm run build
npm run e2e        # every public page at 375 / 768 / 1440 px, no sideways scroll
```

---

## Deployment

| Target | Configuration |
|---|---|
| Backend → Render | `render.yaml` — Python 3.12, `alembic upgrade head` in the build, health check `/healthz` |
| Frontend → Vercel | `frontend/vercel.json` — set **Root Directory** to `frontend` in the dashboard |

Secrets appear in neither file: Render prompts for each one and stores it outside git.

`GET /healthz?fresh=1` reports the database, Redis, PDF engine, scheduler and the live LLM
chain, marking any provider whose circuit breaker is open, e.g. `groq(open)->gemini`.

### When something breaks

`docs/runbooks/` holds the operational fixes; every one is an environment change plus a
restart, never a code deploy.

- [LLM provider outage](docs/runbooks/llm-provider-outage.md) — provider down, model retired,
  rate-limited, out of credits, or answers failing validation.

---

## Safety guarantees

Enforced in code and covered by tests, not promised in a document.

1. **Approval gate.** The only writes to GitHub are one review comment and, after an explicit
   per-action approval, a commit on a KIO-owned `kio/fix-*` branch plus the pull request that
   opens it. Never the default branch, never a force-push, never a merge.
   `GITHUB_WRITES_ENABLED=false` turns every write endpoint into a 409.
2. **Secrets.** GitHub tokens are Fernet-encrypted at rest, never logged, never sent to a
   model, and never returned by any API. Only two variables reach the browser, both public by
   design.
3. **Sandbox.** AI-generated code is never executed. Verification runs the repository's own
   declared test command in an ephemeral workspace with a minimal environment.
4. **Bounded work.** Files per review, chunks, token budget, retries and concurrent jobs are
   all capped by configuration, so one large repository cannot exhaust the instance or a
   provider's quota.
5. **Honest results.** A review that could not be completed says so. An empty finding list is
   never presented as a clean result, and a partial review is labelled partial.

---

## Documentation

| Document | Path |
|---|---|
| Product requirements | `docs/KIO_PRD_v1.1.pdf` |
| Technical design | `docs/KIO_Technical_Design_v1.0.pdf` |
| Software requirements (SRS) | `docs/KIO_SRS_v1.0.pdf` |
| AI engine specification | `docs/KIO_AI_Engine_Specification_v1.0.pdf` |
| Architecture decisions | `docs/decisions/` — 15 ADRs |
| Slack & Vercel setup | [`docs/integrations.md`](docs/integrations.md) — OAuth apps, env vars, security |
| Operational runbooks | `docs/runbooks/` |
| Engineering conventions | `CLAUDE.md` |

---

## Conventions

Branches `feat/<fr-id>-slug`; Conventional Commits referencing the requirement id, e.g.
`feat(auth): clerk jwt verification [FR-A1]`. One Alembic migration per schema change, always
reversible. Backend: ruff + mypy + pytest (≥80% on `services/`). Frontend: eslint + tsc +
vitest + Playwright.

---

## Author

**Vaibhav Kumar Kanojia** — [@vaibhav410](https://github.com/vaibhav410)

Designed and built as a solo project, from the product requirements through to deployment.
