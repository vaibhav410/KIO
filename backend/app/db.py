"""Database engine + session factory with the standard resilience path for Neon.

Neon's idle autosuspend is normal: the first connection after idle is slower, and the
retry-with-backoff below absorbs it. There is deliberately NO wake-up/keep-alive logic.
"""

from __future__ import annotations

import logging
from collections.abc import Iterator
from contextlib import contextmanager
from typing import Any

from sqlalchemy import create_engine, text
from sqlalchemy.engine import Connection, Engine
from sqlalchemy.exc import DBAPIError, OperationalError
from sqlalchemy.orm import Session
from sqlalchemy.pool import StaticPool

from app.core.config import Settings
from app.core.errors import DependencyUnavailable
from app.core.resilience import CircuitBreaker, CircuitOpenError, RetryPolicy, breakers, retry_sync

log = logging.getLogger(__name__)

_TRANSIENT_DB_ERRORS: tuple[type[BaseException], ...] = (OperationalError, DBAPIError)


def build_engine(settings: Settings) -> Engine:
    url = settings.database_url
    kwargs: dict[str, Any] = {"pool_pre_ping": True, "future": True}
    if settings.is_postgres:
        kwargs.update(
            pool_size=5,
            max_overflow=5,
            pool_recycle=300,
            pool_timeout=10,
            connect_args={"connect_timeout": 15, "application_name": "kio-backend"},
        )
    elif url.endswith(":memory:"):
        kwargs.update(connect_args={"check_same_thread": False}, poolclass=StaticPool)
    else:
        kwargs.update(connect_args={"check_same_thread": False})
    return create_engine(url, **kwargs)


class Database:
    def __init__(self, settings: Settings, engine: Engine | None = None) -> None:
        self.settings = settings
        self.engine = engine or build_engine(settings)
        self.breaker: CircuitBreaker = breakers.get(
            "database",
            failure_threshold=settings.db_breaker_failure_threshold,
            recovery_timeout=settings.db_breaker_recovery_seconds,
        )
        self.policy = RetryPolicy(
            attempts=settings.db_retry_attempts, base_delay=0.5, max_delay=6.0
        )

    def connect(self) -> Connection:
        """Acquire a connection through retry + breaker; degrade honestly if it cannot."""
        try:
            return retry_sync(
                self.engine.connect,
                policy=self.policy,
                retry_on=_TRANSIENT_DB_ERRORS,
                breaker=self.breaker,
            )
        except CircuitOpenError as exc:
            raise DependencyUnavailable(
                "database temporarily unavailable",
                details={
                    "dependency": "database",
                    "retry_after_seconds": round(exc.retry_after, 1),
                },
            ) from exc
        except _TRANSIENT_DB_ERRORS as exc:
            log.error("database connection failed after retries: %s", type(exc).__name__)
            raise DependencyUnavailable(
                "database temporarily unavailable", details={"dependency": "database"}
            ) from exc

    def session(self) -> Iterator[Session]:
        conn = self.connect()
        session = Session(bind=conn, expire_on_commit=False)
        try:
            yield session
        finally:
            session.close()
            conn.close()

    @contextmanager
    def session_scope(self) -> Iterator[Session]:
        """Standalone session for background work (jobs) - same retry/breaker path."""
        conn = self.connect()
        session = Session(bind=conn, expire_on_commit=False)
        try:
            yield session
        finally:
            session.close()
            conn.close()

    def ping(self) -> bool:
        try:
            with self.engine.connect() as conn:
                conn.execute(text("SELECT 1"))
            self.breaker.record_success()
            return True
        except Exception as exc:
            log.warning("database ping failed: %s", type(exc).__name__)
            return False

    def dispose(self) -> None:
        self.engine.dispose()
