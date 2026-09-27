"""Connected tools: store credentials, prove they work, push KIO output out (Design §8).

The credential blob is Fernet-encrypted with the same key and the same rules as the GitHub
token: never logged, never returned to the frontend, never sent to a model. Only the
non-secret `target_label` ("KIO · #kio-reports") ever reaches the UI.
"""

from __future__ import annotations

import json
import logging
from datetime import UTC, datetime
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.crypto import TokenCipher
from app.models import Connection, User
from app.services import audit
from app.services.connectors.base import (
    Connector,
    ConnectorError,
    Deployment,
    Notification,
    NotifyingConnector,
    PullingConnector,
)
from app.services.connectors.slack import SlackConnector
from app.services.connectors.vercel import VercelConnector

log = logging.getLogger(__name__)


class ConnectionService:
    def __init__(self, cipher: TokenCipher, *, connectors: dict[str, Connector] | None = None):
        self._cipher = cipher
        self._connectors: dict[str, Connector] = connectors or {
            "slack": SlackConnector(),
            "vercel": VercelConnector(),
        }

    def register(self, provider: str, connector: Connector) -> None:
        """Swap an adapter in. Used by tests to keep the network out of them."""
        self._connectors[provider] = connector

    # ------------------------------------------------------------------ reads
    def connector(self, provider: str) -> Connector:
        try:
            return self._connectors[provider]
        except KeyError:
            raise ConnectorError(f"KIO has no {provider} connector.") from None

    def get(self, db: Session, user: User, provider: str) -> Connection | None:
        return db.execute(
            select(Connection).where(Connection.user_id == user.id, Connection.provider == provider)
        ).scalar_one_or_none()

    def list_for(self, db: Session, user: User) -> list[Connection]:
        return list(
            db.execute(select(Connection).where(Connection.user_id == user.id)).scalars().all()
        )

    # ------------------------------------------------------------------ writes
    async def connect(
        self, db: Session, user: User, provider: str, credentials: dict[str, str]
    ) -> Connection:
        """Verify first, store second: a connection that never worked is never saved."""
        connector = self.connector(provider)
        label = await connector.verify(credentials)

        row = self.get(db, user, provider)
        blob = self._cipher.encrypt(json.dumps(credentials))
        if row is None:
            row = Connection(user_id=user.id, provider=provider, credentials_encrypted=blob)
            db.add(row)
        else:
            row.credentials_encrypted = blob
        row.target_label = label
        row.enabled = True
        row.last_status = "ok"
        row.last_error = None
        row.connected_at = datetime.now(UTC).replace(tzinfo=None)
        audit.record(
            db,
            action=f"{provider}.connected",
            actor_user_id=user.id,
            target_type="connection",
            target_id=provider,
            metadata={"target": label},
        )
        db.commit()
        db.refresh(row)
        return row

    def disconnect(self, db: Session, user: User, provider: str) -> bool:
        row = self.get(db, user, provider)
        if row is None:
            return False
        db.delete(row)
        audit.record(
            db,
            action=f"{provider}.disconnected",
            actor_user_id=user.id,
            target_type="connection",
            target_id=provider,
        )
        db.commit()
        return True

    # ------------------------------------------------------------------ outbound
    async def notify(self, db: Session, user: User, provider: str, note: Notification) -> bool:
        """Best effort. A dead Slack must never take a report generation down with it."""
        row = self.get(db, user, provider)
        if row is None or not row.enabled:
            return False
        connector = self.connector(provider)
        if not isinstance(connector, NotifyingConnector):
            return False
        credentials = json.loads(self._cipher.decrypt(row.credentials_encrypted))
        now = datetime.now(UTC).replace(tzinfo=None)
        try:
            await connector.notify(credentials, note)
        except ConnectorError as exc:
            row.last_status = "failed"
            row.last_error = str(exc)[:300]
            row.last_used_at = now
            db.commit()
            log.warning("%s notify failed for user %s: %s", provider, user.id, exc)
            return False
        row.last_status = "ok"
        row.last_error = None
        row.last_used_at = now
        db.commit()
        return True

    async def send_test(self, db: Session, user: User, provider: str) -> None:
        """Explicit 'does this work' from the settings page. Raises ConnectorError."""
        row = self.get(db, user, provider)
        if row is None:
            raise ConnectorError(f"{provider} is not connected.")
        credentials = json.loads(self._cipher.decrypt(row.credentials_encrypted))
        note = Notification(
            title="Test message from KIO",
            text="If you can read this, KIO can reach this channel.",
            context="Sent from Settings → Integrations",
        )
        connector = self.connector(provider)
        if not isinstance(connector, NotifyingConnector):
            raise ConnectorError(f"{provider} does not send messages.")
        try:
            await connector.notify(credentials, note)
        except ConnectorError as exc:
            row.last_status = "failed"
            row.last_error = str(exc)[:300]
            db.commit()
            raise
        row.last_status = "ok"
        row.last_error = None
        row.last_used_at = datetime.now(UTC).replace(tzinfo=None)
        db.commit()

    # ------------------------------------------------------------------ inbound
    async def deployments(
        self, db: Session, user: User, *, since: datetime, until: datetime
    ) -> tuple[dict[str, Any] | None, str | None]:
        """What shipped in the window, summarised for a report. Never raises.

        Returns (summary, error). Both are None when nothing is connected, which is how a
        report says "no deploy data" without implying anything went wrong.
        """
        row = self.get(db, user, "vercel")
        if row is None or not row.enabled:
            return None, None
        connector = self.connector("vercel")
        if not isinstance(connector, PullingConnector):
            return None, None
        credentials = json.loads(self._cipher.decrypt(row.credentials_encrypted))
        now = datetime.now(UTC).replace(tzinfo=None)
        try:
            found = await connector.sync(credentials, since=since, until=until)
        except ConnectorError as exc:
            row.last_status = "failed"
            row.last_error = str(exc)[:300]
            row.last_used_at = now
            db.commit()
            log.warning("vercel sync failed for user %s: %s", user.id, exc)
            return None, str(exc)
        row.last_status = "ok"
        row.last_error = None
        row.last_used_at = now
        db.commit()
        return summarise_deployments(found, credentials.get("project", "")), None


def summarise_deployments(found: list[Deployment], project: str) -> dict[str, Any]:
    """Counts a report can print, plus the failures worth naming."""
    builds = [d.build_seconds for d in found if d.build_seconds is not None and d.succeeded]
    failed = [d for d in found if d.state in ("ERROR", "CANCELED")]
    production = [d for d in found if d.environment == "production"]
    return {
        "project": project,
        "total": len(found),
        "production": len(production),
        "preview": len(found) - len(production),
        "succeeded": sum(1 for d in found if d.succeeded),
        "failed": len(failed),
        "avg_build_seconds": round(sum(builds) / len(builds)) if builds else None,
        "failures": [
            {
                "ref": d.commit_ref,
                "message": d.commit_message,
                "environment": d.environment,
                "url": d.inspector_url,
            }
            for d in failed[:5]
        ],
        "last_production": (
            {
                "state": production[0].state,
                "at": production[0].created_at.isoformat(),
                "message": production[0].commit_message,
                "url": production[0].url,
            }
            if production
            else None
        ),
    }
