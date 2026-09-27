from __future__ import annotations

from datetime import datetime

from pydantic import BaseModel

from app.models import Connection


class ConnectionOut(BaseModel):
    """What the browser is allowed to know: where output goes, and whether it worked.

    No credential, and no part of one, is ever in this shape.
    """

    provider: str
    target_label: str | None
    enabled: bool
    connected_at: datetime
    last_used_at: datetime | None
    last_status: str | None
    last_error: str | None

    @classmethod
    def from_model(cls, row: Connection) -> ConnectionOut:
        return cls(
            provider=row.provider,
            target_label=row.target_label,
            enabled=row.enabled,
            connected_at=row.connected_at,
            last_used_at=row.last_used_at,
            last_status=row.last_status,
            last_error=row.last_error,
        )


class ConnectionsOut(BaseModel):
    connections: list[ConnectionOut]
