"""Background jobs: DB-backed state + a pluggable runner.

Design 3.1 / 7: job progress lives in Postgres so polling costs no Redis commands. The default
runner executes on in-process worker threads (one Render free service); an RQ-backed runner can
replace it later without touching callers.
"""

from __future__ import annotations

import asyncio
import logging
import uuid
from collections.abc import Callable, Coroutine
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime
from typing import Any, Protocol

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.errors import NotFoundError
from app.db import Database
from app.models import Job, User

log = logging.getLogger(__name__)

JobFn = Callable[[Session], Coroutine[Any, Any, None]]

# A job that has been running longer than this cannot still be alive: the runner is
# in-process, so either the worker died or the work wedged. Either way the caller must
# be able to start a fresh one instead of polling a job that will never answer.
STALE_AFTER_SECONDS = 900
RESTART_ERROR = "interrupted by a server restart - start it again"
STALE_ERROR = "timed out with no result - start it again"


def _as_utc(dt: datetime | None) -> datetime | None:
    if dt is None:
        return None
    return dt.replace(tzinfo=UTC) if dt.tzinfo is None else dt.astimezone(UTC)


class JobService:
    @staticmethod
    def create(
        db: Session,
        *,
        user: User | None,
        kind: str,
        target_type: str | None = None,
        target_id: str | None = None,
        message: str | None = None,
    ) -> Job:
        job = Job(
            user_id=user.id if user else None,
            kind=kind,
            target_type=target_type,
            target_id=target_id,
            message=message,
            status="queued",
        )
        db.add(job)
        db.commit()
        db.refresh(job)
        return job

    @staticmethod
    def reconcile_orphans(db: Session) -> int:
        """Fail every job left queued or running by a process that is gone.

        The runner lives inside this process, so nothing survives a restart. Without this
        the row stays `running` forever, the UI polls it forever, and - worse -
        `active_for_target` keeps handing the dead job back, so the action can never be
        started again."""
        orphans = list(
            db.execute(select(Job).where(Job.status.in_(("queued", "running")))).scalars()
        )
        for job in orphans:
            JobService._expire(job, RESTART_ERROR)
        if orphans:
            db.commit()
            log.warning("failed %d job(s) orphaned by a previous process", len(orphans))
        return len(orphans)

    @staticmethod
    def _expire(job: Job, error: str) -> None:
        job.status = "failed"
        job.message = "failed"
        job.error = error
        job.finished_at = datetime.now(UTC)

    @staticmethod
    def active_for_target(db: Session, kind: str, target_id: str) -> Job | None:
        """The live job for this target, if there is one.

        A job that has outlived `STALE_AFTER_SECONDS` is expired rather than returned, so a
        wedged run can never block the button that starts it."""
        candidates = list(
            db.execute(
                select(Job)
                .where(
                    Job.kind == kind,
                    Job.target_id == target_id,
                    Job.status.in_(("queued", "running")),
                )
                .order_by(Job.created_at.desc())
            ).scalars()
        )
        now = datetime.now(UTC)
        live: Job | None = None
        expired = False
        for job in candidates:
            started = _as_utc(job.started_at) or _as_utc(job.created_at) or now
            if (now - started).total_seconds() > STALE_AFTER_SECONDS:
                JobService._expire(job, STALE_ERROR)
                expired = True
            elif live is None:
                live = job
        if expired:
            db.commit()
        return live

    @staticmethod
    def get_owned(db: Session, job_id: uuid.UUID, user: User) -> Job:
        job = db.get(Job, job_id)
        if job is None or job.user_id != user.id:
            raise NotFoundError("job not found")
        return job

    @staticmethod
    def mark_running(db: Session, job_id: uuid.UUID, message: str | None = None) -> None:
        job = db.get(Job, job_id)
        if job:
            job.status = "running"
            job.started_at = datetime.now(UTC)
            job.message = message
            db.commit()

    @staticmethod
    def progress(db: Session, job_id: uuid.UUID, pct: int, message: str | None = None) -> None:
        job = db.get(Job, job_id)
        if job:
            job.progress = max(0, min(100, pct))
            if message:
                job.message = message
            db.commit()

    @staticmethod
    def finish(db: Session, job_id: uuid.UUID, result: dict[str, Any] | None = None) -> None:
        job = db.get(Job, job_id)
        if job:
            job.status = "done"
            job.progress = 100
            job.result_json = result
            job.finished_at = datetime.now(UTC)
            job.message = "done"
            db.commit()

    @staticmethod
    def fail(db: Session, job_id: uuid.UUID, error: str) -> None:
        job = db.get(Job, job_id)
        if job:
            job.status = "failed"
            job.error = error[:2000]
            job.finished_at = datetime.now(UTC)
            job.message = "failed"
            db.commit()


class JobRunner(Protocol):
    async def submit(self, job_id: uuid.UUID, fn: JobFn) -> None: ...

    def shutdown(self) -> None: ...


class ThreadJobRunner:
    """Runs each job coroutine on a worker thread with its own event loop + DB session."""

    def __init__(self, database: Database, workers: int = 2) -> None:
        self._db = database
        self._pool = ThreadPoolExecutor(max_workers=workers, thread_name_prefix="kio-job")

    def _run(self, job_id: uuid.UUID, fn: JobFn) -> None:
        try:
            with self._db.session_scope() as session:
                asyncio.run(fn(session))
        except Exception as exc:
            log.exception("job %s crashed", job_id)
            try:
                with self._db.session_scope() as session:
                    JobService.fail(session, job_id, f"{type(exc).__name__}: {exc}")
            except Exception:
                log.error("could not record failure for job %s", job_id)

    async def submit(self, job_id: uuid.UUID, fn: JobFn) -> None:
        self._pool.submit(self._run, job_id, fn)

    def shutdown(self) -> None:
        self._pool.shutdown(wait=False, cancel_futures=True)


class InlineJobRunner:
    """Executes the job immediately in the request (tests / debugging)."""

    def __init__(self, database: Database) -> None:
        self._db = database

    async def submit(self, job_id: uuid.UUID, fn: JobFn) -> None:
        with self._db.session_scope() as session:
            try:
                await fn(session)
            except Exception as exc:
                JobService.fail(session, job_id, f"{type(exc).__name__}: {exc}")

    def shutdown(self) -> None:
        return None
