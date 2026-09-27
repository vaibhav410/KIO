"""KIO Deployment Failure Analysis (ADR-0015 extension).

Reuses the Vercel connector, the connections service, and the encrypted-credential storage
already built for ADR-0013/0014/0015 - nothing here talks to Vercel on its own. Vercel stays
read-only: every route below is a GET, and the analysis route's only write is to KIO's own
cache table.
"""

from __future__ import annotations

from typing import Annotated, Literal

from fastapi import APIRouter, Depends, Query, Request

from app.api.connections import _as_http, _deployment
from app.api.deps import CurrentUser, DbDep
from app.schemas.connections import DeploymentAnalysisOut, DeploymentOut, DeploymentsOut
from app.services.connectors.base import ConnectorError, Deployment
from app.services.deployment_analysis import DeploymentAnalysisService

router = APIRouter(prefix="/api/deployments", tags=["deployments"])


def get_analysis_service(request: Request) -> DeploymentAnalysisService:
    service: DeploymentAnalysisService = request.app.state.deployment_analysis_service
    return service


AnalysisDep = Annotated[DeploymentAnalysisService, Depends(get_analysis_service)]


def _out(d: Deployment) -> DeploymentOut:
    out = _deployment(d)
    assert out is not None  # only ever called with a real deployment, never None
    return out


@router.get("", response_model=DeploymentsOut)
async def list_deployments(
    user: CurrentUser,
    db: DbDep,
    svc: AnalysisDep,
    status: str | None = Query(default=None, max_length=16),
    environment: Literal["production", "preview"] | None = Query(default=None),
    search: str | None = Query(default=None, max_length=200),
) -> DeploymentsOut:
    """The connected project's recent deployments. 409 when Vercel is not connected yet -
    the frontend renders that as "connect Vercel" rather than an empty list."""
    try:
        found = await svc.list_deployments(
            db, user, status=status, environment=environment, search=search
        )
    except ConnectorError as exc:
        raise _as_http(exc) from exc
    return DeploymentsOut(items=[_out(d) for d in found])


@router.get("/{deployment_id}", response_model=DeploymentOut)
async def get_deployment(
    deployment_id: str, user: CurrentUser, db: DbDep, svc: AnalysisDep
) -> DeploymentOut:
    try:
        found = await svc.get_deployment(db, user, deployment_id)
    except ConnectorError as exc:
        raise _as_http(exc) from exc
    return _out(found)


@router.get("/{deployment_id}/analysis", response_model=DeploymentAnalysisOut)
async def get_analysis(
    deployment_id: str, user: CurrentUser, db: DbDep, svc: AnalysisDep
) -> DeploymentAnalysisOut:
    """Evidence-based diagnosis of why this deployment failed. Cached by the deployment's
    error signature: calling this twice for the same failure runs the model once.

    409 when the deployment did not fail (nothing to analyze) or Vercel is not connected.
    AI failures never surface as an error here - they are stored as status "failed" with
    `llm_error` set, so the deployment itself always stays visible even when analysis does not.
    """
    try:
        row = await svc.analyze(db, user, deployment_id)
    except ConnectorError as exc:
        raise _as_http(exc) from exc
    return DeploymentAnalysisOut.from_model(row)
