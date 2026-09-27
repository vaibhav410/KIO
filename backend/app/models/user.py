from __future__ import annotations

from datetime import datetime
from typing import TYPE_CHECKING

from sqlalchemy import String
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.models.base import Base, TimestampMixin, UUIDPrimaryKeyMixin, utcnow

if TYPE_CHECKING:
    from app.models.connection import Connection
    from app.models.github_connection import GitHubConnection
    from app.models.repository import Repository


class User(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    """A KIO user. Identity comes from Clerk; GitHub is a separate, optional connection."""

    __tablename__ = "users"

    clerk_user_id: Mapped[str] = mapped_column(String(128), unique=True, index=True, nullable=False)
    email: Mapped[str | None] = mapped_column(String(320), nullable=True)
    display_name: Mapped[str | None] = mapped_column(String(200), nullable=True)
    last_seen_at: Mapped[datetime] = mapped_column(default=utcnow, nullable=False)

    github_connection: Mapped[GitHubConnection | None] = relationship(
        back_populates="user", uselist=False, cascade="all, delete-orphan"
    )
    repositories: Mapped[list[Repository]] = relationship(
        back_populates="user", cascade="all, delete-orphan"
    )
    connections: Mapped[list[Connection]] = relationship(
        back_populates="user", cascade="all, delete-orphan"
    )
