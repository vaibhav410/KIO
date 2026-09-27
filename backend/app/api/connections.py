"""Connected tools (Design §8). Slack first; every later connector reuses these routes."""

from __future__ import annotations

from typing import Annotated, Literal

from fastapi import APIRouter, Depends, Request, Response
from pydantic import BaseModel, Field

from app.api.deps import CurrentUser, DbDep
from app.core.errors import NotFoundError, ValidationFailed
from app.schemas.connections import ConnectionOut, ConnectionsOut
from app.services.connections_service import ConnectionService
from app.services.connectors.base import ConnectorError, ConnectorUnavailable

router = APIRouter(prefix="/api/connections", tags=["connections"])


def get_service(request: Request) -> ConnectionService:
    service: ConnectionService = request.app.state.connection_service
    return service


ServiceDep = Annotated[ConnectionService, Depends(get_service)]


class SlackConnectIn(BaseModel):
    """Either a webhook URL, or a bot token plus the channel to post in."""

    mode: Literal["webhook", "bot"]
    webhook_url: str | None = Field(default=None, max_length=500)
    bot_token: str | None = Field(default=None, max_length=200)
    channel: str | None = Field(default=None, max_length=120)

    def credentials(self) -> dict[str, str]:
        if self.mode == "webhook":
            if not self.webhook_url:
                raise ValidationFailed("Paste the Slack incoming-webhook URL.")
            return {"mode": "webhook", "webhook_url": self.webhook_url.strip()}
        if not self.bot_token:
            raise ValidationFailed("Paste the Slack bot token (it starts with xoxb-).")
        if not self.channel:
            raise ValidationFailed("Enter the channel KIO should post in.")
        return {
            "mode": "bot",
            "bot_token": self.bot_token.strip(),
            "channel": self.channel.strip(),
        }


class VercelConnectIn(BaseModel):
    """A Vercel token and the project KIO should follow. Read-only use, see ADR-0014."""

    token: str = Field(min_length=10, max_length=200)
    project: str = Field(min_length=1, max_length=120)
    team_id: str | None = Field(default=None, max_length=120)

    def credentials(self) -> dict[str, str]:
        creds = {"token": self.token.strip(), "project": self.project.strip()}
        if self.team_id:
            creds["team_id"] = self.team_id.strip()
        return creds


def _as_http(exc: ConnectorError) -> Exception:
    """A tool being down is a 503; a wrong token is the user's to fix, so 422."""
    if isinstance(exc, ConnectorUnavailable):
        from app.core.errors import DependencyUnavailable

        return DependencyUnavailable(str(exc))
    return ValidationFailed(str(exc))


@router.get("", response_model=ConnectionsOut)
def list_connections(user: CurrentUser, db: DbDep, svc: ServiceDep) -> ConnectionsOut:
    rows = svc.list_for(db, user)
    return ConnectionsOut(connections=[ConnectionOut.from_model(r) for r in rows])


@router.put("/slack", response_model=ConnectionOut)
async def connect_slack(
    body: SlackConnectIn, user: CurrentUser, db: DbDep, svc: ServiceDep
) -> ConnectionOut:
    """Credentials are checked against Slack before anything is written."""
    try:
        row = await svc.connect(db, user, "slack", body.credentials())
    except ConnectorError as exc:
        raise _as_http(exc) from exc
    return ConnectionOut.from_model(row)


@router.post("/slack/test", status_code=204)
async def test_slack(user: CurrentUser, db: DbDep, svc: ServiceDep) -> Response:
    try:
        await svc.send_test(db, user, "slack")
    except ConnectorError as exc:
        raise _as_http(exc) from exc
    return Response(status_code=204)


@router.put("/vercel", response_model=ConnectionOut)
async def connect_vercel(
    body: VercelConnectIn, user: CurrentUser, db: DbDep, svc: ServiceDep
) -> ConnectionOut:
    """The project name is resolved to its id here, so a later rename cannot break the link."""
    try:
        row = await svc.connect(db, user, "vercel", body.credentials())
    except ConnectorError as exc:
        raise _as_http(exc) from exc
    return ConnectionOut.from_model(row)


@router.delete("/{provider}", status_code=204)
def disconnect(provider: str, user: CurrentUser, db: DbDep, svc: ServiceDep) -> Response:
    if not svc.disconnect(db, user, provider):
        raise NotFoundError(f"{provider} is not connected.")
    return Response(status_code=204)
