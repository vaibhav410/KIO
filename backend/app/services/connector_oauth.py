"""OAuth "Connect" flows for connectors (ADR-0015).

The same shape as KIO's GitHub connection, deliberately:

1. The browser asks KIO for an authorize URL. KIO signs a state carrying the user id and an
   expiry - purpose-bound per provider, so a Slack state is worthless at the Vercel callback.
2. The provider sends the browser back to KIO's backend callback. There is no Clerk token on
   that request; the signed state is the only thing that says whose connection this is.
3. The backend exchanges the code server-side with the client secret. The token is encrypted
   before it touches the database and never goes back to the browser.
4. The browser lands on Settings -> Integrations with `?slack=connected` or a reason code.

Nothing is selected yet at that point: the connection is `pending_selection` until the user
picks a channel or a project from a list KIO fetches with the new token.
"""

from __future__ import annotations

import logging
from abc import ABC, abstractmethod
from typing import Any
from urllib.parse import urlencode

import httpx
from sqlalchemy.orm import Session

from app.core.config import Settings
from app.core.crypto import TokenCipher
from app.core.errors import DependencyUnavailable, ValidationFailed
from app.models import Connection, User
from app.services.connections_service import ConnectionService
from app.services.connectors.base import ConnectorError, ConnectorUnavailable
from app.services.github_oauth import OAuthStateCodec

log = logging.getLogger(__name__)

TIMEOUT = 20.0


class ConnectorOAuth(ABC):
    """One provider's install flow. Never logs a code, a secret or a token."""

    provider: str

    def __init__(
        self,
        settings: Settings,
        cipher: TokenCipher,
        connections: ConnectionService,
        transport: httpx.AsyncBaseTransport | None = None,
    ) -> None:
        self._settings = settings
        self._connections = connections
        self._transport = transport
        self.state_codec = OAuthStateCodec(cipher, purpose=f"{self.provider}-oauth-state")

    @property
    @abstractmethod
    def configured(self) -> bool:
        """True when this deployment has the provider's OAuth app credentials."""

    @property
    @abstractmethod
    def redirect_uri(self) -> str: ...

    @abstractmethod
    def _authorize_base(self, state: str) -> str: ...

    @abstractmethod
    async def _exchange(self, code: str, params: dict[str, str]) -> tuple[dict[str, str], str]:
        """Swap the code for credentials. Returns (credentials, external account id)."""

    def authorize_url(self, user: User, *, return_to: str | None = None) -> str:
        if not self.configured:
            raise DependencyUnavailable(
                f"{self.provider.title()} is not set up on this KIO server yet.",
                details={"dependency": f"{self.provider}_oauth"},
            )
        return self._authorize_base(self.state_codec.create(user.id, return_to=return_to))

    async def complete(
        self, db: Session, *, state: str, code: str, params: dict[str, str]
    ) -> Connection:
        """Finish the flow for the user the signed state names. Raises KIOError."""
        user_id = self.state_codec.parse(state)  # UnauthorizedError if forged or expired
        user = db.get(User, user_id)
        if user is None:
            raise ValidationFailed("That KIO account no longer exists.")
        credentials, account_id = await self._exchange(code, params)
        try:
            return await self._connections.store_oauth(
                db, user, self.provider, credentials, account_id=account_id
            )
        except ConnectorUnavailable as exc:
            raise DependencyUnavailable(str(exc)) from exc
        except ConnectorError as exc:
            raise ValidationFailed(str(exc)) from exc

    async def _post_form(self, url: str, form: dict[str, str]) -> dict[str, Any]:
        try:
            async with httpx.AsyncClient(timeout=TIMEOUT, transport=self._transport) as client:
                res = await client.post(url, data=form)
        except httpx.HTTPError as exc:
            log.warning("%s oauth exchange unreachable: %s", self.provider, type(exc).__name__)
            raise DependencyUnavailable(f"Could not reach {self.provider.title()}.") from exc
        if res.status_code >= 500:
            raise DependencyUnavailable(f"{self.provider.title()} is unavailable right now.")
        try:
            data: dict[str, Any] = res.json()
        except ValueError as exc:
            name = self.provider.title()
            raise DependencyUnavailable(f"{name} sent an unreadable reply.") from exc
        if res.status_code >= 400:
            # The body can name the problem ("invalid_code"); it never carries a secret.
            reason = str(data.get("error") or data.get("error_description") or res.status_code)
            log.info("%s oauth exchange refused: %s", self.provider, reason)
            raise ValidationFailed(
                f"{self.provider.title()} did not accept the authorization. Start again."
            )
        return data


class SlackOAuth(ConnectorOAuth):
    """Slack OAuth v2: https://docs.slack.dev/authentication/installing-with-oauth"""

    provider = "slack"
    AUTHORIZE = "https://slack.com/oauth/v2/authorize"
    ACCESS = "https://slack.com/api/oauth.v2.access"

    @property
    def configured(self) -> bool:
        s = self._settings
        return bool(s.slack_client_id and s.slack_client_secret and s.slack_redirect_uri)

    @property
    def redirect_uri(self) -> str:
        return self._settings.slack_redirect_uri

    def _authorize_base(self, state: str) -> str:
        params = {
            "client_id": self._settings.slack_client_id,
            "scope": self._settings.slack_oauth_scopes,
            "redirect_uri": self._settings.slack_redirect_uri,
            "state": state,
        }
        return f"{self.AUTHORIZE}?{urlencode(params)}"

    async def _exchange(self, code: str, params: dict[str, str]) -> tuple[dict[str, str], str]:
        data = await self._post_form(
            self.ACCESS,
            {
                "client_id": self._settings.slack_client_id,
                "client_secret": self._settings.slack_client_secret,
                "code": code,
                # Must equal the one sent to /authorize, or Slack refuses the exchange.
                "redirect_uri": self._settings.slack_redirect_uri,
            },
        )
        # Slack answers 200 with ok:false for a bad code, a mismatched redirect, etc.
        if not data.get("ok"):
            log.info("slack oauth exchange refused: %s", data.get("error"))
            raise ValidationFailed("Slack did not accept the authorization. Start again.")
        token = str(data.get("access_token") or "")
        if not token.startswith("xoxb-"):
            raise ValidationFailed("Slack did not return a bot token. Check the app's bot scopes.")
        team = data.get("team") or {}
        credentials = {
            "mode": "oauth",
            "bot_token": token,
            "team_id": str(team.get("id") or ""),
            "team_name": str(team.get("name") or ""),
            "bot_user_id": str(data.get("bot_user_id") or ""),
            "scope": str(data.get("scope") or ""),
        }
        return credentials, credentials["team_id"]


class VercelOAuth(ConnectorOAuth):
    """Vercel "external installation" flow.

    https://vercel.com/docs/integrations/create-integration/submit-integration (Redirect URL)
    https://vercel.com/docs/integrations/create-integration/vercel-api-integrations
    """

    provider = "vercel"
    INSTALL = "https://vercel.com/integrations/{slug}/new"
    ACCESS = "https://api.vercel.com/v2/oauth/access_token"

    @property
    def configured(self) -> bool:
        s = self._settings
        return bool(
            s.vercel_client_id
            and s.vercel_client_secret
            and s.vercel_redirect_uri
            and s.vercel_integration_slug
        )

    @property
    def redirect_uri(self) -> str:
        return self._settings.vercel_redirect_uri

    def _authorize_base(self, state: str) -> str:
        # Vercel passes `state` back to the Redirect URL untouched - that is the CSRF guard.
        base = self.INSTALL.format(slug=self._settings.vercel_integration_slug)
        return f"{base}?{urlencode({'state': state})}"

    async def _exchange(self, code: str, params: dict[str, str]) -> tuple[dict[str, str], str]:
        data = await self._post_form(
            self.ACCESS,
            {
                "client_id": self._settings.vercel_client_id,
                "client_secret": self._settings.vercel_client_secret,
                "code": code,
                "redirect_uri": self._settings.vercel_redirect_uri,
            },
        )
        token = str(data.get("access_token") or "")
        if not token:
            raise ValidationFailed("Vercel did not return an access token. Start again.")
        # The exchange's own team_id is authoritative; the query parameter is a fallback.
        team_id = str(data.get("team_id") or params.get("teamId") or "")
        credentials = {
            "mode": "oauth",
            "token": token,
            "team_id": team_id,
            "configuration_id": str(
                data.get("installation_id") or params.get("configurationId") or ""
            ),
            "user_id": str(data.get("user_id") or ""),
        }
        return credentials, team_id or credentials["user_id"]
