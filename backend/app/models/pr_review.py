from __future__ import annotations

import uuid
from datetime import datetime
from typing import Any

from sqlalchemy import Boolean, ForeignKey, Integer, String, Text, Uuid
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.models.base import Base, TimestampMixin, UUIDPrimaryKeyMixin


class PRReview(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    """AI review draft for a pull request (PRD 6.3 `pr_reviews`). Status is the approval gate."""

    __tablename__ = "pr_reviews"

    repo_id: Mapped[uuid.UUID] = mapped_column(
        Uuid, ForeignKey("repositories.id", ondelete="CASCADE"), nullable=False, index=True
    )
    user_id: Mapped[uuid.UUID] = mapped_column(Uuid, nullable=False, index=True)
    pr_number: Mapped[int | None] = mapped_column(Integer, nullable=True)
    target_kind: Mapped[str] = mapped_column(String(8), nullable=False, default="pr")
    scope_json: Mapped[dict[str, Any] | None] = mapped_column(nullable=True)
    pr_title: Mapped[str | None] = mapped_column(String(500), nullable=True)
    pr_url: Mapped[str | None] = mapped_column(String(500), nullable=True)
    head_sha: Mapped[str | None] = mapped_column(String(64), nullable=True)
    status: Mapped[str] = mapped_column(String(16), nullable=False, default="draft", index=True)
    summary: Mapped[str | None] = mapped_column(Text, nullable=True)
    ai_comments_json: Mapped[dict[str, Any]] = mapped_column(nullable=False, default=dict)
    model: Mapped[str | None] = mapped_column(String(100), nullable=True)
    prompt_version: Mapped[str | None] = mapped_column(String(40), nullable=True)
    context_quality: Mapped[str | None] = mapped_column(String(16), nullable=True)
    tokens_prompt: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    tokens_completion: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    dropped_findings: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    approved_at: Mapped[datetime | None] = mapped_column(nullable=True)
    posted_at: Mapped[datetime | None] = mapped_column(nullable=True)
    posted_comment_url: Mapped[str | None] = mapped_column(String(500), nullable=True)

    findings: Mapped[list[PRFinding]] = relationship(
        back_populates="review", cascade="all, delete-orphan", order_by="PRFinding.created_at"
    )


class PRFinding(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    """One evidence-based functional finding (PRD 6.3 `pr_findings`)."""

    __tablename__ = "pr_findings"

    pr_review_id: Mapped[uuid.UUID] = mapped_column(
        Uuid, ForeignKey("pr_reviews.id", ondelete="CASCADE"), nullable=False, index=True
    )
    file_path: Mapped[str] = mapped_column(String(500), nullable=False)
    line_number: Mapped[int | None] = mapped_column(Integer, nullable=True)
    end_line: Mapped[int | None] = mapped_column(Integer, nullable=True)
    severity: Mapped[str] = mapped_column(String(8), nullable=False, index=True)
    issue_type: Mapped[str] = mapped_column(String(64), nullable=False)
    title: Mapped[str] = mapped_column(String(300), nullable=False)
    explanation_json: Mapped[dict[str, Any]] = mapped_column(nullable=False, default=dict)
    context_json: Mapped[dict[str, Any] | None] = mapped_column(nullable=True)
    suggested_fix: Mapped[str | None] = mapped_column(Text, nullable=True)
    fixed_code: Mapped[str | None] = mapped_column(Text, nullable=True)
    needs_verification: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    status: Mapped[str] = mapped_column(String(24), nullable=False, default="open", index=True)

    review: Mapped[PRReview] = relationship(back_populates="findings")
