"""Connected tools (Design §8, ADR-0013..0015).

The customer flow is OAuth: `authorize` -> provider -> `callback` -> pick a channel or
project -> connected. The manual routes (paste a webhook or a token) stay for development and
for connections made before OAuth existed; the UI no longer leads with them.
"""

from __future__ import annotations

import logging
from typing import Annotated, Literal
from urllib.parse import urlencode

from fastapi import APIRouter, Depends, Query, Request, Response
from fastapi.responses import RedirectResponse
from pydantic import BaseModel, Field

from app.api.auth import _return_origin
from app.api.deps import CurrentUser, DbDep, SettingsDep
from app.core.config import Settings
from app.core.errors import (
    DependencyUnavailable,
    KIOError,
    NotFoundError,
    ReconnectRequired,
    ValidationFailed,
)
from app.schemas.connections import (
    AuthorizeOut,
    ConnectionOut,
    ConnectionsOut,
    DeploymentMatchOut,
    DeploymentOut,
    ResourceOut,
    ResourcesOut,
    SelectResourceIn,
    VercelStatusOut,
)
from app.services.connections_service import ConnectionService
from app.services.connector_oauth import ConnectorOAuth
from app.services.connectors.base import (
    ConnectorAuthError,
    ConnectorError,
    ConnectorUnavailable,
    Deployment,
)

log = logging.getLogger(__name__)
router = APIRouter(prefix="/api/connections", tags=["connections"])

Provider = Literal["slack", "vercel"]


def get_service(request: Request) -> ConnectionService:
    service: ConnectionService = request.app.state.connection_service
    return service


def get_oauth(request: Request) -> dict[str, ConnectorOAuth]:
    flows: dict[str, ConnectorOAuth] = request.app.state.connector_oauth
    return flows


ServiceDep = Annotated[ConnectionService, Depends(get_service)]
OAuthFlowsDep = Annotated[dict[str, ConnectorOAuth], Depends(get_oauth)]


def _as_http(exc: ConnectorError) -> KIOError:
    """A dead credential is a reconnect; a tool being down is a 503; the rest is the user's."""
    if isinstance(exc, ConnectorAuthError):
        return ReconnectRequired(str(exc))
    if isinstance(exc, ConnectorUnavailable):
        return DependencyUnavailable(str(exc))
    return ValidationFailed(str(exc))


def _deployment(d: Deployment | None) -> DeploymentOut | None:
    if d is None:
        return None
    return DeploymentOut(
        id=d.id,
        project=d.project,
        state=d.state,
        environment=d.environment,
        created_at=d.created_at,
        url=d.url,
        inspector_url=d.inspector_url,
        commit_sha=d.commit_sha,
        commit_ref=d.commit_ref,
        commit_message=d.commit_message,
        error_code=d.error_code,
        error_message=d.error_message,
        error_step=d.error_step,
        error_link=d.error_link,
        framework=d.framework,
    )


# --------------------------------------------------------------------------- listing
@router.get("", response_model=ConnectionsOut)
def list_connections(
    user: CurrentUser, db: DbDep, svc: ServiceDep, flows: OAuthFlowsDep
) -> ConnectionsOut:
    rows = svc.list_for(db, user)
    return ConnectionsOut(
        connections=[ConnectionOut.from_model(r) for r in rows],
        oauth_available={name: flow.configured for name, flow in flows.items()},
    )


# --------------------------------------------------------------------------- oauth
@router.get("/{provider}/authorize", response_model=AuthorizeOut)
def start_oauth(
    provider: Provider,
    request: Request,
    user: CurrentUser,
    flows: OAuthFlowsDep,
    settings: SettingsDep,
) -> AuthorizeOut:
    """The provider's consent URL, carrying a signed state bound to this KIO user."""
    return AuthorizeOut(
        authorize_url=flows[provider].authorize_url(
            user, return_to=_return_origin(request, settings)
        )
    )


def _return_target(flow: ConnectorOAuth, settings: Settings, state: str | None) -> str:
    """Back to the origin that started the flow if it is still allowed, else the frontend.
    A bad state falls back rather than failing: the user should land somewhere that explains
    what happened, and the allow-list means this can never become an open redirect."""
    base = settings.frontend_url.rstrip("/")
    if state:
        try:
            recorded = flow.state_codec.return_to(state)
        except KIOError:
            recorded = None
        if recorded and recorded in settings.allowed_origins:
            base = recorded
    return f"{base}/settings/integrations"


async def _finish(
    provider: str,
    flow: ConnectorOAuth,
    db: DbDep,
    settings: Settings,
    *,
    code: str | None,
    state: str | None,
    error: str | None,
    params: dict[str, str],
) -> RedirectResponse:
    target = _return_target(flow, settings, state)
    if error or not code or not state:
        reason = "access_denied" if error == "access_denied" else (error or "missing_code")
        return RedirectResponse(f"{target}?{urlencode({provider: 'error', 'reason': reason})}")
    try:
        await flow.complete(db, state=state, code=code, params=params)
    except KIOError as exc:
        # The browser gets only the code. The log also gets KIO's own message, which says
        # which step failed - these are strings KIO wrote, never a token or provider body.
        log.warning("%s oauth callback failed: %s - %s", provider, exc.code, exc.message)
        return RedirectResponse(f"{target}?{urlencode({provider: 'error', 'reason': exc.code})}")
    return RedirectResponse(f"{target}?{provider}=connected")


@router.get("/slack/callback", include_in_schema=False)
async def slack_callback(
    db: DbDep,
    flows: OAuthFlowsDep,
    settings: SettingsDep,
    code: str | None = Query(default=None),
    state: str | None = Query(default=None),
    error: str | None = Query(default=None),
) -> RedirectResponse:
    """Browser redirect from Slack. No Clerk token here - identity is the signed state."""
    return await _finish(
        "slack", flows["slack"], db, settings, code=code, state=state, error=error, params={}
    )


@router.get("/vercel/callback", include_in_schema=False)
async def vercel_callback(
    db: DbDep,
    flows: OAuthFlowsDep,
    settings: SettingsDep,
    code: str | None = Query(default=None),
    state: str | None = Query(default=None),
    error: str | None = Query(default=None),
    configuration_id: str | None = Query(default=None, alias="configurationId"),
    team_id: str | None = Query(default=None, alias="teamId"),
) -> RedirectResponse:
    """Browser redirect from Vercel's install flow. Identity is the signed state."""
    params = {k: v for k, v in (("configurationId", configuration_id), ("teamId", team_id)) if v}
    return await _finish(
        "vercel", flows["vercel"], db, settings, code=code, state=state, error=error, params=params
    )


# --------------------------------------------------------------------------- picking
@router.get("/{provider}/resources", response_model=ResourcesOut)
async def list_resources(
    provider: Provider, user: CurrentUser, db: DbDep, svc: ServiceDep
) -> ResourcesOut:
    """Slack channels or Vercel projects this connection can use, fetched live."""
    try:
        items = await svc.list_resources(db, user, provider)
    except ConnectorError as exc:
        raise _as_http(exc) from exc
    return ResourcesOut(items=[ResourceOut(id=r.id, name=r.name, detail=r.detail) for r in items])


@router.put("/{provider}/selection", response_model=ConnectionOut)
async def select_resource(
    provider: Provider, body: SelectResourceIn, user: CurrentUser, db: DbDep, svc: ServiceDep
) -> ConnectionOut:
    """Store the picked channel or project by id - only one the provider actually offers."""
    try:
        row = await svc.select_resource(db, user, provider, body.id)
    except ConnectorError as exc:
        raise _as_http(exc) from exc
    return ConnectionOut.from_model(row)


# --------------------------------------------------------------------------- slack
class SlackConnectIn(BaseModel):
    """Manual Slack connection: a webhook URL, or a bot token plus a channel."""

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
        return {"mode": "bot", "bot_token": self.bot_token.strip(), "channel": self.channel.strip()}


@router.put("/slack", response_model=ConnectionOut)
async def connect_slack(
    body: SlackConnectIn, user: CurrentUser, db: DbDep, svc: ServiceDep
) -> ConnectionOut:
    """Manual connect. Credentials are checked against Slack before anything is written."""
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


# --------------------------------------------------------------------------- vercel
class VercelConnectIn(BaseModel):
    """Manual Vercel connection: a token and the project KIO should follow (ADR-0014)."""

    token: str = Field(min_length=10, max_length=200)
    project: str = Field(min_length=1, max_length=120)
    team_id: str | None = Field(default=None, max_length=120)

    def credentials(self) -> dict[str, str]:
        creds = {"token": self.token.strip(), "project": self.project.strip()}
        if self.team_id:
            creds["team_id"] = self.team_id.strip()
        return creds


@router.put("/vercel", response_model=ConnectionOut)
async def connect_vercel(
    body: VercelConnectIn, user: CurrentUser, db: DbDep, svc: ServiceDep
) -> ConnectionOut:
    """Manual connect. The project name is resolved to its id so a rename cannot break it."""
    try:
        row = await svc.connect(db, user, "vercel", body.credentials())
    except ConnectorError as exc:
        raise _as_http(exc) from exc
    return ConnectionOut.from_model(row)


@router.get("/vercel/status", response_model=VercelStatusOut)
async def vercel_status(user: CurrentUser, db: DbDep, svc: ServiceDep) -> VercelStatusOut:
    """Current production deployment and the latest one. Read-only."""
    try:
        project, production, latest = await svc.vercel_status(db, user)
    except ConnectorError as exc:
        raise _as_http(exc) from exc
    return VercelStatusOut(
        project_name=project, production=_deployment(production), latest=_deployment(latest)
    )


@router.get("/vercel/deployment", response_model=DeploymentMatchOut)
async def deployment_for_commit(
    user: CurrentUser,
    db: DbDep,
    svc: ServiceDep,
    sha: str = Query(min_length=7, max_length=64, pattern=r"^[0-9a-fA-F]+$"),
) -> DeploymentMatchOut:
    """The deployment built from exactly this commit, if any. Never an error for the page:
    no match, or Vercel not answering, both read as 'nothing verified'."""
    connected, found = await svc.deployment_for_commit(db, user, sha)
    return DeploymentMatchOut(connected=connected, deployment=_deployment(found))


# --------------------------------------------------------------------------- remove
@router.delete("/{provider}", status_code=204)
async def disconnect(provider: str, user: CurrentUser, db: DbDep, svc: ServiceDep) -> Response:
    """Delete the connection and, for OAuth ones, uninstall KIO on the provider's side."""
    if not await svc.disconnect(db, user, provider):
        raise NotFoundError(f"{provider} is not connected.")
    return Response(status_code=204)
