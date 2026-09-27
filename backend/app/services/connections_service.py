"""Connected tools: store credentials, prove they work, push KIO output out (Design §8).

The credential blob is Fernet-encrypted with the same key and the same rules as the GitHub
token: never logged, never returned to the frontend, never sent to a model. Only
non-secret fields - the workspace or account name, the picked channel or project - ever
reach the UI.

A connection is in one of three states (ADR-0015):

* ``active`` - usable.
* ``pending_selection`` - authorised through OAuth, but no channel or project picked yet.
  Nothing is sent or read on its behalf until the user picks one.
* ``reauth_required`` - the provider revoked or expired the credential. Retrying cannot fix
  that, so KIO stops trying and the UI asks the user to reconnect.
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
    ConnectorAuthError,
    ConnectorError,
    Deployment,
    Notification,
    NotifyingConnector,
    PullingConnector,
    Resource,
)
from app.services.connectors.slack import SlackConnector
from app.services.connectors.vercel import VercelConnector

log = logging.getLogger(__name__)

ACTIVE = "active"
PENDING = "pending_selection"
REAUTH = "reauth_required"


def _now() -> datetime:
    return datetime.now(UTC).replace(tzinfo=None)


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

    # ------------------------------------------------------------------ credentials
    def _credentials(self, row: Connection) -> dict[str, str]:
        data: dict[str, str] = json.loads(self._cipher.decrypt(row.credentials_encrypted))
        return data

    def _runtime(self, row: Connection) -> dict[str, str]:
        """Credentials plus what the user picked. The pick lives on the row, not in the blob,
        so changing channel or project never means re-encrypting a token."""
        creds = self._credentials(row)
        if row.auth_method == "oauth" and row.selected_resource_id:
            if row.provider == "slack":
                creds["channel"] = row.selected_resource_id
            elif row.provider == "vercel":
                creds["project_id"] = row.selected_resource_id
                creds["project"] = row.selected_resource_name or ""
        return creds

    def _record_failure(self, db: Session, row: Connection, exc: ConnectorError) -> None:
        if isinstance(exc, ConnectorAuthError):
            row.status = REAUTH
        row.last_status = "failed"
        row.last_error = str(exc)[:300]
        row.last_used_at = _now()
        db.commit()

    def _record_success(self, db: Session, row: Connection) -> None:
        row.last_status = "ok"
        row.last_error = None
        row.last_used_at = _now()
        db.commit()

    def _require(self, db: Session, user: User, provider: str) -> Connection:
        row = self.get(db, user, provider)
        if row is None:
            raise ConnectorError(f"{provider.title()} is not connected.")
        if row.status == REAUTH:
            name = provider.title()
            raise ConnectorAuthError(f"{name} access was revoked or has expired. Reconnect {name}.")
        return row

    def active_connection(
        self, db: Session, user: User, provider: str
    ) -> tuple[Connection, Connector, dict[str, str]]:
        """The row, its connector and ready-to-use credentials for a connection that is
        fully set up - not merely authorised. Used by anything that reads live data from the
        provider (deployments, projects) rather than just delivering a notification.

        Raises ConnectorError when not connected or nothing has been picked yet,
        ConnectorAuthError when access was revoked - the same errors `_require` raises, so
        callers handle both the same way the rest of this service already does.
        """
        row = self._require(db, user, provider)
        if row.status == PENDING:
            noun = "channel" if provider == "slack" else "project"
            raise ConnectorError(f"Pick a {noun} first.")
        return row, self.connector(provider), self._runtime(row)

    # ------------------------------------------------------------------ writes
    async def connect(
        self, db: Session, user: User, provider: str, credentials: dict[str, str]
    ) -> Connection:
        """Manual connect (pasted webhook or token). Verify first, store second: a connection
        that never worked is never saved. Kept for development and backward compatibility."""
        connector = self.connector(provider)
        label = await self._verify_new(connector, credentials)
        row = self._upsert(db, user, provider, credentials)
        row.auth_method = "manual"
        row.status = ACTIVE
        row.target_label = label
        row.external_account_id = None
        row.external_account_name = None
        if provider == "slack":
            channel = credentials.get("channel")
            row.selected_resource_id = channel
            row.selected_resource_name = (
                channel if not channel or channel.startswith("#") else f"#{channel}"
            )
        elif provider == "vercel":
            row.selected_resource_id = credentials.get("project_id")
            row.selected_resource_name = credentials.get("project")
        row.last_status = "ok"
        row.last_error = None
        audit.record(
            db,
            action=f"{provider}.connected",
            actor_user_id=user.id,
            target_type="connection",
            target_id=provider,
            metadata={"target": label, "method": "manual"},
        )
        db.commit()
        db.refresh(row)
        return row

    async def store_oauth(
        self,
        db: Session,
        user: User,
        provider: str,
        credentials: dict[str, str],
        *,
        account_id: str,
    ) -> Connection:
        """Save a freshly authorised connection. Nothing is picked yet, so nothing is sent."""
        connector = self.connector(provider)
        account_name = await self._verify_new(connector, credentials)
        row = self._upsert(db, user, provider, credentials)
        row.auth_method = "oauth"
        row.status = PENDING
        row.external_account_id = account_id or None
        row.external_account_name = account_name
        row.selected_resource_id = None
        row.selected_resource_name = None
        row.target_label = account_name
        row.last_status = None
        row.last_error = None
        audit.record(
            db,
            action=f"{provider}.authorized",
            actor_user_id=user.id,
            target_type="connection",
            target_id=provider,
            metadata={"account": account_name, "method": "oauth"},
        )
        db.commit()
        db.refresh(row)
        return row

    @staticmethod
    async def _verify_new(connector: Connector, credentials: dict[str, str]) -> str:
        """A credential being offered right now that does not work is bad input, not a
        connection that needs reconnecting - so it is reported as a plain validation error."""
        try:
            return await connector.verify(credentials)
        except ConnectorAuthError as exc:
            raise ConnectorError(str(exc)) from exc

    def _upsert(
        self, db: Session, user: User, provider: str, credentials: dict[str, str]
    ) -> Connection:
        row = self.get(db, user, provider)
        blob = self._cipher.encrypt(json.dumps(credentials))
        if row is None:
            row = Connection(user_id=user.id, provider=provider, credentials_encrypted=blob)
            db.add(row)
        else:
            row.credentials_encrypted = blob
        row.enabled = True
        row.connected_at = _now()
        return row

    async def list_resources(self, db: Session, user: User, provider: str) -> list[Resource]:
        """The channels or projects this connection can use, fetched live with its token."""
        row = self._require(db, user, provider)
        connector = self.connector(provider)
        creds = self._credentials(row)
        try:
            if isinstance(connector, SlackConnector):
                if creds.get("mode") == "webhook":
                    raise ConnectorError(
                        "A webhook posts to the channel it was created for. Connect Slack to "
                        "choose a channel."
                    )
                return await connector.list_channels(creds)
            if isinstance(connector, VercelConnector):
                return await connector.list_projects(creds)
        except ConnectorError as exc:
            if isinstance(exc, ConnectorAuthError):
                self._record_failure(db, row, exc)
            raise
        raise ConnectorError(f"{provider.title()} has nothing to choose from.")

    async def select_resource(
        self, db: Session, user: User, provider: str, resource_id: str
    ) -> Connection:
        """Pick a channel or project - by id, and only one the provider actually offers."""
        options = await self.list_resources(db, user, provider)
        picked = next((r for r in options if r.id == resource_id), None)
        if picked is None:
            noun = "channel" if provider == "slack" else "project"
            raise ConnectorError(f"That {noun} is not available to KIO any more. Pick another.")
        row = self._require(db, user, provider)
        row.selected_resource_id = picked.id
        row.selected_resource_name = picked.name
        row.status = ACTIVE
        account = row.external_account_name or provider.title()
        row.target_label = f"{account} · {picked.name}"[:120]
        audit.record(
            db,
            action=f"{provider}.target_selected",
            actor_user_id=user.id,
            target_type="connection",
            target_id=provider,
            metadata={"target": picked.name},
        )
        db.commit()
        db.refresh(row)
        return row

    async def disconnect(self, db: Session, user: User, provider: str) -> bool:
        """Remove the connection, uninstalling KIO on the provider's side where it can.

        The uninstall is best effort: the row is deleted even if the provider is down or the
        token is already dead - a disconnect the user asked for must always succeed here.
        """
        row = self.get(db, user, provider)
        if row is None:
            return False
        connector = self._connectors.get(provider)
        revoke = getattr(connector, "revoke", None)
        if revoke is not None:
            try:
                await revoke(self._credentials(row))
            except Exception:  # never block a disconnect on the provider
                log.info("%s revoke raised during disconnect", provider)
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
        if row is None or not row.enabled or row.status != ACTIVE:
            return False
        connector = self.connector(provider)
        if not isinstance(connector, NotifyingConnector):
            return False
        try:
            await connector.notify(self._runtime(row), note)
        except ConnectorError as exc:
            self._record_failure(db, row, exc)
            log.warning("%s notify failed for user %s: %s", provider, user.id, exc)
            return False
        self._record_success(db, row)
        return True

    async def send_test(self, db: Session, user: User, provider: str) -> None:
        """Explicit 'does this work' from the settings page. Raises ConnectorError."""
        row = self._require(db, user, provider)
        if row.status == PENDING:
            raise ConnectorError("Pick a channel first.")
        connector = self.connector(provider)
        if not isinstance(connector, NotifyingConnector):
            raise ConnectorError(f"{provider} does not send messages.")
        note = Notification(
            title="Test message from KIO",
            text="If you can read this, KIO can reach this channel.",
            context="Sent from Settings → Integrations",
        )
        try:
            await connector.notify(self._runtime(row), note)
        except ConnectorError as exc:
            self._record_failure(db, row, exc)
            raise
        self._record_success(db, row)

    # ------------------------------------------------------------------ inbound
    def _vercel(self, db: Session, user: User) -> tuple[Connection, VercelConnector] | None:
        row = self.get(db, user, "vercel")
        connector = self._connectors.get("vercel")
        if row is None or not row.enabled or row.status != ACTIVE:
            return None
        if not isinstance(connector, VercelConnector):
            return None
        return row, connector

    async def deployments(
        self, db: Session, user: User, *, since: datetime, until: datetime
    ) -> tuple[dict[str, Any] | None, str | None]:
        """What shipped in the window, summarised for a report. Never raises.

        Returns (summary, error). Both are None when nothing is connected, which is how a
        report says "no deploy data" without implying anything went wrong.
        """
        found_row = self._vercel(db, user)
        if found_row is None:
            return None, None
        row, connector = found_row
        if not isinstance(connector, PullingConnector):
            return None, None
        creds = self._runtime(row)
        try:
            found = await connector.sync(creds, since=since, until=until)
        except ConnectorError as exc:
            self._record_failure(db, row, exc)
            log.warning("vercel sync failed for user %s: %s", user.id, exc)
            return None, str(exc)
        self._record_success(db, row)
        return summarise_deployments(found, creds.get("project", "")), None

    async def vercel_status(
        self, db: Session, user: User
    ) -> tuple[str | None, Deployment | None, Deployment | None]:
        """(project name, current production deployment, latest deployment). Raises."""
        row = self._require(db, user, "vercel")
        if row.status == PENDING:
            raise ConnectorError("Pick a Vercel project first.")
        connector = self.connector("vercel")
        if not isinstance(connector, VercelConnector):
            raise ConnectorError("KIO has no Vercel connector.")
        creds = self._runtime(row)
        try:
            production, latest = await connector.latest(creds)
        except ConnectorError as exc:
            self._record_failure(db, row, exc)
            raise
        self._record_success(db, row)
        return creds.get("project") or row.selected_resource_name, production, latest

    async def deployment_for_commit(
        self, db: Session, user: User, sha: str
    ) -> tuple[bool, Deployment | None]:
        """(Vercel usable?, the deployment built from exactly this commit). Never raises:
        a PR page must render the same whether or not Vercel answers."""
        found_row = self._vercel(db, user)
        if found_row is None:
            return False, None
        row, connector = found_row
        try:
            return True, await connector.for_commit(self._runtime(row), sha)
        except ConnectorError as exc:
            if isinstance(exc, ConnectorAuthError):
                self._record_failure(db, row, exc)
            log.info("vercel commit lookup failed for user %s: %s", user.id, type(exc).__name__)
            return True, None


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
