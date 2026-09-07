"""Proposed fixes (FR-D1/D2) and their verification runs (FR-D3/D4)."""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import Any

from sqlalchemy import Boolean, ForeignKey, Integer, String, Text, Uuid
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.models.base import Base, TimestampMixin, UUIDPrimaryKeyMixin

#: Column width for a verdict label. Comfortably wider than the longest verdict
#: (PASS_WITH_PRE_EXISTING_FAILURES, 31 chars) so adding one needs no migration.
VERDICT_MAX_LENGTH = 48


class ProposedFix(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    """A user-triggered, AI-generated patch for one finding. Status is the human gate:
    draft -> verified -> accepted|rejected -> pushed (ADR-0006, only to a kio/fix-* branch)."""

    __tablename__ = "proposed_fixes"

    finding_id: Mapped[uuid.UUID] = mapped_column(
        Uuid, ForeignKey("pr_findings.id", ondelete="CASCADE"), nullable=False, index=True
    )
    review_id: Mapped[uuid.UUID] = mapped_column(
        Uuid, ForeignKey("pr_reviews.id", ondelete="CASCADE"), nullable=False, index=True
    )
    repo_id: Mapped[uuid.UUID] = mapped_column(Uuid, nullable=False)
    user_id: Mapped[uuid.UUID] = mapped_column(Uuid, nullable=False, index=True)
    status: Mapped[str] = mapped_column(String(16), nullable=False, default="draft")
    diff: Mapped[str] = mapped_column(Text, nullable=False, default="")
    edits_json: Mapped[dict[str, Any]] = mapped_column(nullable=False, default=dict)
    affected_json: Mapped[dict[str, Any]] = mapped_column(nullable=False, default=dict)
    rationale: Mapped[str | None] = mapped_column(Text, nullable=True)
    apply_clean: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    apply_error: Mapped[str | None] = mapped_column(Text, nullable=True)
    model: Mapped[str | None] = mapped_column(String(100), nullable=True)
    prompt_version: Mapped[str | None] = mapped_column(String(40), nullable=True)
    tokens_prompt: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    tokens_completion: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    base_ref: Mapped[str | None] = mapped_column(String(200), nullable=True)
    head_sha: Mapped[str | None] = mapped_column(String(64), nullable=True)
    accepted_at: Mapped[datetime | None] = mapped_column(nullable=True)
    rejected_at: Mapped[datetime | None] = mapped_column(nullable=True)
    pushed_branch: Mapped[str | None] = mapped_column(String(200), nullable=True)
    pushed_commit_sha: Mapped[str | None] = mapped_column(String(64), nullable=True)
    pushed_pr_url: Mapped[str | None] = mapped_column(String(500), nullable=True)
    pushed_at: Mapped[datetime | None] = mapped_column(nullable=True)

    verifications: Mapped[list[VerificationResult]] = relationship(
        back_populates="fix",
        cascade="all, delete-orphan",
        order_by="VerificationResult.created_at",
    )

    @property
    def affected_files(self) -> list[str]:
        return list((self.affected_json or {}).get("files", []))


class VerificationResult(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    """One run of the nine-stage pipeline (AI Engine Spec §4). Complete enough to reconstruct
    the run without re-running it (§4.4)."""

    __tablename__ = "verification_results"

    fix_id: Mapped[uuid.UUID] = mapped_column(
        Uuid, ForeignKey("proposed_fixes.id", ondelete="CASCADE"), nullable=False, index=True
    )
    #: Widest value is PASS_WITH_PRE_EXISTING_FAILURES (31 chars) - see VERDICT_MAX_LENGTH.
    verdict: Mapped[str] = mapped_column(String(VERDICT_MAX_LENGTH), nullable=False)
    stages_json: Mapped[dict[str, Any]] = mapped_column(nullable=False, default=dict)
    test_command: Mapped[str | None] = mapped_column(String(300), nullable=True)
    baseline_json: Mapped[dict[str, Any] | None] = mapped_column(nullable=True)
    after_json: Mapped[dict[str, Any] | None] = mapped_column(nullable=True)
    regressions_json: Mapped[dict[str, Any]] = mapped_column(nullable=False, default=dict)
    rereview_json: Mapped[dict[str, Any] | None] = mapped_column(nullable=True)
    output: Mapped[str] = mapped_column(Text, nullable=False, default="")
    workspace_id: Mapped[str | None] = mapped_column(String(64), nullable=True)
    duration_ms: Mapped[int] = mapped_column(Integer, nullable=False, default=0)

    fix: Mapped[ProposedFix] = relationship(back_populates="verifications")
