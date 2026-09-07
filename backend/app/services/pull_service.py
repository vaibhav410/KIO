"""Pull-request discovery across the user's GitHub (FR-C1 picker, widened).

Two sources, merged and de-duplicated:
- connected repositories: `GET /repos/{full_name}/pulls` (open, or all states)
- the user's whole GitHub account: `GET /search/issues?q=is:pr involves:<login>` so PRs in
  repositories that are not connected yet still show up (with a one-click connect).

Read-only. Reviews still start from POST /api/pr/review and never touch GitHub before approval.
"""

from __future__ import annotations

import logging
import uuid
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.errors import KIOError, NotFoundError
from app.models.github_connection import GitHubConnection
from app.models.repository import Repository
from app.models.user import User
from app.schemas.pull import PullDetailOut, PullFileOut, PullInboxOut, PullItem
from app.services.repo_service import RepoService
from app.services.review_service import ReviewService

log = logging.getLogger(__name__)

LatestMap = dict[tuple[uuid.UUID, int], tuple[uuid.UUID, str]]


class PullService:
    def __init__(self, repos: RepoService, reviews: ReviewService) -> None:
        self._repos = repos
        self._reviews = reviews

    # ---- helpers ---------------------------------------------------------------------

    def _latest_reviews(self, db: Session, user: User) -> LatestMap:
        latest: LatestMap = {}
        for rv in self._reviews.list_for_user(db, user):  # newest first
            if rv.pr_number is not None:
                latest.setdefault((rv.repo_id, rv.pr_number), (rv.id, rv.status))
        return latest

    @staticmethod
    def _login(db: Session, user: User) -> str | None:
        conn = db.execute(
            select(GitHubConnection).where(GitHubConnection.user_id == user.id)
        ).scalar_one_or_none()
        return conn.github_login if conn is not None else None

    @staticmethod
    def _item(
        p: dict[str, Any],
        *,
        full_name: str,
        repo: Repository | None,
        source: str,
        latest: LatestMap,
    ) -> PullItem:
        number = int(p.get("number", 0))
        merged_at = p.get("merged_at")
        if merged_at is None and isinstance(p.get("pull_request"), dict):
            merged_at = p["pull_request"].get("merged_at")
        rid, rstatus = latest.get((repo.id, number), (None, None)) if repo else (None, None)
        return PullItem(
            repo_full_name=full_name,
            repo_id=repo.id if repo else None,
            connected=repo is not None,
            analysis_status=repo.analysis_status if repo else None,
            number=number,
            title=str(p.get("title") or ""),
            author=(p.get("user") or {}).get("login"),
            state=str(p.get("state") or "open"),
            merged=merged_at is not None,
            draft=bool(p.get("draft", False)),
            head_sha=(p.get("head") or {}).get("sha"),
            updated_at=p.get("updated_at"),
            html_url=p.get("html_url"),
            source=source,
            latest_review_id=rid,
            latest_review_status=rstatus,
        )

    # ---- inbox -----------------------------------------------------------------------

    async def inbox(
        self, db: Session, user: User, *, state: str = "open", scope: str = "all"
    ) -> PullInboxOut:
        connected = self._repos.list_connected(db, user)
        by_name = {r.full_name.lower(): r for r in connected}
        latest = self._latest_reviews(db, user)
        client = self._repos.client_for(db, user)
        items: dict[tuple[str, int], PullItem] = {}
        gh_state = "open" if state == "open" else "all"

        if scope in ("connected", "all"):
            for repo in connected:
                pulls = await client.list_pulls(repo.full_name, state=gh_state)
                for p in pulls:
                    item = self._item(
                        p, full_name=repo.full_name, repo=repo, source="connected", latest=latest
                    )
                    items[(repo.full_name.lower(), item.number)] = item

        search_error: str | None = None
        if scope in ("github", "all"):
            login = self._login(db, user)
            if login:
                q = f"is:pr involves:{login}" + (" state:open" if state == "open" else "")
                try:
                    found = await client.search_issues(q)
                except KIOError as exc:  # rate limit / search unavailable: inbox still works
                    search_error = exc.message
                    log.info("github search unavailable: %s", exc.message)
                    found = []
                for p in found:
                    repo_url = str(p.get("repository_url") or "")
                    full_name = "/".join(repo_url.rstrip("/").split("/")[-2:])
                    if "/" not in full_name:
                        continue
                    key = (full_name.lower(), int(p.get("number", 0)))
                    if key in items:
                        continue
                    known = by_name.get(full_name.lower())
                    items[key] = self._item(
                        p, full_name=full_name, repo=known, source="github", latest=latest
                    )

        ordered = sorted(items.values(), key=lambda i: i.updated_at or "", reverse=True)
        return PullInboxOut(
            items=ordered, connected_repos=len(connected), github_search_error=search_error
        )

    # ---- detail ----------------------------------------------------------------------

    async def detail(
        self, db: Session, user: User, repo_id: uuid.UUID, number: int
    ) -> PullDetailOut:
        repo = self._repos.get(db, user, repo_id)
        client = self._repos.client_for(db, user)
        try:
            pull = await client.get_pull(repo.full_name, number)
        except NotFoundError:
            raise NotFoundError(f"PR #{number} not found in {repo.full_name}") from None
        files = await client.list_pull_files(repo.full_name, number)
        latest = self._latest_reviews(db, user)
        rid, rstatus = latest.get((repo.id, number), (None, None))
        merged_at = pull.get("merged_at")
        return PullDetailOut(
            repo_id=repo.id,
            repo_full_name=repo.full_name,
            analysis_status=repo.analysis_status,
            number=int(pull.get("number", number)),
            title=str(pull.get("title") or ""),
            body=(str(pull.get("body"))[:4000] if pull.get("body") else None),
            author=(pull.get("user") or {}).get("login"),
            state=str(pull.get("state") or "open"),
            merged=merged_at is not None,
            merged_at=merged_at,
            draft=bool(pull.get("draft", False)),
            base_ref=(pull.get("base") or {}).get("ref"),
            head_ref=(pull.get("head") or {}).get("ref"),
            head_sha=(pull.get("head") or {}).get("sha"),
            html_url=pull.get("html_url"),
            additions=int(pull.get("additions") or 0),
            deletions=int(pull.get("deletions") or 0),
            changed_files=int(pull.get("changed_files") or len(files)),
            updated_at=pull.get("updated_at"),
            files=[
                PullFileOut(
                    path=str(f.get("filename") or ""),
                    status=str(f.get("status") or "modified"),
                    additions=int(f.get("additions") or 0),
                    deletions=int(f.get("deletions") or 0),
                    has_patch=bool(f.get("patch")),
                )
                for f in files
            ],
            latest_review_id=rid,
            latest_review_status=rstatus,
        )

    # ---- connect by name (from the GitHub-wide list) ---------------------------------

    async def connect_by_name(self, db: Session, user: User, full_name: str) -> Repository:
        data = await self._repos.client_for(db, user).get_repo(full_name)
        return await self._repos.connect(db, user, int(data["id"]))
