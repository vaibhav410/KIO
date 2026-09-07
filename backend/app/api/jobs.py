from __future__ import annotations

import uuid

from fastapi import APIRouter

from app.api.deps import CurrentUser, DbDep
from app.schemas.analysis import JobOut
from app.services.jobs import JobService

router = APIRouter(prefix="/api/jobs", tags=["jobs"])


@router.get("/{job_id}", response_model=JobOut)
def get_job(job_id: uuid.UUID, user: CurrentUser, db: DbDep) -> JobOut:
    return JobOut.from_model(JobService.get_owned(db, job_id, user))
