# ADR-0013: The connector seam lands with its first connector, not before it

- **Status:** Accepted
- **Date:** 2026-09-26
- **Affects:** `models/connection.py`, `alembic/0011_connections.py`, `services/connectors/`,
  `services/connections_service.py`, `api/connections.py`, `services/reports/service.py`,
  `components/integrations/slack-connect-card.tsx`
- **Touches:** Technical Design §8.1–§8.2 (Connector Expansion Roadmap)

## Context

Design §8.1 says a `connections` table "is included in the v1.0 schema as a dormant migration so
adding the first connector is additive". It never was: v1.0 shipped with `github_connections`
only. So the first connector had to bring the seam with it.

§8.2 names Slack as the first wave, and it is also the one that finishes something already
built: the weekly report (FR-E4) generates, stores and schedules fine, and then stops. Nothing
carries it anywhere. Slack is not a new feature so much as the missing last step of one.

Two shapes were possible. Reuse `github_connections` by adding a `provider` column, or give
connectors their own table. GitHub's row is not shaped like a connector's: it carries
`github_user_id`, `github_login`, `avatar_url` and OAuth scopes, and it is the repository grant
the whole product depends on. Widening it would make every future tool inherit columns that
mean nothing to it, and would put the product's most important credential in the same table as
a Slack webhook.

## Decision

**1. A separate `connections` table, one row per (user, provider).** Three columns do the work:
`provider`, a Fernet-encrypted `credentials_encrypted` blob whose shape is the connector's own
business, and a non-secret `target_label` ("KIO · #kio-reports") so the UI can say where output
goes without decrypting anything. GitHub keeps its own table and its own flow.

**2. The interface is `verify` + `notify`, and `sync` is not written yet.** §8.1 names three
methods. Slack needs two. An empty `sync()` on every adapter is a worse starting point than
adding it with the first connector that actually pulls (Jira or Sentry), which is also the
first time its return shape can be designed against something real.

**3. Verify before store.** A credential is checked against the live tool before a row is
written, so a connection that never worked is never saved and the settings page cannot show a
green badge that is a lie.

**4. Delivery is best effort and never fatal.** A failing Slack records `last_status` and
`last_error` on the row and returns; it can never fail a generated report. A report that exists
but was not announced is a small problem. A Slack outage that loses the report is not.

**5. Errors are classified by whether retrying can help, not by status code.** Slack answers
`500` with a body of `messages_tab_disabled` for a webhook pointed at a switched-off DM tab —
measured against the real API on 2026-09-26, not guessed. Retrying that three times burns the
workspace's rate limit and buries the cause. `ConnectorError` is permanent and stops at once;
`ConnectorUnavailable` is the only thing the retry policy and circuit breaker act on.

## Consequences

- Adding Vercel, Jira, Notion or Sentry is now an adapter plus a row — no migration.
- The approval rule in §8.2 holds: this connector is outbound only. It posts KIO's own output
  into a channel the user chose, and has no read or write path into the workspace.
- Credentials live under the same rules as the GitHub token: encrypted at rest, never logged,
  never returned to the browser, never sent to a model. A test asserts the raw token cannot be
  found in the stored row.
- Scheduled delivery inherits the free tier's one real limitation: Render sleeps when idle, and
  the keep-warm workflow only covers weekdays 03:00–16:59 UTC. A schedule outside that window
  may deliver late. That is a property of the deployment, not of the connector, and is recorded
  here so the next person does not debug Slack for it.
