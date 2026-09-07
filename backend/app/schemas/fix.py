"""API shapes for proposed fixes and verification results (FR-D)."""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import Any

from pydantic import BaseModel, ConfigDict, Field

from app.models.fix import ProposedFix, VerificationResult


class GenerateFixRequest(BaseModel):
    finding_id: uuid.UUID


class VerificationOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    verdict: str
    stages: list[dict[str, Any]] = Field(default_factory=list)
    test_command: str | None
    baseline: dict[str, Any] | None = None
    after: dict[str, Any] | None = None
    regressions: list[str] = Field(default_factory=list)
    comparison: dict[str, Any] | None = None
    rereview: dict[str, Any] | None = None
    output: str
    workspace_id: str | None
    duration_ms: int
    created_at: datetime

    @classmethod
    def from_model(cls, v: VerificationResult) -> VerificationOut:
        return cls(
            id=v.id,
            verdict=v.verdict,
            stages=list((v.stages_json or {}).get("stages", [])),
            test_command=v.test_command,
            baseline=v.baseline_json,
            after=v.after_json,
            regressions=list((v.regressions_json or {}).get("items", [])),
            comparison=(v.regressions_json or {}).get("comparison"),
            rereview=v.rereview_json,
            output=v.output[-20_000:],
            workspace_id=v.workspace_id,
            duration_ms=v.duration_ms,
            created_at=v.created_at,
        )


class FixOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    finding_id: uuid.UUID
    review_id: uuid.UUID
    status: str
    diff: str
    affected_files: list[str] = Field(default_factory=list)
    rationale: str | None
    tests_note: str | None = None
    apply_clean: bool
    apply_error: str | None
    model: str | None
    prompt_version: str | None
    tokens_prompt: int
    tokens_completion: int
    base_ref: str | None
    head_sha: str | None
    accepted_at: datetime | None
    rejected_at: datetime | None
    pushed_branch: str | None
    pushed_commit_sha: str | None
    pushed_pr_url: str | None
    pushed_at: datetime | None
    created_at: datetime
    verifications: list[VerificationOut] = Field(default_factory=list)
    latest_verdict: str | None = None

    @classmethod
    def from_model(cls, f: ProposedFix) -> FixOut:
        out = cls.model_validate(f)
        out.affected_files = f.affected_files
        out.tests_note = (f.edits_json or {}).get("tests_note")
        out.verifications = [VerificationOut.from_model(v) for v in f.verifications]
        out.latest_verdict = f.verifications[-1].verdict if f.verifications else None
        return out


class FixListOut(BaseModel):
    items: list[FixOut]
