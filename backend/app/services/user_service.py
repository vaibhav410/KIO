from __future__ import annotations

from datetime import UTC, datetime

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.auth import SessionClaims
from app.models import User


def get_or_create_from_claims(db: Session, claims: SessionClaims) -> User:
    """Upsert the KIO user for a verified Clerk session (FR-A1)."""
    user = db.execute(select(User).where(User.clerk_user_id == claims.sub)).scalar_one_or_none()
    now = datetime.now(UTC)
    if user is None:
        user = User(clerk_user_id=claims.sub, last_seen_at=now)
        db.add(user)
        db.commit()
        db.refresh(user)
        return user
    # Touch last_seen at most once per minute to keep write volume low on the free tier.
    last_seen = (
        user.last_seen_at if user.last_seen_at.tzinfo else user.last_seen_at.replace(tzinfo=UTC)
    )
    if (now - last_seen).total_seconds() > 60:
        user.last_seen_at = now
        db.commit()
    return user
