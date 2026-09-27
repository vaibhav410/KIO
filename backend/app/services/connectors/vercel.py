"""Vercel connector: what actually shipped, alongside what KIO reviewed (Design §8.2).

Read-only by construction. Every call this adapter makes against a customer's account is a
GET: the user, their projects, their deployments. The single exception is DELETE on KIO's
*own* integration configuration when the user presses Disconnect - removing KIO, never
touching their projects. There is no code path that deploys, redeploys, rolls back, or
changes project settings or environment variables (ADR-0014, ADR-0015).

Two credential shapes, and only the first is offered to customers:

* **oauth** - the Connect button (Vercel's "external installation" flow). Holds the access
  token, the team it was installed on (if any) and the configuration id; the project is
  picked afterwards from a list and stored on the connection row by id.
* **manual** - a pasted token plus a project name, kept for development and for connections
  made before OAuth existed.

The point is the join: a deployment carries the commit it shipped, and a pull request
carries its head commit. Equal SHAs are the only thing KIO treats as "this deployment is
that PR" - never a branch name, never a guess by time.
"""

from __future__ import annotations

import logging
from collections.abc import Awaitable, Callable
from datetime import UTC, datetime
from typing import Any, TypeVar

import httpx

from app.core.resilience import RetryPolicy, breakers, retry_async
from app.services.connectors.base import (
    ConnectorAuthError,
    ConnectorError,
    ConnectorUnavailable,
    Deployment,
    PullingConnector,
    Resource,
)

log = logging.getLogger(__name__)

API = "https://api.vercel.com"
TIMEOUT = 20.0
MAX_DEPLOYMENTS = 100
DEPLOYMENTS = "/v7/deployments"
# Log lines kept for analysis. Vercel's own build failure is almost always in the last
# handful of stderr lines; keeping more only spends more of the LLM's token budget.
MAX_LOG_LINES = 60

T = TypeVar("T")


def _ms_to_dt(value: Any) -> datetime | None:
    if not isinstance(value, (int, float)):
        return None
    return datetime.fromtimestamp(value / 1000, tz=UTC).replace(tzinfo=None)


def _to_deployment(d: dict[str, Any], project: str) -> Deployment | None:
    created = _ms_to_dt(d.get("created") or d.get("createdAt"))
    if created is None:
        return None
    meta = d.get("meta") or {}
    # The list endpoint (/v7/deployments) carries errorCode/errorMessage on each item, the
    # same fields the single-deployment endpoint returns - confirmed against this account's
    # own failed deployments. errorStep and errorLink are only on the single-deployment
    # response, so they stay None here and are filled in by fetch_detail().
    return Deployment(
        id=str(d.get("uid") or d.get("id") or ""),
        project=str(d.get("name") or project),
        state=str(d.get("state") or d.get("readyState") or "UNKNOWN"),
        environment=str(d.get("target") or "preview"),
        created_at=created,
        ready_at=_ms_to_dt(d.get("ready")),
        url=(f"https://{d['url']}" if d.get("url") else None),
        inspector_url=d.get("inspectorUrl"),
        commit_sha=meta.get("githubCommitSha"),
        commit_ref=meta.get("githubCommitRef"),
        commit_message=(meta.get("githubCommitMessage") or "").split("\n")[0] or None,
        error_code=d.get("errorCode"),
        error_message=d.get("errorMessage"),
        error_step=d.get("errorStep"),
        error_link=d.get("errorLink"),
        framework=(d.get("projectSettings") or {}).get("framework"),
    )


class VercelConnector(PullingConnector):
    provider = "vercel"

    def __init__(self, transport: httpx.AsyncBaseTransport | None = None) -> None:
        self._transport = transport
        self._breaker = breakers.get("vercel", failure_threshold=4, recovery_timeout=60.0)
        self._retry = RetryPolicy(attempts=3, base_delay=0.5, max_delay=4.0)

    # ---------------------------------------------------------------- transport
    @staticmethod
    def _scope(credentials: dict[str, str], params: dict[str, Any] | None = None) -> dict[str, Any]:
        """An installation on a team must name the team on every call, or Vercel answers 403."""
        out = dict(params or {})
        if credentials.get("team_id"):
            out["teamId"] = credentials["team_id"]
        return out

    async def _request(
        self, method: str, token: str, path: str, params: dict[str, Any] | None = None
    ) -> Any:
        async def once() -> Any:
            async with httpx.AsyncClient(timeout=TIMEOUT, transport=self._transport) as client:
                res = await client.request(
                    method,
                    f"{API}{path}",
                    headers={"Authorization": f"Bearer {token}"},
                    params=params or {},
                )
            if res.status_code in (401, 403):
                raise ConnectorAuthError(
                    "Vercel rejected KIO's access token - it was revoked or has expired. "
                    "Reconnect Vercel."
                )
            if res.status_code == 404:
                raise ConnectorError("Vercel has no such project for this account.")
            if res.status_code == 429:
                raise ConnectorUnavailable("Vercel is rate limiting KIO.")
            if res.status_code >= 500:
                raise ConnectorUnavailable("Vercel is unavailable right now.")
            if res.status_code >= 400:
                raise ConnectorError(f"Vercel refused the request ({res.status_code}).")
            return res.json() if res.content else {}

        return await self._call(once)

    async def _get(self, token: str, path: str, params: dict[str, Any] | None = None) -> Any:
        return await self._request("GET", token, path, params)

    async def _call(self, fn: Callable[[], Awaitable[T]]) -> T:
        try:
            return await retry_async(
                fn,
                policy=self._retry,
                retry_on=(ConnectorUnavailable, httpx.HTTPError),
                breaker=self._breaker,
            )
        except ConnectorError:
            raise
        except httpx.HTTPError as exc:
            log.warning("vercel request failed: %s", type(exc).__name__)
            raise ConnectorUnavailable("Could not reach Vercel.") from exc

    # ---------------------------------------------------------------- interface
    async def verify(self, credentials: dict[str, str]) -> str:
        token = credentials.get("token", "")
        if not token:
            raise ConnectorError("Paste a Vercel token.")

        if credentials.get("mode") == "oauth":
            # Just installed. What KIO cannot work without is listing projects, so that is the
            # check; it fails with a clear message if the integration lacks Projects: Read.
            try:
                await self.list_projects(credentials)
            except ConnectorAuthError as exc:
                raise ConnectorError(
                    "Vercel did not let KIO read your projects. Check that the KIO integration "
                    "has Read access to Projects and Deployments, then connect again."
                ) from exc
            return await self._account_name(credentials)

        wanted = (credentials.get("project") or "").strip()
        if not wanted:
            raise ConnectorError("Enter the Vercel project KIO should follow.")
        projects = await self.list_projects(credentials)
        match = next((p for p in projects if wanted in (p.name, p.id)), None)
        if match is None:
            names = ", ".join(sorted(p.name for p in projects)[:8])
            raise ConnectorError(
                f"This token cannot see a project called '{wanted}'."
                + (f" It can see: {names}." if names else "")
            )
        # Store the id: a project can be renamed, an id cannot.
        credentials["project_id"] = match.id
        credentials["project"] = match.name
        return f"vercel · {match.name}"

    async def _account_name(self, credentials: dict[str, str]) -> str:
        """Whose account this is, for display only. Best effort: an integration without the
        Teams or User read scope still connects - it is just labelled generically."""
        token = credentials.get("token", "")
        try:
            if credentials.get("team_id"):
                team = await self._get(token, f"/v2/teams/{credentials['team_id']}")
                return str(team.get("name") or team.get("slug") or "Vercel team")
            user = (await self._get(token, "/v2/user")).get("user") or {}
            return str(user.get("username") or user.get("name") or "Vercel account")
        except ConnectorError as exc:
            log.info("vercel account name unavailable: %s", type(exc).__name__)
            return "Vercel team" if credentials.get("team_id") else "Vercel account"

    async def list_projects(self, credentials: dict[str, str]) -> list[Resource]:
        data = await self._get(
            credentials.get("token", ""), "/v9/projects", self._scope(credentials, {"limit": 100})
        )
        return sorted(
            (
                Resource(
                    id=str(p["id"]), name=str(p.get("name") or p["id"]), detail=p.get("framework")
                )
                for p in data.get("projects") or []
            ),
            key=lambda r: r.name.lower(),
        )

    async def _deployments(
        self, credentials: dict[str, str], params: dict[str, Any]
    ) -> list[Deployment]:
        project_id = credentials.get("project_id") or credentials.get("project", "")
        if not project_id:
            raise ConnectorError("Pick the Vercel project KIO should follow.")
        data = await self._get(
            credentials.get("token", ""),
            DEPLOYMENTS,
            self._scope(credentials, {"projectId": project_id, **params}),
        )
        found = (
            _to_deployment(d, credentials.get("project", "")) for d in data.get("deployments") or []
        )
        return [d for d in found if d is not None]

    async def sync(
        self, credentials: dict[str, str], *, since: datetime, until: datetime
    ) -> list[Deployment]:
        return await self._deployments(
            credentials,
            {
                "limit": MAX_DEPLOYMENTS,
                # Vercel takes milliseconds; asking it to filter keeps one page enough.
                "since": int(since.replace(tzinfo=UTC).timestamp() * 1000),
                "until": int(until.replace(tzinfo=UTC).timestamp() * 1000),
            },
        )

    async def latest(
        self, credentials: dict[str, str]
    ) -> tuple[Deployment | None, Deployment | None]:
        """(current production deployment, most recent deployment of any kind)."""
        production = await self._deployments(credentials, {"limit": 1, "target": "production"})
        latest = await self._deployments(credentials, {"limit": 1})
        return (production[0] if production else None, latest[0] if latest else None)

    async def for_commit(self, credentials: dict[str, str], sha: str) -> Deployment | None:
        """The deployment built from exactly this commit, or None.

        Vercel's `sha` filter narrows the request; the equality check below is what KIO
        actually trusts, so a looser match on Vercel's side can never become a claim here.
        A production deployment wins over a preview of the same commit.
        """
        wanted = sha.strip().lower()
        if len(wanted) < 7:
            return None
        found = await self._deployments(credentials, {"sha": wanted, "limit": 20})
        exact = [d for d in found if (d.commit_sha or "").lower() == wanted]
        if not exact:
            return None
        exact.sort(key=lambda d: (d.environment != "production", -d.created_at.timestamp()))
        return exact[0]

    async def fetch_detail(self, credentials: dict[str, str], deployment_id: str) -> Deployment:
        """One deployment by id, with the fields only the single-deployment endpoint carries:
        errorStep (which build phase failed) and errorLink (Vercel's own docs for the error).

        Raises ConnectorError if the id does not exist or is not visible to this token -
        that is Vercel's own access control on the request, not a check KIO adds.
        """
        token = credentials.get("token", "")
        d = await self._get(token, f"/v13/deployments/{deployment_id}", self._scope(credentials))
        out = _to_deployment(d, credentials.get("project", ""))
        if out is None:
            raise ConnectorError("Vercel returned an incomplete deployment record.")
        return out

    async def build_logs(self, credentials: dict[str, str], deployment_id: str) -> list[str]:
        """The tail of stderr/stdout/fatal build output, oldest first.

        Never raises: a deployment failure must still be shown to the user when Vercel
        cannot supply its logs (expired retention, a preview without build output, etc).
        """
        token = credentials.get("token", "")
        try:
            data = await self._get(
                token,
                f"/v3/deployments/{deployment_id}/events",
                self._scope(credentials, {"direction": "forward", "limit": -1, "builds": 1}),
            )
        except ConnectorError as exc:
            log.info("vercel build logs unavailable: %s", type(exc).__name__)
            return []
        if not isinstance(data, list):
            return []
        lines: list[str] = []
        for event in data:
            if not isinstance(event, dict):
                continue
            if event.get("type") not in ("stdout", "stderr", "fatal", "command"):
                continue
            payload = event.get("payload") if isinstance(event.get("payload"), dict) else event
            text = str((payload or {}).get("text") or "").rstrip()
            if text:
                lines.append(text)
        return lines[-MAX_LOG_LINES:]

    async def revoke(self, credentials: dict[str, str]) -> None:
        """Remove KIO's own installation on disconnect. Best effort, and never a user project."""
        config_id = credentials.get("configuration_id")
        if credentials.get("mode") != "oauth" or not config_id:
            return  # a pasted token is the user's own; KIO does not delete it
        try:
            await self._request(
                "DELETE",
                credentials.get("token", ""),
                f"/v1/integrations/configuration/{config_id}",
                self._scope(credentials),
            )
        except ConnectorError as exc:
            log.info("vercel uninstall skipped: %s", type(exc).__name__)
