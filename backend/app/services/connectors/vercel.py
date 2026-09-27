"""Vercel connector: what actually shipped, alongside what KIO reviewed (Design §8.2).

Read-only by construction. This adapter calls three GET endpoints and nothing else - it
cannot deploy, redeploy, roll back, or change a project. The token still grants those
things, which is why the connect screen says to use a read-scoped token where the plan
allows one, and why the credential is encrypted at rest like every other.

The point is the join: a deployment carries the commit it shipped, and KIO's findings carry
the commit they were found on. The weekly report can therefore say "three production
deploys, one failed" next to "five findings this week" instead of leaving the two
unconnected.
"""

from __future__ import annotations

import logging
from collections.abc import Awaitable, Callable
from datetime import UTC, datetime
from typing import Any, TypeVar

import httpx

from app.core.resilience import RetryPolicy, breakers, retry_async
from app.services.connectors.base import (
    ConnectorError,
    ConnectorUnavailable,
    Deployment,
    PullingConnector,
)

log = logging.getLogger(__name__)

API = "https://api.vercel.com"
TIMEOUT = 20.0
MAX_DEPLOYMENTS = 100

T = TypeVar("T")


def _ms_to_dt(value: Any) -> datetime | None:
    if not isinstance(value, (int, float)):
        return None
    return datetime.fromtimestamp(value / 1000, tz=UTC).replace(tzinfo=None)


class VercelConnector(PullingConnector):
    provider = "vercel"

    def __init__(self, transport: httpx.AsyncBaseTransport | None = None) -> None:
        self._transport = transport
        self._breaker = breakers.get("vercel", failure_threshold=4, recovery_timeout=60.0)
        self._retry = RetryPolicy(attempts=3, base_delay=0.5, max_delay=4.0)

    # ---------------------------------------------------------------- transport
    async def _get(self, token: str, path: str, params: dict[str, Any] | None = None) -> Any:
        async def once() -> Any:
            async with httpx.AsyncClient(timeout=TIMEOUT, transport=self._transport) as client:
                res = await client.get(
                    f"{API}{path}",
                    headers={"Authorization": f"Bearer {token}"},
                    params=params or {},
                )
            if res.status_code in (401, 403):
                raise ConnectorError(
                    "Vercel rejected that token. Create a new one at "
                    "vercel.com/account/tokens and reconnect."
                )
            if res.status_code == 404:
                raise ConnectorError("Vercel has no such project for this account.")
            if res.status_code == 429:
                raise ConnectorUnavailable("Vercel is rate limiting KIO.")
            if res.status_code >= 500:
                raise ConnectorUnavailable("Vercel is unavailable right now.")
            if res.status_code >= 400:
                raise ConnectorError(f"Vercel refused the request ({res.status_code}).")
            return res.json()

        return await self._call(once)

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
        wanted = (credentials.get("project") or "").strip()
        if not token:
            raise ConnectorError("Paste a Vercel token.")
        if not wanted:
            raise ConnectorError("Enter the Vercel project KIO should follow.")

        team_id = (credentials.get("team_id") or "").strip()
        params: dict[str, Any] = {"limit": 100}
        if team_id:
            params["teamId"] = team_id
        data = await self._get(token, "/v9/projects", params)
        projects = data.get("projects") or []
        match = next(
            (p for p in projects if p.get("name") == wanted or p.get("id") == wanted), None
        )
        if match is None:
            names = ", ".join(sorted(p.get("name", "?") for p in projects)[:8])
            raise ConnectorError(
                f"This token cannot see a project called '{wanted}'."
                + (f" It can see: {names}." if names else "")
            )
        # Store the id: a project can be renamed, an id cannot.
        credentials["project_id"] = str(match["id"])
        credentials["project"] = str(match.get("name") or wanted)
        return f"vercel · {credentials['project']}"

    async def sync(
        self, credentials: dict[str, str], *, since: datetime, until: datetime
    ) -> list[Deployment]:
        token = credentials.get("token", "")
        project_id = credentials.get("project_id") or credentials.get("project", "")
        params: dict[str, Any] = {
            "projectId": project_id,
            "limit": MAX_DEPLOYMENTS,
            # Vercel takes milliseconds; asking it to filter costs nothing and keeps the
            # response small enough that one page is always enough for a week.
            "since": int(since.replace(tzinfo=UTC).timestamp() * 1000),
            "until": int(until.replace(tzinfo=UTC).timestamp() * 1000),
        }
        if credentials.get("team_id"):
            params["teamId"] = credentials["team_id"]
        data = await self._get(token, "/v6/deployments", params)

        out: list[Deployment] = []
        for d in data.get("deployments") or []:
            created = _ms_to_dt(d.get("created") or d.get("createdAt"))
            if created is None:
                continue
            meta = d.get("meta") or {}
            out.append(
                Deployment(
                    id=str(d.get("uid") or ""),
                    project=str(d.get("name") or credentials.get("project", "")),
                    state=str(d.get("state") or d.get("readyState") or "UNKNOWN"),
                    environment=str(d.get("target") or "preview"),
                    created_at=created,
                    ready_at=_ms_to_dt(d.get("ready")),
                    url=(f"https://{d['url']}" if d.get("url") else None),
                    inspector_url=d.get("inspectorUrl"),
                    commit_sha=meta.get("githubCommitSha"),
                    commit_ref=meta.get("githubCommitRef"),
                    commit_message=(meta.get("githubCommitMessage") or "").split("\n")[0] or None,
                )
            )
        return out
