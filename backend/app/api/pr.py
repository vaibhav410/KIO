"""PR intelligence endpoints: context (FR-C5), review drafts + findings (FR-C1..C3, C6, C7)."""

from __future__ import annotations

import uuid
from typing import Annotated, Any

from fastapi import APIRouter, Depends, Query, Request, status

from app.api.deps import CurrentUser, DbDep, RepoServiceDep
from app.schemas.analysis import ContextRequest, JobOut
from app.schemas.review import (
    FindingOut,
    FindingStatusRequest,
    ReviewFilesOut,
    ReviewListOut,
    ReviewOut,
    ReviewRequest,
)
from app.services.context_engine.service import ContextEngineService
from app.services.jobs import JobService
from app.services.review_service import ReviewService

router = APIRouter(prefix="/api/pr", tags=["pr"])


def get_context_engine(request: Request) -> ContextEngineService:
    svc: ContextEngineService = request.app.state.context_engine
    return svc


def get_review_service(request: Request) -> ReviewService:
    svc: ReviewService = request.app.state.review_service
    return svc


ContextDep = Annotated[ContextEngineService, Depends(get_context_engine)]
ReviewDep = Annotated[ReviewService, Depends(get_review_service)]


@router.post("/context")
async def pr_context(
    body: ContextRequest, user: CurrentUser, db: DbDep, repos: RepoServiceDep, engine: ContextDep
) -> dict[str, Any]:
    repo = repos.get(db, user, body.repo_id)
    return await engine.build(db, user, repo, body.pr_number)


@router.post("/review", response_model=JobOut, status_code=status.HTTP_202_ACCEPTED)
async def start_review(
    body: ReviewRequest,
    request: Request,
    user: CurrentUser,
    db: DbDep,
    repos: RepoServiceDep,
    reviews: ReviewDep,
) -> JobOut:
    """Queue an AI review draft (FR-C1). Always a draft; never posted without approval (FR-C2)."""
    repo = repos.get(db, user, body.repo_id)
    target = f"{repo.id}:{body.pr_number}"
    active = JobService.active_for_target(db, "pr_review", target)
    if active is not None:
        return JobOut.from_model(active)
    job = JobService.create(
        db, user=user, kind="pr_review", target_type="pr", target_id=target, message="queued"
    )
    user_id, rid, jid, n = user.id, repo.id, job.id, body.pr_number
    await request.app.state.job_runner.submit(
        job.id,
        lambda session: reviews.run_review(
            session, repo_id=rid, user_id=user_id, pr_number=n, job_id=jid
        ),
    )
    db.refresh(job)
    return JobOut.from_model(job)


@router.get("/reviews", response_model=ReviewListOut)
def list_reviews(
    user: CurrentUser,
    db: DbDep,
    reviews: ReviewDep,
    repo_id: uuid.UUID | None = Query(default=None),
) -> ReviewListOut:
    """Review history (FR-C3) with aggregate counts for the dashboard."""
    items = reviews.list_for_user(db, user, repo_id)
    stats = {"reviews": len(items), "findings": 0, "high": 0, "posted": 0, "drafts": 0}
    for r in items:
        stats["findings"] += len(r.findings)
        stats["high"] += sum(1 for f in r.findings if f.severity == "HIGH")
        stats["posted"] += 1 if r.status == "posted" else 0
        stats["drafts"] += 1 if r.status == "draft" else 0
    return ReviewListOut(
        items=[ReviewOut.from_model(r, with_findings=False) for r in items], stats=stats
    )


@router.get("/{review_id}", response_model=ReviewOut)
def get_review(review_id: uuid.UUID, user: CurrentUser, db: DbDep, reviews: ReviewDep) -> ReviewOut:
    return ReviewOut.from_model(reviews.get(db, user, review_id), with_context=True)


@router.get("/{review_id}/files", response_model=ReviewFilesOut)
async def review_files(
    review_id: uuid.UUID, user: CurrentUser, db: DbDep, reviews: ReviewDep
) -> ReviewFilesOut:
    """The reviewed code, live from GitHub: diff + current content per file (read-only)."""
    review = reviews.get(db, user, review_id)
    return ReviewFilesOut.model_validate(await reviews.reviewed_files(db, user, review))


@router.get("/{review_id}/findings", response_model=list[FindingOut])
def get_findings(
    review_id: uuid.UUID, user: CurrentUser, db: DbDep, reviews: ReviewDep
) -> list[FindingOut]:
    return [FindingOut.from_model(f) for f in reviews.get(db, user, review_id).findings]


@router.post("/{review_id}/approve", response_model=ReviewOut)
def approve(review_id: uuid.UUID, user: CurrentUser, db: DbDep, reviews: ReviewDep) -> ReviewOut:
    return ReviewOut.from_model(reviews.approve(db, user, reviews.get(db, user, review_id)))


@router.post("/{review_id}/reject", response_model=ReviewOut)
def reject(review_id: uuid.UUID, user: CurrentUser, db: DbDep, reviews: ReviewDep) -> ReviewOut:
    return ReviewOut.from_model(reviews.reject(db, user, reviews.get(db, user, review_id)))


@router.post("/{review_id}/post", response_model=ReviewOut)
async def post_to_github(
    review_id: uuid.UUID, user: CurrentUser, db: DbDep, reviews: ReviewDep
) -> ReviewOut:
    """Explicit user action after approval: one PR comment. The only GitHub write in KIO."""
    return ReviewOut.from_model(await reviews.post(db, user, reviews.get(db, user, review_id)))


@router.patch("/{review_id}/findings/{finding_id}", response_model=FindingOut)
def set_finding_status(
    review_id: uuid.UUID,
    finding_id: uuid.UUID,
    body: FindingStatusRequest,
    user: CurrentUser,
    db: DbDep,
    reviews: ReviewDep,
) -> FindingOut:
    review = reviews.get(db, user, review_id)
    return FindingOut.from_model(
        reviews.set_finding_status(db, user, review, finding_id, body.status)
    )
