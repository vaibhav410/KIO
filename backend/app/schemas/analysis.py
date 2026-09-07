from __future__ import annotations

import uuid
from datetime import datetime
from typing import Any

from pydantic import BaseModel, ConfigDict, Field

from app.models import Job


class JobOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    kind: str
    status: str
    progress: int
    message: str | None = None
    target_type: str | None = None
    target_id: str | None = None
    result: dict[str, Any] | None = Field(default=None, validation_alias="result_json")
    error: str | None = None
    created_at: datetime
    started_at: datetime | None = None
    finished_at: datetime | None = None

    @classmethod
    def from_model(cls, job: Job) -> JobOut:
        return cls.model_validate(job)


class AnalysisSummaryOut(BaseModel):
    repo_id: uuid.UUID
    status: str
    error: str | None = None
    ref: str | None = None
    generated_at: str | None = None
    last_synced_at: datetime | None = None
    stats: dict[str, Any] | None = None
    test_command: str | None = None
    test_command_source: str | None = None
    key_files: list[str] = Field(default_factory=list)
    routes: list[dict[str, Any]] = Field(default_factory=list)
    caps: dict[str, Any] | None = None
    roles: dict[str, int] = Field(default_factory=dict)
    top_dirs: list[dict[str, Any]] = Field(default_factory=list)
    mind_map: dict[str, Any] | None = None
    analysis: dict[str, Any] | None = None  # only with ?full=true


class ContextRequest(BaseModel):
    repo_id: uuid.UUID
    pr_number: int = Field(gt=0)
