"""Redis-backed cron for scheduled weekly reports (FR-E4).

Design for the free tier: the schedule row is the source of truth (`next_run_at`), a Redis
`SET NX EX` lock stops two workers firing the same slot, and a conditional UPDATE makes the
claim safe even when Redis is absent. A tick is a plain method so tests drive it with an
injected clock instead of waiting for wall time.
"""

from __future__ import annotations

import asyncio
import logging
import threading
import uuid
from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from typing import Any

from sqlalchemy import select, update
from sqlalchemy.orm import Session

from app.db import Database
from app.models import User
from app.models.docs import ReportSchedule
from app.services.jobs import JobRunner, JobService
from app.services.reports.service import ReportService, compute_next_run
from app.services.reports.weekly import as_utc

log = logging.getLogger(__name__)

LOCK_TTL_SECONDS = 3600
MISSED_RUN_GRACE = timedelta(hours=6)


class ReportScheduler:
    def __init__(
        self,
        *,
        database: Database,
        reports: ReportService,
        runner: JobRunner,
        redis_url: str | None = None,
        tick_seconds: float = 60.0,
        redis_factory: Callable[[str], Any] | None = None,
    ) -> None:
        self._db = database
        self._reports = reports
        self._runner = runner
        self._redis_url = redis_url
        self._tick_seconds = tick_seconds
        self._redis_factory = redis_factory
        self._stop = threading.Event()
        self._thread: threading.Thread | None = None
        self.last_tick_at: datetime | None = None
        self.fired_total = 0

    # ---- locking -----------------------------------------------------------------------

    def _redis(self) -> Any | None:
        if not self._redis_url:
            return None
        try:
            if self._redis_factory is not None:
                return self._redis_factory(self._redis_url)
            import redis

            return redis.Redis.from_url(self._redis_url, socket_connect_timeout=2, socket_timeout=2)
        except Exception as exc:  # a broken Redis must never stop the schedule
            log.warning("scheduler: redis unavailable (%s)", type(exc).__name__)
            return None

    def _claim_lock(self, schedule: ReportSchedule, slot: datetime) -> bool:
        """True when this worker owns the slot. Without Redis the DB claim below is the guard."""
        client = self._redis()
        if client is None:
            return True
        key = f"kio:sched:{schedule.id}:{slot.isoformat()}"
        try:
            return bool(client.set(key, "1", nx=True, ex=LOCK_TTL_SECONDS))
        except Exception as exc:
            log.warning(
                "scheduler: redis lock failed (%s) - falling back to the DB claim",
                type(exc).__name__,
            )
            return True

    @staticmethod
    def _claim_row(
        db: Session, schedule: ReportSchedule, expected: datetime, nxt: datetime
    ) -> bool:
        """Optimistic claim: only the worker that moves `next_run_at` forward runs the job."""
        result = db.execute(
            update(ReportSchedule)
            .where(ReportSchedule.id == schedule.id, ReportSchedule.next_run_at == expected)
            .values(
                next_run_at=nxt,
                last_run_at=datetime.now(UTC),
                runs_total=ReportSchedule.runs_total + 1,
            )
        )
        db.commit()
        return bool(int(getattr(result, "rowcount", 0) or 0))

    # ---- tick --------------------------------------------------------------------------

    def due(self, db: Session, now: datetime) -> list[ReportSchedule]:
        rows = list(
            db.execute(select(ReportSchedule).where(ReportSchedule.enabled.is_(True))).scalars()
        )
        return [s for s in rows if as_utc(s.next_run_at) <= now]

    def tick(self, db: Session, now: datetime | None = None) -> list[uuid.UUID]:
        """Fire every due schedule exactly once. Returns the schedule ids fired."""
        moment = as_utc(now or datetime.now(UTC))
        self.last_tick_at = moment
        fired: list[uuid.UUID] = []
        for schedule in self.due(db, moment):
            slot = as_utc(schedule.next_run_at)
            nxt = compute_next_run(
                moment, schedule.day_of_week, schedule.hour_utc, schedule.minute_utc
            )
            if not self._claim_lock(schedule, slot):
                log.info("scheduler: slot %s already claimed elsewhere", slot.isoformat())
                continue
            if not self._claim_row(db, schedule, schedule.next_run_at, nxt):
                continue
            if moment - slot > MISSED_RUN_GRACE:
                # the worker was asleep past the grace window: skip the stale slot, keep the cadence
                log.info("scheduler: skipping stale slot %s for %s", slot.isoformat(), schedule.id)
                continue
            try:
                self._enqueue(db, schedule, slot)
                fired.append(schedule.id)
                self.fired_total += 1
            except Exception as exc:
                log.exception("scheduler: could not enqueue schedule %s", schedule.id)
                schedule.last_status = "failed"
                schedule.last_error = f"{type(exc).__name__}: {exc}"[:500]
                schedule.runs_failed += 1
                db.commit()
        return fired

    def _enqueue(self, db: Session, schedule: ReportSchedule, slot: datetime) -> None:
        user = db.get(User, schedule.user_id)
        if user is None:
            raise LookupError("schedule owner no longer exists")
        job = JobService.create(
            db,
            user=user,
            kind="weekly_report",
            target_type="report_schedule",
            target_id=str(schedule.id),
            message="scheduled",
        )
        uid, rid, jid, sid = user.id, schedule.repo_id, job.id, schedule.id
        reports = self._reports

        async def body(session: Session) -> None:
            await reports.run_weekly(
                session,
                user_id=uid,
                repo_id=rid,
                job_id=jid,
                period_end=slot,
                source="scheduled",
                schedule_id=sid,
            )

        asyncio.run(self._runner.submit(job.id, body))

    # ---- thread ------------------------------------------------------------------------

    def start(self) -> None:
        if self._thread is not None:
            return
        self._stop.clear()
        self._thread = threading.Thread(target=self._loop, name="kio-scheduler", daemon=True)
        self._thread.start()
        log.info(
            "scheduler started (tick %.0fs, redis=%s)", self._tick_seconds, bool(self._redis_url)
        )

    def stop(self) -> None:
        self._stop.set()
        thread, self._thread = self._thread, None
        if thread is not None:
            thread.join(timeout=2)

    def _loop(self) -> None:
        while not self._stop.wait(self._tick_seconds):
            try:
                with self._db.session_scope() as session:
                    self.tick(session)
            except Exception:  # a bad tick must never kill the loop
                log.exception("scheduler tick failed")

    @property
    def status(self) -> str:
        return "running" if self._thread is not None and self._thread.is_alive() else "stopped"
