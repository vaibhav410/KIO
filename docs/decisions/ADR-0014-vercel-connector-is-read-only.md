# ADR-0014: Vercel is a read-only connector, and `sync` arrives with it

- **Status:** Accepted
- **Date:** 2026-09-26
- **Affects:** `services/connectors/base.py`, `services/connectors/vercel.py`,
  `services/connections_service.py`, `services/reports/{service,weekly}.py`,
  `api/connections.py`, `components/integrations/vercel-connect-card.tsx`
- **Follows:** ADR-0013 (connector seam), Technical Design §8.2

## Context

ADR-0013 left `sync()` unwritten until a connector actually pulled. Vercel is that connector:
§8.2 asks it for "deploy status in weekly reports" and "link findings/fixes to the deployments
they shipped in". It reads; it does not receive KIO's output.

Measured against the live API on 2026-09-26, `GET /v6/deployments` returns `state`, `target`
(production/preview), `created`/`ready` timestamps, and a `meta` block carrying
`githubCommitSha`, `githubCommitRef` and `githubCommitMessage`. That commit sha is the thing
worth having: KIO's findings already know the commit they were found on, so the two sides can
be joined later without storing anything new.

## Decision

**1. One base is wrong for two directions.** `Connector` now holds only `verify()`.
`NotifyingConnector` adds `notify()` (Slack); `PullingConnector` adds `sync()` (Vercel, and
Jira and Sentry when they come). No adapter implements a method it has no use for, and
`ConnectionService` type-checks which kind it has rather than calling and hoping.

**2. Read-only by construction, not by promise.** The adapter calls two GET endpoints and has
no code path that writes. A Vercel token can still deploy and roll back — KIO simply never
asks. The connect screen says so, and the credential is encrypted at rest like every other.

**3. Store the project id, show the project name.** Users know their project by name, so that
is what the form asks for; `verify()` resolves it to `prj_…` and stores that. Renaming a
project in Vercel therefore cannot quietly break a connection. When the name does not match,
the error lists the projects the token *can* see — the fastest way out of a typo.

**4. The window is pushed to Vercel, not filtered in KIO.** `sync` passes `since`/`until` as
milliseconds, so one page covers a week and the free tier's rate limit is barely touched.

**5. Deploy data enriches the existing report; it does not get its own feature.** A
"Deployments" section appears in the weekly report only when Vercel is connected. A failure to
reach Vercel prints one honest line in that section and changes nothing else — same rule as the
GitHub block already follows.

## Consequences

- The weekly report can now put "3 production deploys, 1 failed" next to "5 findings", which is
  the first time KIO's own numbers sit beside what actually shipped.
- Deployments are read at report time for that week only. Nothing is stored, so there is no new
  retention question and no cache to invalidate.
- The commit sha is normalised into `Deployment` but not yet joined to findings. That join is a
  later feature; this ADR only makes it possible.
- Jira and Sentry now have both shapes to copy from: Slack for push, Vercel for pull.
