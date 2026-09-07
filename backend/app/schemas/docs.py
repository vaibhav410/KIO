"""API shapes for generated documentation, weekly reports and schedules (FR-E)."""

from __future__ import annotations

import uuid
from datetime import UTC, datetime
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, field_serializer

from app.models.docs import GeneratedDoc, WeeklyReport


def _utc(dt: datetime | None) -> datetime | None:
    """SQLite stores naive datetimes; Postgres returns aware ones. The API always emits UTC."""
    if dt is None:
        return None
    return dt.replace(tzinfo=UTC) if dt.tzinfo is None else dt.astimezone(UTC)


class GenerateDocsRequest(BaseModel):
    repo_id: uuid.UUID
    kind: Literal["readme", "api"] = "readme"


class DocOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    repo_id: uuid.UUID
    kind: str
    title: str
    status: str
    content_md: str
    sections: dict[str, Any] = Field(default_factory=dict)
    facts: dict[str, Any] | None = None
    model: str | None
    prompt_version: str | None
    llm_error: str | None
    tokens_prompt: int
    tokens_completion: int
    analysis_ref: str | None
    approved_at: datetime | None
    created_at: datetime

    @classmethod
    def from_model(cls, d: GeneratedDoc, *, with_facts: bool = False) -> DocOut:
        out = cls.model_validate(d)
        out.sections = d.sections_json or {}
        out.facts = d.facts_json if with_facts else None
        return out

    @field_serializer("approved_at", "created_at")
    def _serialize_utc(self, value: datetime | None) -> datetime | None:
        return _utc(value)


class DocListOut(BaseModel):
    items: list[DocOut]


class GenerateReportRequest(BaseModel):
    repo_id: uuid.UUID | None = None


class ReportOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    repo_id: uuid.UUID | None
    period_start: datetime
    period_end: datetime
    summary: str | None
    content_md: str
    metrics: dict[str, Any] = Field(default_factory=dict)
    narrative: dict[str, Any] | None = None
    model: str | None
    prompt_version: str | None
    llm_error: str | None
    github_error: str | None
    source: str
    schedule_id: uuid.UUID | None
    created_at: datetime

    @classmethod
    def from_model(cls, r: WeeklyReport, *, with_metrics: bool = True) -> ReportOut:
        out = cls.model_validate(r)
        out.metrics = (r.metrics_json or {}) if with_metrics else {}
        out.narrative = r.narrative_json
        return out

    @field_serializer("period_start", "period_end", "created_at")
    def _serialize_utc(self, value: datetime | None) -> datetime | None:
        return _utc(value)


class ReportListOut(BaseModel):
    items: list[ReportOut]


class CreateScheduleRequest(BaseModel):
    repo_id: uuid.UUID | None = None
    day_of_week: int = Field(default=0, ge=0, le=6)  # 0 = Monday
    hour_utc: int = Field(default=7, ge=0, le=23)
    minute_utc: int = Field(default=0, ge=0, le=59)


class UpdateScheduleRequest(BaseModel):
    enabled: bool | None = None
    day_of_week: int | None = Field(default=None, ge=0, le=6)
    hour_utc: int | None = Field(default=None, ge=0, le=23)
    minute_utc: int | None = Field(default=None, ge=0, le=59)


class ScheduleOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    repo_id: uuid.UUID | None
    enabled: bool
    day_of_week: int
    hour_utc: int
    minute_utc: int
    next_run_at: datetime
    last_run_at: datetime | None
    last_status: str | None
    last_error: str | None
    runs_total: int
    runs_failed: int
    created_at: datetime

    @field_serializer("next_run_at", "last_run_at", "created_at")
    def _serialize_utc(self, value: datetime | None) -> datetime | None:
        return _utc(value)


class ScheduleListOut(BaseModel):
    items: list[ScheduleOut]
    scheduler: str
    tick_seconds: float
