"""Pull-request inbox: every PR KIO can see, across connected repos and the user's GitHub."""

from __future__ import annotations

import uuid
from typing import Literal

from fastapi import APIRouter, Request, status

from app.api.deps import CurrentUser, DbDep
from app.schemas import RepositoryOut
from app.schemas.pull import ConnectByNameRequest, PullDetailOut, PullInboxOut
from app.services.pull_service import PullService

router = APIRouter(prefix="/api/pulls", tags=["pulls"])


def _svc(request: Request) -> PullService:
    svc: PullService = request.app.state.pull_service
    return svc


@router.get("", response_model=PullInboxOut)
async def inbox(
    request: Request,
    user: CurrentUser,
    db: DbDep,
    state: Literal["open", "all"] = "open",
    scope: Literal["connected", "github", "all"] = "all",
) -> PullInboxOut:
    """PRs from connected repositories plus PRs involving the user anywhere on GitHub."""
    return await _svc(request).inbox(db, user, state=state, scope=scope)


@router.post("/connect", response_model=RepositoryOut, status_code=status.HTTP_201_CREATED)
async def connect_by_name(
    body: ConnectByNameRequest, request: Request, user: CurrentUser, db: DbDep
) -> RepositoryOut:
    """Connect a repository seen in the GitHub-wide PR list (idempotent)."""
    repo = await _svc(request).connect_by_name(db, user, body.full_name)
    return RepositoryOut.model_validate(repo)


@router.get("/{repo_id}/{number}", response_model=PullDetailOut)
async def detail(
    repo_id: uuid.UUID, number: int, request: Request, user: CurrentUser, db: DbDep
) -> PullDetailOut:
    """PR metadata + changed files (read-only) for the PR visualizer."""
    return await _svc(request).detail(db, user, repo_id, number)
