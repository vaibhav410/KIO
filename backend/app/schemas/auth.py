from __future__ import annotations

import uuid
from datetime import datetime

from pydantic import BaseModel, ConfigDict, Field

from app.models import GitHubConnection


class AuthorizeUrlResponse(BaseModel):
    authorize_url: str


class GitHubConnectionOut(BaseModel):
    login: str
    avatar_url: str | None = None
    scopes: list[str] = Field(default_factory=list)
    connected_at: datetime

    @classmethod
    def from_model(cls, connection: GitHubConnection) -> GitHubConnectionOut:
        return cls(
            login=connection.github_login,
            avatar_url=connection.avatar_url,
            scopes=[s for s in connection.scopes.replace(" ", ",").split(",") if s],
            connected_at=connection.connected_at,
        )


class UserOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    clerk_user_id: str
    email: str | None = None
    display_name: str | None = None
    created_at: datetime


class MeResponse(BaseModel):
    user: UserOut
    github: GitHubConnectionOut | None = None
