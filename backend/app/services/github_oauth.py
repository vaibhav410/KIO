"""GitHub OAuth for *repository connection* (FR-A2/FR-A3). Not a login mechanism."""

from __future__ import annotations

import base64
import json
import logging
import secrets
import time
import uuid
from dataclasses import dataclass
from typing import Any
from urllib.parse import urlencode

import httpx
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.config import Settings
from app.core.crypto import TokenCipher
from app.core.errors import DependencyUnavailable, UnauthorizedError
from app.models import GitHubConnection, User
from app.services import audit
from app.services.github_client import GitHubClientFactory

log = logging.getLogger(__name__)

STATE_PURPOSE = "github-oauth-state"
STATE_TTL_SECONDS = 600


def _b64e(raw: bytes) -> str:
    return base64.urlsafe_b64encode(raw).rstrip(b"=").decode("ascii")


def _b64d(text: str) -> bytes:
    return base64.urlsafe_b64decode(text + "=" * (-len(text) % 4))


class OAuthStateCodec:
    """Signed, expiring state: binds an OAuth callback to the KIO user who started it.

    `purpose` is part of the signature, so a state minted for one provider's callback is
    rejected by every other provider's - a Slack state cannot be replayed at Vercel.
    """

    def __init__(
        self,
        cipher: TokenCipher,
        ttl_seconds: int = STATE_TTL_SECONDS,
        *,
        purpose: str = STATE_PURPOSE,
    ) -> None:
        self._cipher = cipher
        self._ttl = ttl_seconds
        self._purpose = purpose

    def create(
        self, user_id: uuid.UUID, now: float | None = None, *, return_to: str | None = None
    ) -> str:
        """Sign the user id, and the origin the flow started from.

        Carrying the origin is what lets a phone finish the connection: the callback would
        otherwise always send the browser back to the configured frontend URL, which on a
        phone means the phone itself. It is signed, so it cannot be tampered with, and the
        caller still validates it against the allow-list before redirecting.
        """
        payload = json.dumps(
            {
                "uid": str(user_id),
                "n": secrets.token_urlsafe(12),
                "exp": int((now or time.time()) + self._ttl),
                **({"rt": return_to} if return_to else {}),
            },
            separators=(",", ":"),
        ).encode()
        return f"{_b64e(payload)}.{self._cipher.sign(self._purpose, payload)}"

    def _decode(self, state: str, now: float | None = None) -> dict[str, Any]:
        try:
            encoded, signature = state.split(".", 1)
            payload = _b64d(encoded)
        except (ValueError, TypeError) as exc:
            raise UnauthorizedError("malformed OAuth state") from exc
        if not self._cipher.verify_signature(self._purpose, payload, signature):
            raise UnauthorizedError("OAuth state signature mismatch")
        data: dict[str, Any] = json.loads(payload)
        if int(data.get("exp", 0)) < int(now or time.time()):
            raise UnauthorizedError("OAuth state expired - start the connection again")
        return data

    def parse(self, state: str, now: float | None = None) -> uuid.UUID:
        return uuid.UUID(self._decode(state, now)["uid"])

    def return_to(self, state: str, now: float | None = None) -> str | None:
        """The origin recorded at the start of the flow, if any. Never trusted on its own."""
        value = self._decode(state, now).get("rt")
        return str(value) if value else None


@dataclass(frozen=True)
class OAuthToken:
    access_token: str
    scope: str
    token_type: str


class GitHubOAuthService:
    def __init__(
        self,
        settings: Settings,
        cipher: TokenCipher,
        client_factory: GitHubClientFactory,
        transport: httpx.AsyncBaseTransport | None = None,
    ) -> None:
        self._settings = settings
        self._cipher = cipher
        self._factory = client_factory
        self._transport = transport
        self.state_codec = OAuthStateCodec(cipher)

    @property
    def configured(self) -> bool:
        return bool(self._settings.github_client_id and self._settings.github_client_secret)

    def authorize_url(self, user: User, *, return_to: str | None = None) -> str:
        if not self.configured:
            raise DependencyUnavailable(
                "GitHub OAuth app is not configured", details={"dependency": "github_oauth"}
            )
        params = {
            "client_id": self._settings.github_client_id,
            "redirect_uri": self._settings.github_redirect_uri,
            "scope": self._settings.github_oauth_scopes,
            "state": self.state_codec.create(user.id, return_to=return_to),
            "allow_signup": "false",
        }
        return f"{self._settings.github_oauth_base_url}/login/oauth/authorize?{urlencode(params)}"

    async def exchange_code(self, code: str) -> OAuthToken:
        url = f"{self._settings.github_oauth_base_url}/login/oauth/access_token"
        try:
            async with httpx.AsyncClient(transport=self._transport, timeout=15.0) as client:
                response = await client.post(
                    url,
                    data={
                        "client_id": self._settings.github_client_id,
                        "client_secret": self._settings.github_client_secret,
                        "code": code,
                        "redirect_uri": self._settings.github_redirect_uri,
                    },
                    headers={"Accept": "application/json"},
                )
        except httpx.HTTPError as exc:
            raise DependencyUnavailable(
                "GitHub OAuth exchange failed", details={"dependency": "github_oauth"}
            ) from exc
        if response.status_code >= 500:
            raise DependencyUnavailable(
                "GitHub OAuth exchange failed", details={"dependency": "github_oauth"}
            )
        data = response.json()
        if "error" in data or "access_token" not in data:
            raise UnauthorizedError(
                "GitHub did not accept the authorization code",
                details={"reason": str(data.get("error", "unknown"))},
            )
        return OAuthToken(
            access_token=str(data["access_token"]),
            scope=str(data.get("scope", "")),
            token_type=str(data.get("token_type", "bearer")),
        )

    async def complete(self, db: Session, *, state: str, code: str) -> GitHubConnection:
        user_id = self.state_codec.parse(state)
        user = db.get(User, user_id)
        if user is None:
            raise UnauthorizedError("unknown user for OAuth state")

        token = await self.exchange_code(code)
        gh_user = await self._factory.for_token(token.access_token).get_authenticated_user()

        connection = db.execute(
            select(GitHubConnection).where(GitHubConnection.user_id == user.id)
        ).scalar_one_or_none()
        if connection is None:
            connection = GitHubConnection(user_id=user.id, github_user_id=int(gh_user["id"]))
            db.add(connection)
        connection.github_user_id = int(gh_user["id"])
        connection.github_login = str(gh_user["login"])
        connection.avatar_url = gh_user.get("avatar_url")
        connection.scopes = token.scope
        connection.token_encrypted = self._cipher.encrypt(token.access_token)  # FR-A2
        audit.record(
            db,
            action="github.connected",
            actor_user_id=user.id,
            target_type="github_connection",
            target_id=str(gh_user["id"]),
            metadata={"login": gh_user["login"], "scopes": token.scope},
        )
        db.commit()
        db.refresh(connection)
        log.info("github connected", extra={"user_id": str(user.id), "action": "github.connected"})
        return connection

    def disconnect(self, db: Session, user: User) -> bool:
        connection = db.execute(
            select(GitHubConnection).where(GitHubConnection.user_id == user.id)
        ).scalar_one_or_none()
        if connection is None:
            return False
        db.delete(connection)
        audit.record(
            db,
            action="github.disconnected",
            actor_user_id=user.id,
            target_type="github_connection",
            target_id=str(connection.github_user_id),
        )
        db.commit()
        return True
