"""Weekly report endpoints (FR-E2, FR-E3, FR-E4)."""

from __future__ import annotations

import uuid
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, Query, Request, Response, status

from app.api.deps import CurrentUser, DbDep
from app.schemas.analysis import JobOut
from app.schemas.docs import (
    CreateScheduleRequest,
    GenerateReportRequest,
    ReportListOut,
    ReportOut,
    ScheduleListOut,
    ScheduleOut,
    UpdateScheduleRequest,
)
from app.services.export.render import export, renderer_name, slugify
from app.services.jobs import JobService
from app.services.reports.service import ReportService

router = APIRouter(prefix="/api/reports", tags=["reports"])


def get_report_service(request: Request) -> ReportService:
    svc: ReportService = request.app.state.report_service
    return svc


ReportDep = Annotated[ReportService, Depends(get_report_service)]


@router.get("/weekly", response_model=ReportListOut)
def list_weekly(
    user: CurrentUser,
    db: DbDep,
    reports: ReportDep,
    repo_id: Annotated[uuid.UUID | None, Query()] = None,
) -> ReportListOut:
    """FR-E2: the reports generated so far, newest first."""
    return ReportListOut(
        items=[
            ReportOut.from_model(r, with_metrics=False)
            for r in reports.list_for_user(db, user, repo_id)
        ]
    )


@router.post("/weekly", response_model=JobOut, status_code=status.HTTP_202_ACCEPTED)
async def generate_weekly(
    body: GenerateReportRequest, request: Request, user: CurrentUser, db: DbDep, reports: ReportDep
) -> JobOut:
    """Generate this week's report on demand. Counts are read-only; nothing is written to GitHub."""
    target = f"{user.id}:{body.repo_id or 'all'}"
    active = JobService.active_for_target(db, "weekly_report", target)
    if active is not None:
        return JobOut.from_model(active)
    job = JobService.create(
        db,
        user=user,
        kind="weekly_report",
        target_type="report",
        target_id=target,
        message="queued",
    )
    uid, rid, jid = user.id, body.repo_id, job.id
    await request.app.state.job_runner.submit(
        job.id,
        lambda session: reports.run_weekly(session, user_id=uid, repo_id=rid, job_id=jid),
    )
    db.refresh(job)
    return JobOut.from_model(job)


# ---- schedules (FR-E4) --------------------------------------------------------------------


@router.get("/schedules", response_model=ScheduleListOut)
def list_schedules(
    request: Request, user: CurrentUser, db: DbDep, reports: ReportDep
) -> ScheduleListOut:
    scheduler = getattr(request.app.state, "scheduler", None)
    return ScheduleListOut(
        items=[ScheduleOut.model_validate(s) for s in reports.list_schedules(db, user)],
        scheduler=(scheduler.status if scheduler else "disabled"),
        tick_seconds=request.app.state.settings.scheduler_tick_seconds,
    )


@router.post("/schedules", response_model=ScheduleOut, status_code=status.HTTP_201_CREATED)
def create_schedule(
    body: CreateScheduleRequest, user: CurrentUser, db: DbDep, reports: ReportDep
) -> ScheduleOut:
    return ScheduleOut.model_validate(
        reports.create_schedule(
            db,
            user,
            repo_id=body.repo_id,
            day_of_week=body.day_of_week,
            hour_utc=body.hour_utc,
            minute_utc=body.minute_utc,
        )
    )


@router.patch("/schedules/{schedule_id}", response_model=ScheduleOut)
def update_schedule(
    schedule_id: uuid.UUID,
    body: UpdateScheduleRequest,
    user: CurrentUser,
    db: DbDep,
    reports: ReportDep,
) -> ScheduleOut:
    schedule = reports.get_schedule(db, user, schedule_id)
    return ScheduleOut.model_validate(
        reports.update_schedule(
            db,
            user,
            schedule,
            enabled=body.enabled,
            day_of_week=body.day_of_week,
            hour_utc=body.hour_utc,
            minute_utc=body.minute_utc,
        )
    )


@router.delete("/schedules/{schedule_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_schedule(
    schedule_id: uuid.UUID, user: CurrentUser, db: DbDep, reports: ReportDep
) -> Response:
    reports.delete_schedule(db, user, reports.get_schedule(db, user, schedule_id))
    return Response(status_code=status.HTTP_204_NO_CONTENT)


# ---- one report ---------------------------------------------------------------------------


@router.get("/{report_id}", response_model=ReportOut)
def get_report(report_id: uuid.UUID, user: CurrentUser, db: DbDep, reports: ReportDep) -> ReportOut:
    return ReportOut.from_model(reports.get(db, user, report_id))


@router.get("/{report_id}/export")
def export_report(
    report_id: uuid.UUID,
    user: CurrentUser,
    db: DbDep,
    reports: ReportDep,
    format: Annotated[Literal["md", "html", "pdf"], Query()] = "pdf",
) -> Response:
    report = reports.get(db, user, report_id)
    title = f"KIO weekly report {report.period_end.date().isoformat()}"
    payload, media_type, ext = export(report.content_md, title, format)
    name = f"{slugify(title)}.{ext}"
    return Response(
        content=payload,
        media_type=media_type,
        headers={
            "Content-Disposition": f'attachment; filename="{name}"',
            "X-KIO-Pdf-Engine": renderer_name(),
        },
    )
