from __future__ import annotations

import uuid
from datetime import datetime

from pydantic import BaseModel, ConfigDict, Field


class RepositoryOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    github_repo_id: int
    owner: str
    name: str
    full_name: str
    private: bool
    default_branch: str
    html_url: str
    description: str | None = None
    language: str | None = None
    analysis_status: str
    last_synced_at: datetime | None = None
    created_at: datetime


class AvailableRepoOut(BaseModel):
    github_repo_id: int
    owner: str
    name: str
    full_name: str
    private: bool
    html_url: str
    description: str | None = None
    language: str | None = None
    default_branch: str
    updated_at: datetime | None = None
    connected: bool


class AvailableReposPage(BaseModel):
    items: list[AvailableRepoOut]
    page: int
    per_page: int
    has_more: bool


class ConnectRepoRequest(BaseModel):
    github_repo_id: int = Field(gt=0)
