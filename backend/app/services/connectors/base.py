"""The connector seam (Design §8.1).

A connector is an isolated adapter behind one small interface, so no third-party tool can
reach into the core. v1.0 shipped GitHub-only; Slack is the first connector to use this.

Every connector can ``verify``: prove its credentials work and return a short, non-secret
label for the UI ("#kio-reports", "kio"). After that they split by direction, because a tool
that KIO talks *to* and a tool KIO reads *from* have nothing else in common:

* ``NotifyingConnector.notify`` pushes KIO output out - Slack.
* ``PullingConnector.sync`` pulls normalised entities in - Vercel, and Jira and Sentry later.

Nothing implements an empty method it does not need.

The approval rule from Design §8.2 applies here permanently: a connector never gains write
access to a customer system without the same explicit approval that governs GitHub. Slack
only ever posts KIO's own output into a channel the user picked.
"""

from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass
from datetime import datetime


class ConnectorError(RuntimeError):
    """A connector could not do what was asked, with a message safe to show the user.

    Permanent by default: a bad token or a missing channel will not fix itself, so retrying
    only wastes the tool's rate limit. Anything worth retrying raises ConnectorUnavailable.
    """


class ConnectorUnavailable(ConnectorError):
    """The tool is reachable but not answering right now - retry is worth it."""


class ConnectorAuthError(ConnectorError):
    """The credential itself is dead - revoked, expired, or the app was uninstalled.

    Neither a retry nor a wait fixes this; only the user reconnecting does. The service marks
    the connection `reauth_required` so the UI can say exactly that instead of "failed".
    """


@dataclass(frozen=True)
class Resource:
    """Something the user picks after authorising: a Slack channel, a Vercel project."""

    id: str
    name: str
    detail: str | None = None


@dataclass(frozen=True)
class Notification:
    """What KIO wants to say. Adapters decide how their tool renders it.

    `text` must stand on its own: it is what a phone notification shows, and what a tool
    without rich formatting falls back to.
    """

    title: str
    text: str
    url: str | None = None
    context: str | None = None


@dataclass(frozen=True)
class Deployment:
    """One deployment, in KIO's words rather than any one platform's.

    `commit_sha` is what ties a deployment back to a review: it is how "this finding shipped
    in that deploy" becomes answerable later.
    """

    id: str
    project: str
    state: str  # READY | ERROR | BUILDING | CANCELED | QUEUED
    environment: str  # production | preview
    created_at: datetime
    ready_at: datetime | None
    url: str | None
    inspector_url: str | None
    commit_sha: str | None
    commit_ref: str | None
    commit_message: str | None
    # Populated only by fetch_detail(): Vercel's own diagnosis of a build failure. None on a
    # deployment fetched from a list, and None on a deployment that did not fail.
    error_code: str | None = None
    error_message: str | None = None
    error_step: str | None = None
    error_link: str | None = None
    framework: str | None = None

    @property
    def succeeded(self) -> bool:
        return self.state == "READY"

    @property
    def build_seconds(self) -> float | None:
        if self.ready_at is None:
            return None
        return (self.ready_at - self.created_at).total_seconds()


class Connector(ABC):
    """One adapter per tool. Credentials arrive decrypted and must never be logged."""

    provider: str

    @abstractmethod
    async def verify(self, credentials: dict[str, str]) -> str:
        """Check the credentials and return a short label for the UI. Raise ConnectorError."""


class NotifyingConnector(Connector):
    """A tool KIO sends its own output to."""

    @abstractmethod
    async def notify(self, credentials: dict[str, str], note: Notification) -> None:
        """Deliver one notification. Raise ConnectorError."""


class PullingConnector(Connector):
    """A tool KIO reads from, to enrich what it already produces."""

    @abstractmethod
    async def sync(
        self, credentials: dict[str, str], *, since: datetime, until: datetime
    ) -> list[Deployment]:
        """Return what happened in the window. Raise ConnectorError."""
