"""Pull-request inbox + detail shapes (FR-C1 picker, cross-repo discovery)."""

from __future__ import annotations

import uuid

from pydantic import BaseModel, Field


class PullItem(BaseModel):
    repo_full_name: str
    repo_id: uuid.UUID | None = None
    connected: bool = False
    analysis_status: str | None = None
    number: int
    title: str
    author: str | None = None
    state: str = "open"  # open | closed
    merged: bool = False
    draft: bool = False
    head_sha: str | None = None
    updated_at: str | None = None
    html_url: str | None = None
    source: str = "connected"  # connected | github
    latest_review_id: uuid.UUID | None = None
    latest_review_status: str | None = None


class PullInboxOut(BaseModel):
    items: list[PullItem]
    connected_repos: int
    github_search_error: str | None = None


class PullFileOut(BaseModel):
    path: str
    status: str
    additions: int = 0
    deletions: int = 0
    has_patch: bool = False


class PullDetailOut(BaseModel):
    repo_id: uuid.UUID
    repo_full_name: str
    analysis_status: str | None = None
    number: int
    title: str
    body: str | None = None
    author: str | None = None
    state: str = "open"
    merged: bool = False
    merged_at: str | None = None
    draft: bool = False
    base_ref: str | None = None
    head_ref: str | None = None
    head_sha: str | None = None
    html_url: str | None = None
    additions: int = 0
    deletions: int = 0
    changed_files: int = 0
    updated_at: str | None = None
    files: list[PullFileOut] = Field(default_factory=list)
    latest_review_id: uuid.UUID | None = None
    latest_review_status: str | None = None


class ConnectByNameRequest(BaseModel):
    full_name: str = Field(pattern=r"^[A-Za-z0-9_.-]+/[A-Za-z0-9_.-]+$", max_length=200)
