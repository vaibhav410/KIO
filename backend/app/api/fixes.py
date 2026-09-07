"""Fix pipeline endpoints (FR-D1..D5 + ADR-0006). Every state change is a user action."""

from __future__ import annotations

import uuid
from typing import Annotated

from fastapi import APIRouter, Depends, Query, Request, status
from fastapi.responses import PlainTextResponse

from app.api.deps import CurrentUser, DbDep
from app.schemas.analysis import JobOut
from app.schemas.fix import FixListOut, FixOut, GenerateFixRequest
from app.services.fixes.service import FixService, validate_finding_for_fix
from app.services.jobs import JobService

router = APIRouter(prefix="/api/fixes", tags=["fixes"])


def get_fix_service(request: Request) -> FixService:
    svc: FixService = request.app.state.fix_service
    return svc


FixDep = Annotated[FixService, Depends(get_fix_service)]


@router.post("", response_model=JobOut, status_code=status.HTTP_202_ACCEPTED)
async def generate_fix(
    body: GenerateFixRequest, request: Request, user: CurrentUser, db: DbDep, fixes: FixDep
) -> JobOut:
    """FR-D1: strictly user-triggered, per finding. Produces a draft diff; applies nothing."""
    finding, _review = fixes.finding_for(db, user, body.finding_id)
    validate_finding_for_fix(finding)
    target = str(finding.id)
    active = JobService.active_for_target(db, "fix_generate", target)
    if active is not None:
        return JobOut.from_model(active)
    job = JobService.create(
        db,
        user=user,
        kind="fix_generate",
        target_type="finding",
        target_id=target,
        message="queued",
    )
    uid, fid, jid = user.id, finding.id, job.id
    await request.app.state.job_runner.submit(
        job.id, lambda session: fixes.run_generate(session, finding_id=fid, user_id=uid, job_id=jid)
    )
    db.refresh(job)
    return JobOut.from_model(job)


@router.get("", response_model=FixListOut)
def list_fixes(
    user: CurrentUser, db: DbDep, fixes: FixDep, review_id: Annotated[uuid.UUID, Query()]
) -> FixListOut:
    return FixListOut(
        items=[FixOut.from_model(f) for f in fixes.list_for_review(db, user, review_id)]
    )


@router.get("/{fix_id}", response_model=FixOut)
def get_fix(fix_id: uuid.UUID, user: CurrentUser, db: DbDep, fixes: FixDep) -> FixOut:
    return FixOut.from_model(fixes.get(db, user, fix_id))


@router.get("/{fix_id}/patch", response_class=PlainTextResponse)
def get_patch(fix_id: uuid.UUID, user: CurrentUser, db: DbDep, fixes: FixDep) -> PlainTextResponse:
    """FR-D5: the accepted (or any) fix as a downloadable unified diff."""
    fix = fixes.get(db, user, fix_id)
    return PlainTextResponse(
        fix.diff,
        media_type="text/x-diff",
        headers={"Content-Disposition": f'attachment; filename="kio-fix-{fix.id.hex[:8]}.patch"'},
    )


@router.post("/{fix_id}/verify", response_model=JobOut, status_code=status.HTTP_202_ACCEPTED)
async def verify_fix(
    fix_id: uuid.UUID, request: Request, user: CurrentUser, db: DbDep, fixes: FixDep
) -> JobOut:
    """FR-D3/D4: nine-stage sandbox verification; the only command run is the repo's test command."""
    fix = fixes.get(db, user, fix_id)
    target = str(fix.id)
    active = JobService.active_for_target(db, "fix_verify", target)
    if active is not None:
        return JobOut.from_model(active)
    job = JobService.create(
        db,
        user=user,
        kind="fix_verify",
        target_type="proposed_fix",
        target_id=target,
        message="queued",
    )
    uid, fid, jid = user.id, fix.id, job.id
    await request.app.state.job_runner.submit(
        job.id, lambda session: fixes.run_verify(session, fix_id=fid, user_id=uid, job_id=jid)
    )
    db.refresh(job)
    return JobOut.from_model(job)


@router.post("/{fix_id}/accept", response_model=FixOut)
def accept_fix(fix_id: uuid.UUID, user: CurrentUser, db: DbDep, fixes: FixDep) -> FixOut:
    return FixOut.from_model(fixes.accept(db, user, fixes.get(db, user, fix_id)))


@router.post("/{fix_id}/reject", response_model=FixOut)
def reject_fix(fix_id: uuid.UUID, user: CurrentUser, db: DbDep, fixes: FixDep) -> FixOut:
    return FixOut.from_model(fixes.reject(db, user, fixes.get(db, user, fix_id)))


@router.post("/{fix_id}/push", response_model=FixOut)
async def push_fix(fix_id: uuid.UUID, user: CurrentUser, db: DbDep, fixes: FixDep) -> FixOut:
    """ADR-0006: explicit per-fix human action. Commits to `kio/fix-<id>` and opens a PR against
    the reviewed branch. Never the default branch, never a merge."""
    return FixOut.from_model(await fixes.push(db, user, fixes.get(db, user, fix_id)))
