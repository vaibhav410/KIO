from __future__ import annotations

import uuid
from datetime import datetime
from typing import TYPE_CHECKING, Any

from sqlalchemy import ForeignKey, Integer, String, Text, Uuid
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.models.base import Base, UUIDPrimaryKeyMixin, utcnow

if TYPE_CHECKING:
    pass


class PublicRepoAnalysis(UUIDPrimaryKeyMixin, Base):
    """Cached analysis of a public GitHub repository (PRD 6.3 `public_repo_analysis`)."""

    __tablename__ = "public_repo_analysis"

    repo_url: Mapped[str] = mapped_column(String(300), unique=True, nullable=False)
    owner: Mapped[str] = mapped_column(String(100), nullable=False)
    name: Mapped[str] = mapped_column(String(200), nullable=False)
    structure_json: Mapped[dict[str, Any]] = mapped_column(nullable=False)
    mind_map_data: Mapped[dict[str, Any]] = mapped_column(nullable=False)
    cached_at: Mapped[datetime] = mapped_column(default=utcnow, nullable=False, index=True)

    opportunities: Mapped[list[ContributionOpportunity]] = relationship(
        back_populates="analysis",
        cascade="all, delete-orphan",
        order_by="ContributionOpportunity.number",
    )


class ContributionOpportunity(UUIDPrimaryKeyMixin, Base):
    """An open issue classified by difficulty (PRD 6.3 `contribution_opportunities`)."""

    __tablename__ = "contribution_opportunities"

    public_repo_id: Mapped[uuid.UUID] = mapped_column(
        Uuid, ForeignKey("public_repo_analysis.id", ondelete="CASCADE"), nullable=False, index=True
    )
    number: Mapped[int] = mapped_column(Integer, nullable=False)
    title: Mapped[str] = mapped_column(String(500), nullable=False)
    issue_url: Mapped[str] = mapped_column(String(500), nullable=False)
    difficulty: Mapped[str] = mapped_column(String(20), nullable=False, index=True)
    skills_tags: Mapped[dict[str, Any] | None] = mapped_column(nullable=True)  # {"tags": [...]}
    labels: Mapped[dict[str, Any] | None] = mapped_column(nullable=True)  # {"labels": [...]}
    reason: Mapped[str | None] = mapped_column(Text, nullable=True)
    comments: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    created_at_github: Mapped[datetime | None] = mapped_column(nullable=True)
    #: First part of the issue body, kept so guidance (FR-F6) costs no extra GitHub call.
    body_excerpt: Mapped[str | None] = mapped_column(Text, nullable=True)
    #: Rendered contribution guidance, cached per issue (FR-F6).
    guidance_json: Mapped[dict[str, Any] | None] = mapped_column(nullable=True)

    analysis: Mapped[PublicRepoAnalysis] = relationship(back_populates="opportunities")
