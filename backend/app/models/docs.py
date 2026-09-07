"""Generated documentation (FR-E1), weekly reports (FR-E2) and their schedules (FR-E4)."""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import Any

from sqlalchemy import Boolean, ForeignKey, Integer, String, Text, Uuid
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base, TimestampMixin, UUIDPrimaryKeyMixin


class GeneratedDoc(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    """A README / API reference built from `analysis_json`. Draft until a human approves it."""

    __tablename__ = "generated_docs"

    repo_id: Mapped[uuid.UUID] = mapped_column(
        Uuid, ForeignKey("repositories.id", ondelete="CASCADE"), nullable=False, index=True
    )
    user_id: Mapped[uuid.UUID] = mapped_column(Uuid, nullable=False, index=True)
    kind: Mapped[str] = mapped_column(String(16), nullable=False)  # readme | api
    title: Mapped[str] = mapped_column(String(300), nullable=False)
    content_md: Mapped[str] = mapped_column(Text, nullable=False, default="")
    sections_json: Mapped[dict[str, Any]] = mapped_column(nullable=False, default=dict)
    facts_json: Mapped[dict[str, Any]] = mapped_column(nullable=False, default=dict)
    status: Mapped[str] = mapped_column(String(16), nullable=False, default="draft")
    model: Mapped[str | None] = mapped_column(String(100), nullable=True)
    prompt_version: Mapped[str | None] = mapped_column(String(40), nullable=True)
    llm_error: Mapped[str | None] = mapped_column(Text, nullable=True)
    tokens_prompt: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    tokens_completion: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    analysis_ref: Mapped[str | None] = mapped_column(String(200), nullable=True)
    approved_at: Mapped[datetime | None] = mapped_column(nullable=True)


class WeeklyReport(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    """One engineering week: counted from KIO's own records plus GitHub activity."""

    __tablename__ = "weekly_reports"

    user_id: Mapped[uuid.UUID] = mapped_column(Uuid, nullable=False, index=True)
    repo_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid, ForeignKey("repositories.id", ondelete="CASCADE"), nullable=True, index=True
    )
    period_start: Mapped[datetime] = mapped_column(nullable=False)
    period_end: Mapped[datetime] = mapped_column(nullable=False)
    summary: Mapped[str | None] = mapped_column(Text, nullable=True)
    metrics_json: Mapped[dict[str, Any]] = mapped_column(nullable=False, default=dict)
    narrative_json: Mapped[dict[str, Any] | None] = mapped_column(nullable=True)
    content_md: Mapped[str] = mapped_column(Text, nullable=False, default="")
    model: Mapped[str | None] = mapped_column(String(100), nullable=True)
    prompt_version: Mapped[str | None] = mapped_column(String(40), nullable=True)
    llm_error: Mapped[str | None] = mapped_column(Text, nullable=True)
    github_error: Mapped[str | None] = mapped_column(Text, nullable=True)
    source: Mapped[str] = mapped_column(String(16), nullable=False, default="manual")
    schedule_id: Mapped[uuid.UUID | None] = mapped_column(Uuid, nullable=True)


class ReportSchedule(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    """Redis-backed cron entry (FR-E4). `next_run_at` is the single source of truth for
    when the scheduler fires; the Redis lock only prevents two workers firing the same slot."""

    __tablename__ = "report_schedules"

    user_id: Mapped[uuid.UUID] = mapped_column(Uuid, nullable=False, index=True)
    repo_id: Mapped[uuid.UUID | None] = mapped_column(
        Uuid, ForeignKey("repositories.id", ondelete="CASCADE"), nullable=True
    )
    enabled: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    day_of_week: Mapped[int] = mapped_column(Integer, nullable=False, default=0)  # 0=Monday
    hour_utc: Mapped[int] = mapped_column(Integer, nullable=False, default=7)
    minute_utc: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    next_run_at: Mapped[datetime] = mapped_column(nullable=False, index=True)
    last_run_at: Mapped[datetime | None] = mapped_column(nullable=True)
    last_status: Mapped[str | None] = mapped_column(String(16), nullable=True)
    last_error: Mapped[str | None] = mapped_column(Text, nullable=True)
    runs_total: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    runs_failed: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
