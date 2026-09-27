# ADR-0015: Slack and Vercel connect through OAuth; pasted credentials become a fallback

- **Status:** Accepted
- **Date:** 2026-09-27
- **Affects:** `alembic/0012_connection_oauth.py`, `models/connection.py`,
  `services/connector_oauth.py`, `services/connections_service.py`,
  `services/connectors/{base,slack,vercel}.py`, `services/github_oauth.py` (state codec),
  `api/connections.py`, `core/{config,errors}.py`, `main.py`,
  `components/integrations/*`, `components/pulls/deployment-checks.tsx`
- **Follows:** ADR-0013 (connector seam), ADR-0014 (Vercel is read-only)

## Context

ADR-0013 and ADR-0014 shipped Slack and Vercel with manual credential entry: paste a webhook
URL, a bot token, or a Vercel API token. That is fine for building KIO and wrong for its
customers. Asking someone to create a Slack app, find a bot token and paste it is a setup
guide, not a product; and a pasted Vercel token is a full-access personal token living in a
third party's database.

Both platforms have a first-party install flow, verified against their documentation on
2026-09-27 rather than recalled:

- **Slack OAuth v2** - `https://slack.com/oauth/v2/authorize` with `client_id`, `scope`,
  `redirect_uri`, `state`; the code is exchanged by form-encoded `POST` to
  `https://slack.com/api/oauth.v2.access`, which returns a bot token (`xoxb-`) and the `team`.
  The redirect URI must be HTTPS and must match exactly. `auth.revoke` uninstalls.
- **Vercel "external installation" flow** - the user is sent to
  `https://vercel.com/integrations/<slug>/new?state=...`; Vercel returns them to the
  integration's Redirect URL with `code`, `configurationId`, `teamId` and the same `state`.
  The code is exchanged by form-encoded `POST` to `https://api.vercel.com/v2/oauth/access_token`,
  which returns `access_token`, `installation_id`, `user_id` and `team_id`. Scopes are set per
  integration as None / Read / Read-Write. `DELETE /v1/integrations/configuration/{id}`
  uninstalls.

## Decision

**1. OAuth is the customer flow; manual entry stays as a developer fallback.** The cards lead
with "Connect Slack" / "Connect Vercel". Pasting a webhook or token still works - it is how KIO
is built and tested, and every connection made before this change keeps working untouched -
but it sits behind a collapsed "For developers" section. Nothing was deleted.

**2. The GitHub pattern, reused rather than reinvented.** The browser gets an authorize URL
from the backend; the provider redirects to a *backend* callback; the code is exchanged
server-side with the client secret; the browser lands on Settings -> Integrations with a
result code. The callback has no Clerk token, so the signed state is the only identity:
`OAuthStateCodec` gained a `purpose` that is part of the signature, so a state minted for one
provider is rejected at every other provider's callback. GitHub keeps its original purpose,
so its existing states and tests are unchanged.

**3. Authorise first, choose second.** A fresh OAuth connection is `pending_selection`:
authorised, but nothing is sent to Slack or read from Vercel on its behalf until the user picks
a channel or project from a list KIO fetches with the new token. The pick is stored **by id**
(`C0123...`, `prj_...`) in `selected_resource_id`, with the name only for display - names
change, ids do not.

**4. One table, six more columns.** Migration 0012 adds `auth_method`, `status`,
`external_account_id/name` and `selected_resource_id/name` to `connections`. It is additive
with server defaults, so existing rows read as `manual` / `active` and keep working. No
per-provider credential tables.

**5. A dead credential is its own state.** Slack's `token_revoked` / `invalid_auth` and
Vercel's 401/403 raise `ConnectorAuthError`. The connection becomes `reauth_required`, the
API answers `409 reconnect_required`, and the card says "Reconnect". A credential being
*offered* at connect time that does not work is still reported as ordinary bad input (422).

**6. Read-only stays structural for Vercel.** The integration is configured with **Read**
scopes for project, deployment, user and team. Every call KIO makes against a customer's
account is a GET. The only non-GET calls are the code exchange and deleting KIO's *own*
integration configuration on Disconnect - a test enumerates every request and fails if
anything else appears.

**7. A deployment is tied to a pull request only by an exact commit SHA.** The PR page asks
for the deployment built from the PR's head SHA. Vercel's `sha` filter narrows the request,
but KIO compares `meta.githubCommitSha` itself and shows nothing unless they are equal. No
branch-name matching, no matching by time.

**8. Disconnect always succeeds locally.** Revoking at Slack or uninstalling at Vercel is
attempted and never blocks deleting the row: a user who asked to disconnect is disconnected
even if the provider is down or the token already dead.

## Consequences

- A customer connects Slack in two clicks and a channel pick, and never sees a token.
- The server needs six new variables for the providers it offers (see `docs/integrations.md`).
  An unconfigured provider's Connect button is replaced by a plain "not set up on this server"
  note - `GET /api/connections` reports `oauth_available` per provider.
- The Slack app must request `chat:write`, `chat:write.public` and `channels:read`.
  `chat:write.public` is what lets KIO post to any public channel without an invite, which is
  why the channel list is the whole choice rather than "channels someone invited the bot to".
  Private channels are not offered.
- Slack requires an HTTPS redirect URI, so local development of the OAuth flow needs a tunnel;
  the manual fallback covers everyday local work.
- Existing manual connections are not migrated to OAuth automatically - there is no token to
  migrate them with. The card offers the switch.
