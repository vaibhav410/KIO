# Integrations: Slack and Vercel

How to set up the OAuth apps behind KIO's **Connect Slack** and **Connect Vercel** buttons,
for local development and for production. Design rationale: ADR-0013, ADR-0014, ADR-0015.

Everything here is free: a Slack app on any workspace plan and a Vercel integration on the
Hobby plan cost nothing.

---

## How the flow works

```
Settings -> Integrations -> Connect
  -> GET /api/connections/{provider}/authorize     (backend signs a state for this user)
  -> provider consent screen
  -> GET /api/connections/{provider}/callback      (backend, no login token: identity = state)
       code exchanged server-side with the client secret
       token encrypted (Fernet, TOKEN_ENCRYPTION_KEY) before it is stored
  -> Settings -> Integrations?slack=connected
  -> user picks a channel / project  (stored by id)
```

The browser never sees a token, a client secret, or a webhook URL.

---

## Slack

### 1. Create the Slack app

1. Go to <https://api.slack.com/apps> -> **Create New App** -> **From scratch**.
   Name it `KIO`, pick your development workspace.
2. **OAuth & Permissions -> Redirect URLs** -> add the backend callback, exactly:
   - Production: `https://<your-backend>/api/connections/slack/callback`
   - Local: an HTTPS tunnel to port 8000 (Slack refuses `http://`), e.g.
     `https://<tunnel>.ngrok-free.app/api/connections/slack/callback`
3. **OAuth & Permissions -> Scopes -> Bot Token Scopes** -> add exactly these:

   | Scope | Why KIO needs it |
   |---|---|
   | `chat:write` | post the weekly report and test messages |
   | `chat:write.public` | post to a public channel without being invited first |
   | `channels:read` | list public channels so the user can pick one |

   KIO does not read messages. Do not add history or user scopes.
4. **Basic Information -> App Credentials**: copy **Client ID** and **Client Secret**.
5. To let workspaces other than your own install KIO:
   **Manage Distribution -> Activate Public Distribution**. Not needed for your own workspace.

If you created a Slack app earlier with `channels:history` / `commands` for testing, add the
three scopes above and **reinstall** the app - existing tokens do not gain new scopes.

### 2. Backend environment

```
SLACK_CLIENT_ID=
SLACK_CLIENT_SECRET=
SLACK_REDIRECT_URI=https://<your-backend>/api/connections/slack/callback
# optional, this is the default:
SLACK_OAUTH_SCOPES=chat:write,chat:write.public,channels:read
```

`SLACK_REDIRECT_URI` must be byte-for-byte the URL registered in step 1.3. In production the
backend refuses to start if it points at `localhost`.

---

## Vercel

### 1. Create the integration

1. Open the **Integrations Console** - in the Vercel dashboard it lives at
   `https://vercel.com/<your-team>/~/integrations/console` - and choose **Create**.
2. Fill the profile (name `KIO`, a URL slug such as `kio`, logo, short description, website).
   The slug becomes `VERCEL_INTEGRATION_SLUG`.
3. **Redirect URL**:
   - Production: `https://<your-backend>/api/connections/vercel/callback`
   - Local: `http://localhost:8000/api/connections/vercel/callback` (Vercel allows localhost)
4. **API Scopes** - read-only, per ADR-0014:

   | Scope | Permission | Why |
   |---|---|---|
   | Projects | **Read** | list projects to pick from |
   | Deployments | **Read** | production status, latest deployment, commit match |
   | User | **Read** | name the connected account |
   | Teams | **Read** | name the connected team |
   | Integration Configuration | **Read/Write** | only to remove KIO's own installation on Disconnect |

   Leave everything else at **None**. KIO never deploys, rolls back, or changes projects,
   domains or environment variables.
5. Copy the **Client (Integration) ID** (`oac_...`) and **Client Secret**.

The integration does not need to be listed publicly on the Marketplace; an unlisted
integration works for anyone given its install URL.

### 2. Backend environment

```
VERCEL_CLIENT_ID=
VERCEL_CLIENT_SECRET=
VERCEL_REDIRECT_URI=https://<your-backend>/api/connections/vercel/callback
VERCEL_INTEGRATION_SLUG=
```

---

## Production setup (Render + Vercel)

1. Create the Slack app and the Vercel integration with the production redirect URLs above.
2. Add the variables in the Render dashboard (**kio-backend -> Environment**). They are
   declared in `render.yaml` with `sync: false`, so Render asks for them and never stores
   them in git.
3. Redeploy the backend. Migration `0012` runs in the build step.
4. Open **Settings -> Integrations** on the live site. A provider whose variables are missing
   shows "not set up on this KIO server yet" instead of a Connect button.

Nothing is added to the frontend's environment: no `NEXT_PUBLIC_` variable is involved.

## Local testing

- **Everyday work** needs no OAuth apps: use **For developers: use a webhook or bot token
  instead** on the Slack card, or the manual `PUT /api/connections/vercel` route. These are
  the pre-OAuth flows, kept on purpose (ADR-0015).
- **The OAuth flow itself**: Vercel works against `http://localhost:8000`. Slack needs an
  HTTPS tunnel to the backend and that tunnel URL registered as the Redirect URL.
- The automated tests (`tests/test_connector_oauth.py`, `e2e/integrations.spec.ts`) use
  in-process fakes and need no apps or network.

---

## Security

- **Encryption at rest.** Every credential - Slack bot token, Vercel token, pasted webhook -
  is Fernet-encrypted with `TOKEN_ENCRYPTION_KEY` before it is written. The same key and the
  same rules as the GitHub token.
- **Never leaves the server.** API responses carry only non-secret fields: account name,
  selected channel or project, status. Tests assert the raw token is absent from both the
  stored row and every response.
- **Never logged.** OAuth failures log a provider error code at most; codes, secrets and
  tokens are never logged.
- **CSRF / state.** The `state` is HMAC-signed, expires in 10 minutes, carries the KIO user id,
  and is bound to its provider - a Slack state is rejected at the Vercel callback.
- **Redirects.** Callbacks only ever redirect to an origin on the CORS allow-list.
- **Disconnect** deletes the row and tries to uninstall at the provider (`auth.revoke` for
  Slack, `DELETE /v1/integrations/configuration/{id}` for Vercel). A failing uninstall never
  blocks the disconnect. Pasted credentials belong to the user's own app and are not revoked.
- **Revoked access** (user uninstalled KIO, token expired) marks the connection
  `reauth_required`; KIO stops calling the provider and the card asks for a reconnect.
  Weekly reports are still generated - delivery is best effort (ADR-0013).

## Environment variable reference

| Variable | Where | Secret | Required for |
|---|---|---|---|
| `SLACK_CLIENT_ID` | backend | no | Connect Slack |
| `SLACK_CLIENT_SECRET` | backend | **yes** | Connect Slack |
| `SLACK_REDIRECT_URI` | backend | no | Connect Slack |
| `SLACK_OAUTH_SCOPES` | backend | no | optional override |
| `VERCEL_CLIENT_ID` | backend | no | Connect Vercel |
| `VERCEL_CLIENT_SECRET` | backend | **yes** | Connect Vercel |
| `VERCEL_REDIRECT_URI` | backend | no | Connect Vercel |
| `VERCEL_INTEGRATION_SLUG` | backend | no | Connect Vercel |
