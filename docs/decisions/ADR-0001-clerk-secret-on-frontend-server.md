# ADR-0001: `CLERK_SECRET_KEY` lives on the Next.js server as well as the backend

- **Status:** Accepted
- **Date:** 2026-09-04
- **Affects:** SRS v1.0 §6.2 (env var table), CLAUDE.md invariant #2, Design v1.0 §4.1

## Context

The SRS originally listed `NEXT_PUBLIC_API_URL` and `NEXT_PUBLIC_CLERK_PUBLISHABLE_KEY` as the
only frontend environment variables, with the intent "no secrets ever ship to the frontend".

Clerk's Next.js SDK (`clerkMiddleware`, `auth()`) requires `CLERK_SECRET_KEY` in the Next.js
**server** runtime to verify sessions and perform the handshake. Without it, route protection
and `auth().getToken()` do not work. This variable is not `NEXT_PUBLIC_`, so it is never bundled
into browser JavaScript.

## Decision

`CLERK_SECRET_KEY` is configured in two places: the FastAPI backend (Clerk backend API, future
use) and the Next.js server environment on Vercel. It is explicitly **server-only**.

The invariant is restated precisely: *browser-exposed* variables are limited to the two
`NEXT_PUBLIC_` values; the Next.js server may hold Clerk's secret and nothing else. GitHub
tokens, Groq keys, database URLs, and the Fernet key remain backend-only.

## Consequences

- SRS §6.2 and CLAUDE.md updated with the server-only exception.
- `frontend/.env.example` documents the variable with a "never NEXT_PUBLIC_" warning.
- CI builds the frontend with placeholder Clerk keys; real values live only in Vercel.
- No change to the backend threat model: the frontend still never sees GitHub or LLM credentials.
