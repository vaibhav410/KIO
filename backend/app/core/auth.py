"""Clerk session verification (FR-A1).

Clerk is the login/session provider. The backend never issues its own sessions; it verifies
Clerk-signed RS256 JWTs against the tenant JWKS. GitHub OAuth is a separate, repo-only flow.
"""

from __future__ import annotations

import logging
from typing import Protocol

import jwt
from jwt import PyJWKClient, PyJWKClientError
from pydantic import BaseModel

from app.core.errors import DependencyUnavailable, UnauthorizedError

log = logging.getLogger(__name__)


class SessionClaims(BaseModel):
    sub: str  # Clerk user id
    sid: str | None = None
    azp: str | None = None
    exp: int
    iat: int | None = None


class TokenVerifier(Protocol):
    def verify(self, token: str) -> SessionClaims: ...


class ClerkTokenVerifier:
    def __init__(
        self,
        *,
        issuer: str,
        jwks_url: str,
        authorized_parties: tuple[str, ...] = (),
        leeway_seconds: int = 10,
    ) -> None:
        if not issuer or not jwks_url:
            raise ValueError("CLERK_ISSUER must be configured")
        self.issuer = issuer
        self.authorized_parties = authorized_parties
        self.leeway = leeway_seconds
        self._jwks = PyJWKClient(jwks_url, cache_keys=True, lifespan=3600, timeout=10)

    def verify(self, token: str) -> SessionClaims:
        try:
            signing_key = self._jwks.get_signing_key_from_jwt(token)
        except PyJWKClientError as exc:
            log.error("clerk jwks unavailable: %s", type(exc).__name__)
            raise DependencyUnavailable(
                "authentication service unavailable", details={"dependency": "clerk"}
            ) from exc
        except jwt.PyJWTError as exc:
            raise UnauthorizedError("invalid session token") from exc

        try:
            payload = jwt.decode(
                token,
                signing_key.key,
                algorithms=["RS256"],
                issuer=self.issuer,
                leeway=self.leeway,
                options={"verify_aud": False, "require": ["sub", "exp", "iat"]},
            )
        except jwt.PyJWTError as exc:
            raise UnauthorizedError("invalid or expired session token") from exc

        claims = SessionClaims.model_validate(payload)
        if self.authorized_parties and claims.azp and claims.azp not in self.authorized_parties:
            raise UnauthorizedError("session token issued for another origin")
        return claims


class UnconfiguredVerifier:
    """Used when CLERK_ISSUER is missing so the app boots but every auth call fails loudly."""

    def verify(self, token: str) -> SessionClaims:
        raise DependencyUnavailable(
            "authentication is not configured (CLERK_ISSUER)", details={"dependency": "clerk"}
        )
