from __future__ import annotations

import uuid
from datetime import datetime
from typing import TYPE_CHECKING, Any

from sqlalchemy import BigInteger, Boolean, ForeignKey, String, Text, UniqueConstraint, Uuid
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.models.base import Base, TimestampMixin, UUIDPrimaryKeyMixin

if TYPE_CHECKING:
    from app.models.user import User


class Repository(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    """A GitHub repository connected to KIO by a user (PRD 6.3 `repositories`)."""

    __tablename__ = "repositories"
    __table_args__ = (UniqueConstraint("user_id", "github_repo_id", name="uq_repo_user_github"),)

    user_id: Mapped[uuid.UUID] = mapped_column(
        Uuid, ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True
    )
    github_repo_id: Mapped[int] = mapped_column(BigInteger, nullable=False)
    owner: Mapped[str] = mapped_column(String(100), nullable=False)
    name: Mapped[str] = mapped_column(String(200), nullable=False)
    full_name: Mapped[str] = mapped_column(String(300), nullable=False, index=True)
    private: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    default_branch: Mapped[str] = mapped_column(String(200), nullable=False, default="main")
    html_url: Mapped[str] = mapped_column(String(500), nullable=False)
    description: Mapped[str | None] = mapped_column(Text, nullable=True)
    language: Mapped[str | None] = mapped_column(String(100), nullable=True)

    analysis_json: Mapped[dict[str, Any] | None] = mapped_column(nullable=True)
    analysis_status: Mapped[str] = mapped_column(String(32), nullable=False, default="none")
    analysis_error: Mapped[str | None] = mapped_column(Text, nullable=True)
    mind_map_data: Mapped[dict[str, Any] | None] = mapped_column(nullable=True)
    analysis_ref: Mapped[str | None] = mapped_column(String(64), nullable=True)
    last_synced_at: Mapped[datetime | None] = mapped_column(nullable=True)

    user: Mapped[User] = relationship(back_populates="repositories")
