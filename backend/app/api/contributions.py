"""Contribution guidance endpoint (FR-F6). No auth - public repositories only."""

from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Depends, Request

from app.api.deps import DbDep
from app.schemas.public import GuidanceOut, GuidanceRequest
from app.services.contributions import GuidanceService

router = APIRouter(prefix="/api/contributions", tags=["contributions"])


def get_guidance_service(request: Request) -> GuidanceService:
    service: GuidanceService = request.app.state.guidance_service
    return service


GuidanceDep = Annotated[GuidanceService, Depends(get_guidance_service)]


@router.post("/guidance", response_model=GuidanceOut)
async def guidance(body: GuidanceRequest, db: DbDep, svc: GuidanceDep) -> GuidanceOut:
    """Step-by-step guidance for one open issue of a public repository.

    The plan is derived from the cached analysis, so it names real directories of that
    repository. Repeat requests are served from the cached document.
    """
    payload, cached = await svc.for_issue(db, body.repo_url, body.issue_number, force=body.force)
    return GuidanceOut(repo_url=payload["repo"]["html_url"], cached=cached, guidance=payload)
