"""ReportService: weekly reports on demand and on schedule (FR-E2/E4)."""

from __future__ import annotations

import logging
import uuid
from datetime import UTC, datetime, timedelta
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.ai.reviewer import AIOutputInvalid
from app.ai.writer import AIWriter
from app.core.errors import ConflictError, DependencyUnavailable, KIOError, NotFoundError
from app.models import Repository, User
from app.models.docs import ReportSchedule, WeeklyReport
from app.services import audit
from app.services.connections_service import ConnectionService
from app.services.connectors.base import Notification
from app.services.jobs import JobService
from app.services.repo_service import RepoService
from app.services.reports.weekly import (
    as_utc,
    collect_github_metrics,
    collect_kio_metrics,
    deterministic_summary,
    metrics_prompt_text,
    render_markdown,
    week_window,
)

log = logging.getLogger(__name__)

MAX_SCHEDULES_PER_USER = 5


def compute_next_run(
    now: datetime, day_of_week: int, hour_utc: int, minute_utc: int = 0
) -> datetime:
    """Next UTC occurrence strictly after `now`. day_of_week: 0=Monday .. 6=Sunday."""
    now = as_utc(now)
    candidate = now.replace(hour=hour_utc, minute=minute_utc, second=0, microsecond=0)
    delta = (day_of_week - candidate.weekday()) % 7
    candidate += timedelta(days=delta)
    if candidate <= now:
        candidate += timedelta(days=7)
    return candidate


class ReportService:
    def __init__(
        self,
        repos: RepoService,
        writer: AIWriter,
        connections: ConnectionService | None = None,
        frontend_url: str = "",
    ) -> None:
        self._repos = repos
        self._writer = writer
        # Optional so the report path keeps working - and keeps being testable - with no
        # connected tools at all.
        self._connections = connections
        self._frontend_url = frontend_url.rstrip("/")

    async def _deliver(
        self, db: Session, user: User, report: WeeklyReport, scope_label: str
    ) -> None:
        """Push the finished report to whatever the user connected. Never fatal.

        A report that exists but was not announced is a small problem; a Slack outage that
        loses the report would be a large one.
        """
        if self._connections is None:
            return
        note = Notification(
            title=f"KIO weekly report · {scope_label}",
            text=report.summary or "Your weekly report is ready.",
            url=f"{self._frontend_url}/reports" if self._frontend_url else None,
            context=(
                f"{report.period_start:%d %b} - {report.period_end:%d %b} · "
                f"{report.metrics_json['kio']['findings']['total']} findings"
            ),
        )
        try:
            await self._connections.notify(db, user, "slack", note)
        except Exception:
            log.warning("weekly report delivery raised", exc_info=True)

    # ---- queries -----------------------------------------------------------------------

    def get(self, db: Session, user: User, report_id: uuid.UUID) -> WeeklyReport:
        report = db.get(WeeklyReport, report_id)
        if report is None or report.user_id != user.id:
            raise NotFoundError("report not found")
        return report

    def list_for_user(
        self, db: Session, user: User, repo_id: uuid.UUID | None = None
    ) -> list[WeeklyReport]:
        stmt = select(WeeklyReport).where(WeeklyReport.user_id == user.id)
        if repo_id:
            stmt = stmt.where(WeeklyReport.repo_id == repo_id)
        return list(db.execute(stmt.order_by(WeeklyReport.created_at.desc()).limit(52)).scalars())

    # ---- job body ----------------------------------------------------------------------

    async def run_weekly(
        self,
        db: Session,
        *,
        user_id: uuid.UUID,
        repo_id: uuid.UUID | None,
        job_id: uuid.UUID,
        period_end: datetime | None = None,
        source: str = "manual",
        schedule_id: uuid.UUID | None = None,
    ) -> None:
        user = db.get(User, user_id)
        if user is None:
            JobService.fail(db, job_id, "user not found")
            return
        try:
            start, end = week_window(period_end)
            JobService.mark_running(db, job_id, "counting KIO activity")
            kio = collect_kio_metrics(db, user.id, start, end, repo_id)

            repos: list[Repository] = []
            scope_label = "all repositories"
            if repo_id:
                repo = self._repos.get(db, user, repo_id)
                repos = [repo]
                scope_label = repo.full_name
            else:
                repos = self._repos.list_connected(db, user)

            JobService.progress(db, job_id, 40, "reading GitHub activity")
            github: dict[str, Any] = {"totals": {}, "repos": [], "counted_repos": 0}
            github_error: str | None = None
            if repos:
                try:
                    client = self._repos.client_for(db, user)
                    github, github_error = await collect_github_metrics(client, repos, start, end)
                except KIOError as exc:
                    github_error = exc.message
            else:
                github_error = "no repositories are connected yet"

            vercel: dict[str, Any] | None = None
            vercel_error: str | None = None
            if self._connections is not None:
                vercel, vercel_error = await self._connections.deployments(
                    db, user, since=start, until=end
                )

            metrics: dict[str, Any] = {"kio": kio, "github": github}
            if vercel is not None:
                metrics["vercel"] = vercel
            window = {"start": start.isoformat(), "end": end.isoformat()}

            JobService.progress(db, job_id, 70, "writing the narrative")
            narrative = None
            run = None
            llm_error: str | None = None
            try:
                narrative, run = await self._writer.narrate(metrics_prompt_text(metrics, window))
            except (DependencyUnavailable, AIOutputInvalid) as exc:
                llm_error = exc.message
                log.info("weekly report: narrative unavailable (%s)", exc.message)

            content = render_markdown(
                window=window,
                scope_label=scope_label,
                metrics=metrics,
                narrative=narrative,
                llm_error=llm_error,
                github_error=github_error,
                vercel_error=vercel_error,
            )
            report = WeeklyReport(
                user_id=user.id,
                repo_id=repo_id,
                period_start=start,
                period_end=end,
                summary=(
                    narrative.summary
                    if narrative and narrative.summary
                    else deterministic_summary(metrics)
                ),
                metrics_json=metrics,
                narrative_json=(narrative.model_dump() if narrative else None),
                content_md=content,
                model=(run.model if run else "counts-only"),
                prompt_version=(run.prompt_version if run else None),
                llm_error=llm_error,
                github_error=github_error,
                source=source,
                schedule_id=schedule_id,
            )
            db.add(report)
            audit.record(
                db,
                action="report.generated",
                actor_user_id=user.id,
                target_type="weekly_report",
                target_id=str(repo_id or "all"),
                metadata={
                    "scope": scope_label,
                    "source": source,
                    "findings": kio["findings"]["total"],
                    "reviews": kio["reviews"]["created"],
                    "llm_error": llm_error,
                    "github_error": github_error,
                },
            )
            if schedule_id:
                schedule = db.get(ReportSchedule, schedule_id)
                if schedule is not None:
                    schedule.last_status = "done"
                    schedule.last_error = None
            db.commit()
            db.refresh(report)
            await self._deliver(db, user, report, scope_label)
            JobService.finish(
                db,
                job_id,
                {
                    "report_id": str(report.id),
                    "findings": kio["findings"]["total"],
                    "llm_error": llm_error,
                },
            )
            log.info("weekly report %s generated for %s (%s)", report.id, scope_label, source)
        except Exception as exc:
            log.exception("weekly report failed for user %s", user_id)
            if schedule_id:
                schedule = db.get(ReportSchedule, schedule_id)
                if schedule is not None:
                    schedule.last_status = "failed"
                    schedule.last_error = str(exc)[:500]
                    schedule.runs_failed += 1
                    db.commit()
            JobService.fail(db, job_id, f"{type(exc).__name__}: {getattr(exc, 'message', exc)}")

    # ---- schedules (FR-E4) ---------------------------------------------------------------

    def list_schedules(self, db: Session, user: User) -> list[ReportSchedule]:
        stmt = (
            select(ReportSchedule)
            .where(ReportSchedule.user_id == user.id)
            .order_by(ReportSchedule.created_at)
        )
        return list(db.execute(stmt).scalars())

    def get_schedule(self, db: Session, user: User, schedule_id: uuid.UUID) -> ReportSchedule:
        schedule = db.get(ReportSchedule, schedule_id)
        if schedule is None or schedule.user_id != user.id:
            raise NotFoundError("schedule not found")
        return schedule

    def create_schedule(
        self,
        db: Session,
        user: User,
        *,
        repo_id: uuid.UUID | None,
        day_of_week: int,
        hour_utc: int,
        minute_utc: int = 0,
        now: datetime | None = None,
    ) -> ReportSchedule:
        if len(self.list_schedules(db, user)) >= MAX_SCHEDULES_PER_USER:
            raise ConflictError(f"at most {MAX_SCHEDULES_PER_USER} schedules per account")
        if repo_id:
            self._repos.get(db, user, repo_id)  # ownership check
        schedule = ReportSchedule(
            user_id=user.id,
            repo_id=repo_id,
            enabled=True,
            day_of_week=day_of_week,
            hour_utc=hour_utc,
            minute_utc=minute_utc,
            next_run_at=compute_next_run(
                now or datetime.now(UTC), day_of_week, hour_utc, minute_utc
            ),
        )
        db.add(schedule)
        audit.record(
            db,
            action="report.schedule_created",
            actor_user_id=user.id,
            target_type="report_schedule",
            target_id=str(repo_id or "all"),
            metadata={"day_of_week": day_of_week, "hour_utc": hour_utc},
        )
        db.commit()
        db.refresh(schedule)
        return schedule

    def update_schedule(
        self,
        db: Session,
        user: User,
        schedule: ReportSchedule,
        *,
        enabled: bool | None = None,
        day_of_week: int | None = None,
        hour_utc: int | None = None,
        minute_utc: int | None = None,
        now: datetime | None = None,
    ) -> ReportSchedule:
        if enabled is not None:
            schedule.enabled = enabled
        if day_of_week is not None:
            schedule.day_of_week = day_of_week
        if hour_utc is not None:
            schedule.hour_utc = hour_utc
        if minute_utc is not None:
            schedule.minute_utc = minute_utc
        schedule.next_run_at = compute_next_run(
            now or datetime.now(UTC), schedule.day_of_week, schedule.hour_utc, schedule.minute_utc
        )
        db.commit()
        db.refresh(schedule)
        return schedule

    def delete_schedule(self, db: Session, user: User, schedule: ReportSchedule) -> None:
        audit.record(
            db,
            action="report.schedule_deleted",
            actor_user_id=user.id,
            target_type="report_schedule",
            target_id=str(schedule.id),
        )
        db.delete(schedule)
        db.commit()
