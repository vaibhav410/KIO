"""Cached AI diagnosis of a failed Vercel deployment (KIO Deployment Failure Analysis).

Cached rather than recomputed on every page view: analysis costs an LLM call, and the same
failure is looked at repeatedly while someone fixes it. Keyed on the deployment id plus a
signature of the evidence itself (see services/deployment_analysis.py), so a deployment that
fails, gets a fresh commit, and fails differently gets a fresh analysis rather than a stale
cached one.
"""

from __future__ import annotations

import uuid

from sqlalchemy import String, Text, Uuid
from sqlalchemy.orm import Mapped, mapped_column

from app.models.base import Base, JSONType, TimestampMixin, UUIDPrimaryKeyMixin


class DeploymentAnalysis(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    __tablename__ = "deployment_analyses"

    user_id: Mapped[uuid.UUID] = mapped_column(Uuid, nullable=False, index=True)
    provider: Mapped[str] = mapped_column(String(32), nullable=False, default="vercel")
    deployment_id: Mapped[str] = mapped_column(String(120), nullable=False, index=True)
    # sha256 of the evidence KIO actually sent (error code/message/step + log tail). Two
    # analyses of the same deployment_id with different evidence get different rows, so a
    # retried build with a new error is never served the old diagnosis.
    failure_signature: Mapped[str] = mapped_column(String(64), nullable=False)

    # done | insufficient_evidence | failed - see DeploymentAnalysisService for what each means.
    status: Mapped[str] = mapped_column(String(24), nullable=False)
    category: Mapped[str | None] = mapped_column(String(40), nullable=True)
    summary: Mapped[str | None] = mapped_column(Text, nullable=True)
    likely_cause: Mapped[str | None] = mapped_column(Text, nullable=True)
    confidence: Mapped[str | None] = mapped_column(String(8), nullable=True)  # high|medium|low
    evidence_json: Mapped[list[str]] = mapped_column(JSONType, nullable=False, default=list)
    source_file: Mapped[str | None] = mapped_column(String(400), nullable=True)
    source_line: Mapped[int | None] = mapped_column(nullable=True)
    source_column: Mapped[int | None] = mapped_column(nullable=True)
    suggested_action: Mapped[str | None] = mapped_column(Text, nullable=True)
    related_files_json: Mapped[list[str]] = mapped_column(JSONType, nullable=False, default=list)

    model: Mapped[str | None] = mapped_column(String(100), nullable=True)
    prompt_version: Mapped[str | None] = mapped_column(String(40), nullable=True)
    llm_error: Mapped[str | None] = mapped_column(Text, nullable=True)

    def __repr__(self) -> str:  # pragma: no cover - debugging aid only
        return f"<DeploymentAnalysis {self.deployment_id} status={self.status}>"
