from __future__ import annotations

import uuid
from datetime import datetime
from typing import Any

from pydantic import BaseModel, ConfigDict, Field

from app.models import PRFinding, PRReview


class ReviewRequest(BaseModel):
    repo_id: uuid.UUID
    pr_number: int = Field(gt=0)
    force: bool = False


class FindingOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    file_path: str
    line_number: int | None
    severity: str
    issue_type: str
    title: str
    explanation: dict[str, Any] = Field(validation_alias="explanation_json")
    evidence: list[str] = Field(default_factory=list)
    suggested_fix: str | None
    needs_verification: bool
    status: str
    created_at: datetime
    end_line: int | None = None
    fixed_code: str | None = None
    source: str = "ai"
    rule: str | None = None
    start_line: int | None = None
    problematic_code: str | None = None

    @classmethod
    def from_model(cls, f: PRFinding) -> FindingOut:
        out = cls.model_validate(f)
        ctx = f.context_json or {}
        out.evidence = list(ctx.get("evidence", []))
        out.source = str(ctx.get("source") or "ai")
        out.rule = ctx.get("rule")
        out.start_line = f.line_number
        out.end_line = f.end_line or f.line_number
        out.problematic_code = ctx.get("problematic_code")
        return out


class ReviewOut(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: uuid.UUID
    repo_id: uuid.UUID
    pr_number: int | None
    target_kind: str = "pr"
    scope: dict[str, Any] | None = Field(default=None, validation_alias="scope_json")
    pr_title: str | None
    pr_url: str | None
    head_sha: str | None
    status: str
    summary: str | None
    model: str | None
    prompt_version: str | None
    context_quality: str | None
    tokens_prompt: int
    tokens_completion: int
    dropped_findings: int
    approved_at: datetime | None
    posted_at: datetime | None
    posted_comment_url: str | None
    created_at: datetime
    findings: list[FindingOut] = Field(default_factory=list)
    counts: dict[str, int] = Field(default_factory=dict)
    context: dict[str, Any] | None = None
    llm_error: str | None = None
    static_findings: int = 0
    verdict: str = ""
    testing: str = ""
    positives: list[str] = Field(default_factory=list)

    @classmethod
    def from_model(
        cls, r: PRReview, *, with_findings: bool = True, with_context: bool = False
    ) -> ReviewOut:
        out = cls.model_validate(r)
        findings = [FindingOut.from_model(f) for f in r.findings] if with_findings else []
        out.findings = findings
        counts = {
            "CRITICAL": 0,
            "HIGH": 0,
            "MEDIUM": 0,
            "LOW": 0,
            "INFO": 0,
            "needs_verification": 0,
            "total": len(r.findings),
        }
        for f in r.findings:
            counts[f.severity] = counts.get(f.severity, 0) + 1
            if f.needs_verification:
                counts["needs_verification"] += 1
        out.counts = counts
        meta = r.ai_comments_json or {}
        out.llm_error = meta.get("llm_error")
        out.static_findings = int(meta.get("static_findings", 0) or 0)
        out.verdict = str(meta.get("verdict") or "")
        out.testing = str(meta.get("testing") or "")
        out.positives = list(meta.get("positives") or [])
        if with_context:
            out.context = (r.ai_comments_json or {}).get("context")
        return out


class ReviewListOut(BaseModel):
    items: list[ReviewOut]
    stats: dict[str, int]


class FindingStatusRequest(BaseModel):
    status: str = Field(pattern="^(open|needs_verification|resolved|dismissed)$")


class ReviewFileOut(BaseModel):
    path: str
    status: str
    additions: int = 0
    deletions: int = 0
    patch: str | None = None
    content: str | None = None
    truncated: bool = False
    binary: bool = False
    size: int = 0
    html_url: str | None = None


class ReviewFilesOut(BaseModel):
    ref: str
    source: str  # pr | compare | files
    repo_html_url: str | None = None
    items: list[ReviewFileOut]


class RepoReviewRequest(BaseModel):
    mode: str = Field(default="auto", pattern="^(auto|changes|files)$")
    paths: list[str] = Field(default_factory=list, max_length=40)
    commits: int = Field(default=20, ge=1, le=50)


class HotspotOut(BaseModel):
    path: str
    score: float
    size: int
    reason: str


class HotspotsOut(BaseModel):
    items: list[HotspotOut]
    max_files: int


class PullOut(BaseModel):
    number: int
    title: str
    author: str | None = None
    head_sha: str | None = None
    updated_at: str | None = None
    html_url: str | None = None
    draft: bool = False
    changed_files: int | None = None
    latest_review_id: uuid.UUID | None = None
    latest_review_status: str | None = None
