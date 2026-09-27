"""Typed application errors -> consistent JSON error envelope (SRS 5)."""

from __future__ import annotations

from typing import Any


class KIOError(Exception):
    status_code = 500
    code = "internal_error"

    def __init__(self, message: str, *, details: dict[str, Any] | None = None) -> None:
        super().__init__(message)
        self.message = message
        self.details = details or {}

    def to_payload(self) -> dict[str, Any]:
        body: dict[str, Any] = {"code": self.code, "message": self.message}
        if self.details:
            body["details"] = self.details
        return {"error": body}


class UnauthorizedError(KIOError):
    status_code = 401
    code = "unauthorized"


class ForbiddenError(KIOError):
    status_code = 403
    code = "forbidden"


class NotFoundError(KIOError):
    status_code = 404
    code = "not_found"


class ConflictError(KIOError):
    status_code = 409
    code = "conflict"


class ValidationFailed(KIOError):
    status_code = 422
    code = "validation_failed"


class DependencyUnavailable(KIOError):
    """Graceful degraded state: an upstream (Neon, GitHub, LLM) is down or the breaker is open."""

    status_code = 503
    code = "dependency_unavailable"


class GitHubNotConnected(KIOError):
    status_code = 409
    code = "github_not_connected"


class ReconnectRequired(KIOError):
    """A connected tool revoked or expired KIO's access. Only the user reconnecting fixes it."""

    status_code = 409
    code = "reconnect_required"


class GitHubRateLimited(KIOError):
    status_code = 429
    code = "github_rate_limited"


class RateLimited(KIOError):
    """One of KIO's own free-tier ceilings, not an upstream provider's (NFR-10)."""

    status_code = 429
    code = "rate_limited"
