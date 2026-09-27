from __future__ import annotations

from datetime import datetime

from pydantic import BaseModel

from app.models import Connection


class ConnectionOut(BaseModel):
    """What the browser is allowed to know: where output goes, and whether it worked.

    No credential, and no part of one, is ever in this shape.
    """

    provider: str
    target_label: str | None
    auth_method: str
    status: str
    account_name: str | None
    selected_id: str | None
    selected_name: str | None
    enabled: bool
    connected_at: datetime
    last_used_at: datetime | None
    last_status: str | None
    last_error: str | None

    @classmethod
    def from_model(cls, row: Connection) -> ConnectionOut:
        return cls(
            provider=row.provider,
            target_label=row.target_label,
            auth_method=row.auth_method,
            status=row.status,
            account_name=row.external_account_name,
            selected_id=row.selected_resource_id,
            selected_name=row.selected_resource_name,
            enabled=row.enabled,
            connected_at=row.connected_at,
            last_used_at=row.last_used_at,
            last_status=row.last_status,
            last_error=row.last_error,
        )


class ConnectionsOut(BaseModel):
    connections: list[ConnectionOut]
    # Which providers have their OAuth app configured on this deployment. When one is
    # False the UI does not offer a Connect button that could only fail.
    oauth_available: dict[str, bool] = {}


class AuthorizeOut(BaseModel):
    authorize_url: str


class ResourceOut(BaseModel):
    """A channel or a project the user can pick. Ids are provider ids, never secrets."""

    id: str
    name: str
    detail: str | None = None


class ResourcesOut(BaseModel):
    items: list[ResourceOut]


class SelectResourceIn(BaseModel):
    id: str


class DeploymentOut(BaseModel):
    """One deployment, as the browser may see it. Links are public Vercel URLs."""

    state: str
    environment: str
    created_at: datetime
    url: str | None
    inspector_url: str | None
    commit_sha: str | None
    commit_ref: str | None
    commit_message: str | None


class VercelStatusOut(BaseModel):
    project_name: str | None
    production: DeploymentOut | None
    latest: DeploymentOut | None


class DeploymentMatchOut(BaseModel):
    """A deployment verified to be for a commit: its sha equals the one asked about."""

    connected: bool
    deployment: DeploymentOut | None
