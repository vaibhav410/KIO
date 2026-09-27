from __future__ import annotations

import uuid
from datetime import datetime
from typing import TYPE_CHECKING

from sqlalchemy import Boolean, ForeignKey, String, Text, UniqueConstraint, Uuid
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.models.base import Base, TimestampMixin, UUIDPrimaryKeyMixin, utcnow

if TYPE_CHECKING:
    from app.models.user import User


class Connection(UUIDPrimaryKeyMixin, TimestampMixin, Base):
    """One connected third-party tool per user, per provider (Design §8.1).

    GitHub keeps its own table: it is the repository grant the whole product is built on,
    with its own OAuth flow and its own columns. Everything that comes after it - Slack
    first - is a connector: the same three columns for every tool, so adding Vercel or Jira
    later is a row, not a migration.

    `credentials_encrypted` holds a Fernet-encrypted JSON blob whose shape is the
    connector's business. It is never logged, never returned to the frontend and never sent
    to a model - the same rule the GitHub token lives under.
    """

    __tablename__ = "connections"
    __table_args__ = (UniqueConstraint("user_id", "provider", name="uq_connections_user_provider"),)

    user_id: Mapped[uuid.UUID] = mapped_column(
        Uuid, ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True
    )
    provider: Mapped[str] = mapped_column(String(32), nullable=False)
    credentials_encrypted: Mapped[str] = mapped_column(Text, nullable=False)
    # A short, non-secret description of where output goes - "#kio-reports", a project key -
    # so the UI can say what is connected without ever decrypting anything.
    target_label: Mapped[str | None] = mapped_column(String(120), nullable=True)
    enabled: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    connected_at: Mapped[datetime] = mapped_column(default=utcnow, nullable=False)
    last_used_at: Mapped[datetime | None] = mapped_column(nullable=True)
    last_status: Mapped[str | None] = mapped_column(String(16), nullable=True)
    last_error: Mapped[str | None] = mapped_column(String(300), nullable=True)

    # ADR-0015. How the credential was obtained: "oauth" (the Connect button) or "manual"
    # (a pasted webhook / token, kept for development and for rows created before OAuth).
    auth_method: Mapped[str] = mapped_column(String(16), nullable=False, default="manual")
    # active | pending_selection (authorised, nothing picked yet) | reauth_required
    # (the provider revoked or expired the credential - only reconnecting fixes it).
    status: Mapped[str] = mapped_column(String(24), nullable=False, default="active")
    # Who authorised: a Slack workspace, a Vercel team or personal account. Not secret.
    external_account_id: Mapped[str | None] = mapped_column(String(120), nullable=True)
    external_account_name: Mapped[str | None] = mapped_column(String(200), nullable=True)
    # What the user picked: a Slack channel, a Vercel project. The id is what KIO uses -
    # names change, ids do not. The name is only for display.
    selected_resource_id: Mapped[str | None] = mapped_column(String(120), nullable=True)
    selected_resource_name: Mapped[str | None] = mapped_column(String(200), nullable=True)

    user: Mapped[User] = relationship(back_populates="connections")
