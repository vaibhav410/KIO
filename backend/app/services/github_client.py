"""GitHub REST v3 client: ETag caching, rate-limit awareness, retry + circuit breaker.

Tokens are held in memory for the lifetime of one request only and never logged.
"""

from __future__ import annotations

import logging
from collections import OrderedDict
from datetime import UTC, datetime
from typing import Any

import httpx

from app.core.config import Settings
from app.core.errors import (
    DependencyUnavailable,
    GitHubNotConnected,
    GitHubRateLimited,
    NotFoundError,
)
from app.core.resilience import CircuitBreaker, CircuitOpenError, RetryPolicy, breakers, retry_async

log = logging.getLogger(__name__)

API_VERSION = "2022-11-28"


class _RetriableGitHubError(Exception):
    """Internal marker: 5xx or transport failure worth retrying."""


class ETagCache:
    """Small bounded in-memory ETag cache: 304 responses cost no rate-limit quota."""

    def __init__(self, max_entries: int = 512) -> None:
        self._entries: OrderedDict[str, tuple[str, Any]] = OrderedDict()
        self._max = max_entries

    def get(self, key: str) -> tuple[str, Any] | None:
        entry = self._entries.get(key)
        if entry is not None:
            self._entries.move_to_end(key)
        return entry

    def put(self, key: str, etag: str, body: Any) -> None:
        self._entries[key] = (etag, body)
        self._entries.move_to_end(key)
        while len(self._entries) > self._max:
            self._entries.popitem(last=False)


class GitHubClient:
    def __init__(
        self,
        token: str | None,
        *,
        base_url: str,
        breaker: CircuitBreaker,
        cache: ETagCache | None = None,
        transport: httpx.AsyncBaseTransport | None = None,
        timeout: float = 15.0,
    ) -> None:
        self._token = token
        self._base_url = base_url
        self._breaker = breaker
        self._cache = cache
        self._transport = transport
        self._timeout = timeout
        self._policy = RetryPolicy(attempts=3, base_delay=0.4, max_delay=3.0)
        self.rate_limit_remaining: int | None = None

    # ---- low-level -------------------------------------------------------------------

    def _headers(self) -> dict[str, str]:
        headers = {
            "Accept": "application/vnd.github+json",
            "X-GitHub-Api-Version": API_VERSION,
            "User-Agent": "KIO/0.1 (+https://github.com)",
        }
        if self._token:
            headers["Authorization"] = f"Bearer {self._token}"
        return headers

    async def _request_once(self, method: str, path: str, params: dict[str, Any] | None) -> Any:
        url = f"{self._base_url}{path}"
        ident = (self._token or "anon")[-6:]
        cache_key = f"{ident}:{url}:{sorted((params or {}).items())}"
        headers = self._headers()
        cached = self._cache.get(cache_key) if self._cache else None
        if cached:
            headers["If-None-Match"] = cached[0]

        try:
            async with httpx.AsyncClient(
                transport=self._transport, timeout=self._timeout
            ) as client:
                response = await client.request(method, url, params=params, headers=headers)
        except httpx.HTTPError as exc:
            raise _RetriableGitHubError(type(exc).__name__) from exc

        remaining = response.headers.get("X-RateLimit-Remaining")
        if remaining is not None and remaining.isdigit():
            self.rate_limit_remaining = int(remaining)

        if response.status_code == 304 and cached:
            return cached[1]
        if response.status_code in (401,):
            raise GitHubNotConnected("GitHub token is invalid or revoked - reconnect GitHub")
        if response.status_code in (403, 429) and remaining == "0":
            reset = response.headers.get("X-RateLimit-Reset")
            reset_at = (
                datetime.fromtimestamp(int(reset), tz=UTC).isoformat()
                if reset and reset.isdigit()
                else None
            )
            raise GitHubRateLimited("GitHub API rate limit reached", details={"reset_at": reset_at})
        if response.status_code == 404:
            raise NotFoundError("GitHub resource not found")
        if response.status_code >= 500:
            raise _RetriableGitHubError(f"github {response.status_code}")
        if response.status_code >= 400:
            raise DependencyUnavailable(
                f"GitHub returned {response.status_code}", details={"dependency": "github"}
            )

        body = response.json() if response.content else None
        etag = response.headers.get("ETag")
        if etag and self._cache is not None and method == "GET":
            self._cache.put(cache_key, etag, body)
        return body

    async def _request(self, method: str, path: str, params: dict[str, Any] | None = None) -> Any:
        try:
            return await retry_async(
                lambda: self._request_once(method, path, params),
                policy=self._policy,
                retry_on=(_RetriableGitHubError,),
                breaker=self._breaker,
            )
        except CircuitOpenError as exc:
            raise DependencyUnavailable(
                "GitHub temporarily unavailable",
                details={"dependency": "github", "retry_after_seconds": round(exc.retry_after, 1)},
            ) from exc
        except _RetriableGitHubError as exc:
            raise DependencyUnavailable(
                "GitHub temporarily unavailable", details={"dependency": "github"}
            ) from exc

    async def _request_json(self, method: str, path: str, body: dict[str, Any]) -> Any:
        url = f"{self._base_url}{path}"
        try:
            async with httpx.AsyncClient(
                transport=self._transport, timeout=self._timeout
            ) as client:
                response = await client.request(method, url, json=body, headers=self._headers())
        except httpx.HTTPError as exc:
            raise DependencyUnavailable(
                "GitHub temporarily unavailable", details={"dependency": "github"}
            ) from exc
        if response.status_code == 401:
            raise GitHubNotConnected("GitHub token is invalid or revoked - reconnect GitHub")
        if response.status_code == 404:
            raise NotFoundError("GitHub resource not found")
        if response.status_code >= 400:
            raise DependencyUnavailable(
                f"GitHub returned {response.status_code}", details={"dependency": "github"}
            )
        return response.json() if response.content else None

    # ---- endpoints -------------------------------------------------------------------

    async def get_authenticated_user(self) -> dict[str, Any]:
        data = await self._request("GET", "/user")
        return dict(data)

    async def list_repos(self, *, page: int = 1, per_page: int = 100) -> list[dict[str, Any]]:
        data = await self._request(
            "GET",
            "/user/repos",
            {
                "per_page": min(max(per_page, 1), 100),
                "page": max(page, 1),
                "sort": "updated",
                "affiliation": "owner,collaborator,organization_member",
            },
        )
        return list(data or [])

    async def get_repo_by_id(self, repo_id: int) -> dict[str, Any]:
        data = await self._request("GET", f"/repositories/{int(repo_id)}")
        return dict(data)

    async def get_repo(self, full_name: str) -> dict[str, Any]:
        data = await self._request("GET", f"/repos/{full_name}")
        return dict(data)

    async def list_pulls(self, full_name: str, *, state: str = "open") -> list[dict[str, Any]]:
        data = await self._request(
            "GET", f"/repos/{full_name}/pulls", {"state": state, "per_page": 50, "sort": "updated"}
        )
        return [dict(p) for p in (data or [])]

    async def list_commits(
        self, full_name: str, *, sha: str | None = None, per_page: int = 20
    ) -> list[dict[str, Any]]:
        params: dict[str, Any] = {"per_page": min(max(per_page, 1), 100)}
        if sha:
            params["sha"] = sha
        data = await self._request("GET", f"/repos/{full_name}/commits", params)
        return [dict(c) for c in (data or [])]

    async def compare(self, full_name: str, base: str, head: str) -> dict[str, Any]:
        data = await self._request("GET", f"/repos/{full_name}/compare/{base}...{head}")
        return dict(data)

    async def search_issues(self, query: str, *, per_page: int = 50) -> list[dict[str, Any]]:
        """Search API (30 req/min budget). Used for `is:pr involves:<login>` discovery."""
        data = await self._request(
            "GET",
            "/search/issues",
            {"q": query, "per_page": per_page, "sort": "updated", "order": "desc"},
        )
        items = (data or {}).get("items") if isinstance(data, dict) else None
        return [dict(i) for i in (items or [])]

    # ---- writes (ADR-0006): each one happens only after an explicit per-action approval ----

    async def resolve_commit(self, full_name: str, ref: str) -> dict[str, str]:
        """Resolve a branch, tag or SHA to `{sha, tree_sha}`.

        Uses the REST commits endpoint, not the Git Data one: `git/commits/{sha}` accepts
        only a 40-character SHA and 404s on a branch name, while a repository review
        records its ref as the branch it analysed."""
        data = await self._request("GET", f"/repos/{full_name}/commits/{ref}")
        commit = dict(data or {})
        tree = ((commit.get("commit") or {}).get("tree") or {}).get("sha")
        sha = commit.get("sha")
        if not sha or not tree:
            raise NotFoundError(f"could not resolve '{ref}' to a commit in {full_name}")
        return {"sha": str(sha), "tree_sha": str(tree)}

    async def create_blob(self, full_name: str, content: str) -> str:
        data = await self._request_json(
            "POST", f"/repos/{full_name}/git/blobs", {"content": content, "encoding": "utf-8"}
        )
        return str(data["sha"])

    async def create_tree(
        self, full_name: str, base_tree: str, entries: list[dict[str, Any]]
    ) -> str:
        data = await self._request_json(
            "POST", f"/repos/{full_name}/git/trees", {"base_tree": base_tree, "tree": entries}
        )
        return str(data["sha"])

    async def create_commit(
        self, full_name: str, message: str, tree: str, parents: list[str]
    ) -> str:
        data = await self._request_json(
            "POST",
            f"/repos/{full_name}/git/commits",
            {"message": message, "tree": tree, "parents": parents},
        )
        return str(data["sha"])

    async def create_ref(self, full_name: str, ref: str, sha: str) -> dict[str, Any]:
        data = await self._request_json(
            "POST", f"/repos/{full_name}/git/refs", {"ref": ref, "sha": sha}
        )
        return dict(data)

    async def create_pull(
        self, full_name: str, *, title: str, head: str, base: str, body: str
    ) -> dict[str, Any]:
        data = await self._request_json(
            "POST",
            f"/repos/{full_name}/pulls",
            {"title": title, "head": head, "base": base, "body": body},
        )
        return dict(data)

    async def create_issue_comment(self, full_name: str, number: int, body: str) -> dict[str, Any]:
        """Review comment on a PR - only after explicit approval (FR-C2)."""
        data = await self._request_json(
            "POST", f"/repos/{full_name}/issues/{int(number)}/comments", {"body": body}
        )
        return dict(data)

    async def get_pull(self, full_name: str, number: int) -> dict[str, Any]:
        data = await self._request("GET", f"/repos/{full_name}/pulls/{int(number)}")
        return dict(data)

    async def list_pull_files(self, full_name: str, number: int) -> list[dict[str, Any]]:
        files: list[dict[str, Any]] = []
        for page in range(1, 11):  # GitHub caps at 3000 files; 10 pages x 100 is plenty
            data = await self._request(
                "GET",
                f"/repos/{full_name}/pulls/{int(number)}/files",
                {"per_page": 100, "page": page},
            )
            batch = [dict(f) for f in (data or [])]
            files.extend(batch)
            if len(batch) < 100:
                break
        return files

    async def get_file_text(self, full_name: str, path: str, ref: str) -> str | None:
        """Decoded file content at a ref, or None for binary/too large (>1 MB)."""
        data = await self._request("GET", f"/repos/{full_name}/contents/{path}", {"ref": ref})
        if not isinstance(data, dict) or data.get("encoding") != "base64":
            return None
        import base64

        try:
            return base64.b64decode(str(data.get("content", ""))).decode("utf-8")
        except (UnicodeDecodeError, ValueError):
            return None

    async def download_tarball(self, full_name: str, ref: str, *, max_bytes: int) -> bytes:
        """Stream the repository tarball (one request instead of one per file)."""
        url = f"{self._base_url}/repos/{full_name}/tarball/{ref}"
        try:
            async with (
                httpx.AsyncClient(
                    transport=self._transport, timeout=60.0, follow_redirects=True
                ) as client,
                client.stream("GET", url, headers=self._headers()) as response,
            ):
                if response.status_code == 404:
                    raise NotFoundError("repository or ref not found")
                if response.status_code >= 400:
                    raise DependencyUnavailable(
                        f"GitHub tarball returned {response.status_code}",
                        details={"dependency": "github"},
                    )
                chunks: list[bytes] = []
                total = 0
                async for chunk in response.aiter_bytes():
                    total += len(chunk)
                    if total > max_bytes:
                        raise DependencyUnavailable(
                            "repository archive exceeds the analysis size cap",
                            details={"max_bytes": max_bytes},
                        )
                    chunks.append(chunk)
                return b"".join(chunks)
        except httpx.HTTPError as exc:
            raise DependencyUnavailable(
                "GitHub temporarily unavailable", details={"dependency": "github"}
            ) from exc

    async def get_tree(self, full_name: str, ref: str) -> dict[str, Any]:
        """Full recursive tree in one call (GitHub truncates at ~100k entries)."""
        data = await self._request("GET", f"/repos/{full_name}/git/trees/{ref}", {"recursive": "1"})
        return dict(data)

    async def get_languages(self, full_name: str) -> dict[str, int]:
        data = await self._request("GET", f"/repos/{full_name}/languages")
        return {str(k): int(v) for k, v in dict(data or {}).items()}

    async def list_open_issues(self, full_name: str, *, per_page: int = 50) -> list[dict[str, Any]]:
        data = await self._request(
            "GET",
            f"/repos/{full_name}/issues",
            {"state": "open", "per_page": min(max(per_page, 1), 100), "sort": "updated"},
        )
        # The issues endpoint also returns pull requests; explorer wants issues only.
        return [dict(i) for i in (data or []) if "pull_request" not in i]


class GitHubClientFactory:
    """Builds per-request clients sharing one breaker + ETag cache (test-swappable)."""

    def __init__(
        self, settings: Settings, transport: httpx.AsyncBaseTransport | None = None
    ) -> None:
        self._settings = settings
        self._transport = transport
        self._cache = ETagCache()
        self.breaker = breakers.get(
            "github",
            failure_threshold=settings.github_breaker_failure_threshold,
            recovery_timeout=settings.github_breaker_recovery_seconds,
        )

    def public(self) -> GitHubClient:
        """Client for public repositories: server token if configured, else anonymous (60/h)."""
        return GitHubClient(
            self._settings.github_server_token or None,
            base_url=self._settings.github_api_base_url,
            breaker=self.breaker,
            cache=self._cache,
            transport=self._transport,
        )

    @property
    def has_server_token(self) -> bool:
        return bool(self._settings.github_server_token)

    def for_token(self, token: str) -> GitHubClient:
        return GitHubClient(
            token,
            base_url=self._settings.github_api_base_url,
            breaker=self.breaker,
            cache=self._cache,
            transport=self._transport,
        )
