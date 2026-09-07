"""Repository listing + connection (FR-A3). Logic only; GitHub/DB are injected."""

from __future__ import annotations

import uuid
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.crypto import TokenCipher
from app.core.errors import GitHubNotConnected, NotFoundError
from app.models import GitHubConnection, Repository, User
from app.services import audit
from app.services.github_client import GitHubClient, GitHubClientFactory


@dataclass(frozen=True)
class AvailableRepo:
    github_repo_id: int
    owner: str
    name: str
    full_name: str
    private: bool
    html_url: str
    description: str | None
    language: str | None
    default_branch: str
    updated_at: datetime | None
    connected: bool


@dataclass(frozen=True)
class AvailablePage:
    items: list[AvailableRepo]
    page: int
    per_page: int
    has_more: bool


def _parse_dt(value: Any) -> datetime | None:
    if not value:
        return None
    try:
        return datetime.fromisoformat(str(value).replace("Z", "+00:00"))
    except ValueError:
        return None


class RepoService:
    def __init__(self, cipher: TokenCipher, factory: GitHubClientFactory) -> None:
        self._cipher = cipher
        self._factory = factory

    # ---- helpers ---------------------------------------------------------------------

    def _connection(self, db: Session, user: User) -> GitHubConnection:
        connection = db.execute(
            select(GitHubConnection).where(GitHubConnection.user_id == user.id)
        ).scalar_one_or_none()
        if connection is None:
            raise GitHubNotConnected("Connect GitHub to list repositories")
        return connection

    def client_for(self, db: Session, user: User) -> GitHubClient:
        connection = self._connection(db, user)
        try:
            token = self._cipher.decrypt(connection.token_encrypted)
        except ValueError as exc:
            # Key rotation / ephemeral dev key: the row exists but is unreadable. Never a 500.
            raise GitHubNotConnected(
                "stored GitHub token cannot be decrypted - reconnect GitHub",
                details={"reason": "encryption_key_changed"},
            ) from exc
        return self._factory.for_token(token)

    # ---- queries ---------------------------------------------------------------------

    def list_connected(self, db: Session, user: User) -> list[Repository]:
        return list(
            db.execute(
                select(Repository)
                .where(Repository.user_id == user.id)
                .order_by(Repository.full_name)
            ).scalars()
        )

    def get(self, db: Session, user: User, repo_id: uuid.UUID) -> Repository:
        repo = db.get(Repository, repo_id)
        if repo is None or repo.user_id != user.id:
            raise NotFoundError("repository not found")
        return repo

    async def list_available(
        self, db: Session, user: User, *, page: int = 1, per_page: int = 50
    ) -> AvailablePage:
        client = self.client_for(db, user)
        raw = await client.list_repos(page=page, per_page=per_page)
        connected_ids = {r.github_repo_id for r in self.list_connected(db, user)}
        items = [
            AvailableRepo(
                github_repo_id=int(r["id"]),
                owner=str(r["owner"]["login"]),
                name=str(r["name"]),
                full_name=str(r["full_name"]),
                private=bool(r.get("private", False)),
                html_url=str(r["html_url"]),
                description=r.get("description"),
                language=r.get("language"),
                default_branch=str(r.get("default_branch") or "main"),
                updated_at=_parse_dt(r.get("updated_at")),
                connected=int(r["id"]) in connected_ids,
            )
            for r in raw
        ]
        return AvailablePage(
            items=items, page=page, per_page=per_page, has_more=len(raw) >= per_page
        )

    # ---- mutations -------------------------------------------------------------------

    async def connect(self, db: Session, user: User, github_repo_id: int) -> Repository:
        existing = db.execute(
            select(Repository).where(
                Repository.user_id == user.id, Repository.github_repo_id == github_repo_id
            )
        ).scalar_one_or_none()
        if existing is not None:
            return existing  # idempotent (SRS 5 contract rules)

        data = await self.client_for(db, user).get_repo_by_id(github_repo_id)
        repo = Repository(
            user_id=user.id,
            github_repo_id=int(data["id"]),
            owner=str(data["owner"]["login"]),
            name=str(data["name"]),
            full_name=str(data["full_name"]),
            private=bool(data.get("private", False)),
            default_branch=str(data.get("default_branch") or "main"),
            html_url=str(data["html_url"]),
            description=data.get("description"),
            language=data.get("language"),
            last_synced_at=datetime.now(UTC),
        )
        db.add(repo)
        audit.record(
            db,
            action="repo.connected",
            actor_user_id=user.id,
            target_type="repository",
            target_id=str(data["id"]),
            metadata={"full_name": data["full_name"]},
        )
        db.commit()
        db.refresh(repo)
        return repo

    def disconnect(self, db: Session, user: User, repo_id: uuid.UUID) -> None:
        repo = self.get(db, user, repo_id)
        audit.record(
            db,
            action="repo.disconnected",
            actor_user_id=user.id,
            target_type="repository",
            target_id=str(repo.github_repo_id),
            metadata={"full_name": repo.full_name},
        )
        db.delete(repo)
        db.commit()
