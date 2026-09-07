"""Open-source explorer endpoints (FR-F1..F5). No auth - public repositories only."""

from __future__ import annotations

import json
from typing import Annotated

from fastapi import APIRouter, Depends, Query, Request, Response

from app.api.deps import DbDep
from app.schemas.public import (
    AnalyzePublicRequest,
    ContributionsOut,
    MindMapOut,
    OpportunityOut,
    PublicAnalysisOut,
)
from app.services.public_repo_service import PublicRepoService

router = APIRouter(prefix="/api/public", tags=["public"])


def get_public_service(request: Request) -> PublicRepoService:
    service: PublicRepoService = request.app.state.public_service
    return service


PublicDep = Annotated[PublicRepoService, Depends(get_public_service)]


@router.post("/analyze", response_model=PublicAnalysisOut)
async def analyze(body: AnalyzePublicRequest, db: DbDep, svc: PublicDep) -> PublicAnalysisOut:
    row, cached = await svc.analyze(db, body.repo_url, force=body.force)
    return PublicAnalysisOut.from_model(
        row, cached=cached, opportunities=svc.opportunities(row), summary=svc.summary(row)
    )


@router.get("/mindmap", response_model=MindMapOut)
async def mindmap(
    db: DbDep, svc: PublicDep, repo: str = Query(min_length=3, max_length=300)
) -> MindMapOut:
    row = await svc.get_or_analyze(db, repo)
    return MindMapOut(repo_url=row.repo_url, cached_at=row.cached_at, mind_map=row.mind_map_data)


@router.get("/contributions", response_model=ContributionsOut)
async def contributions(
    db: DbDep,
    svc: PublicDep,
    repo: str = Query(min_length=3, max_length=300),
    difficulty: str | None = Query(default=None, pattern="^(beginner|intermediate|advanced)$"),
    skills: list[str] = Query(default_factory=list, max_length=12),
    skill: str | None = Query(default=None, max_length=40, deprecated=True),
) -> ContributionsOut:
    """Rank open issues, optionally against the visitor's skills (FR-F3/F4/F5).

    `skills` may repeat or be comma-separated; `skill` is the older single-value form and
    still works. Issues matching none of the requested skills are omitted entirely.
    """
    wanted = [
        part.strip()
        for value in [*skills, *([skill] if skill else [])]
        for part in str(value).split(",")
        if part.strip()
    ][:12]
    row = await svc.get_or_analyze(db, repo)
    matches = svc.match(row, difficulty=difficulty, skills=wanted)
    return ContributionsOut(
        repo_url=row.repo_url,
        summary=svc.summary(row),
        skills=wanted,
        items=[OpportunityOut.from_match(m) for m in matches],
    )


@router.get("/export")
async def export(
    db: DbDep, svc: PublicDep, repo: str = Query(min_length=3, max_length=300)
) -> Response:
    """Download the full analysis as a JSON file (structure + mind map + opportunities)."""
    row = await svc.get_or_analyze(db, repo)
    payload = PublicAnalysisOut.from_model(
        row, cached=True, opportunities=svc.opportunities(row), summary=svc.summary(row)
    )
    filename = f"kio-{row.owner}-{row.name}-analysis.json"
    return Response(
        content=json.dumps(payload.model_dump(mode="json"), indent=2),
        media_type="application/json",
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )
