"""AI Deployment Failure Analysis (Design §8.2 / ADR-0015 extension).

Evidence-based by construction, not by prompt wording alone:

1. Evidence collected is exactly what Vercel reported - error code, error message, error
   step, and a tail of the build log. Nothing else is sent to the model.
2. The model's `source_location` is trusted only if the file path it names is found verbatim
   in that same evidence text. A model that invents a file has it silently dropped, not
   displayed as fact - the one place in this feature a hallucination could look authoritative.
3. When Vercel gives no error detail at all (a bare "Failed" with nothing else), no LLM call
   is made. The result is the deterministic `insufficient_evidence` status, never a guess.
4. Results are cached by (deployment_id, evidence signature), so the same failure is never
   re-diagnosed - and re-analysed only when the evidence itself changes.
"""

from __future__ import annotations

import hashlib
import logging
import uuid
from datetime import UTC, datetime, timedelta

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.ai.deployment_schemas import DeploymentAnalysisOutput
from app.ai.reviewer import AIOutputInvalid
from app.ai.writer import AIWriter, WriterRun
from app.core.errors import ConflictError, DependencyUnavailable, NotFoundError
from app.core.logging import redact
from app.models import DeploymentAnalysis, User
from app.services.connections_service import ConnectionService
from app.services.connectors.base import (
    ConnectorAuthError,
    ConnectorError,
    Deployment,
    PullingConnector,
)
from app.services.connectors.vercel import VercelConnector

log = logging.getLogger(__name__)

#: States a deployment analysis is ever worth attempting for.
FAILED_STATES = frozenset({"ERROR", "CANCELED", "BLOCKED"})
#: Log lines are far more useful than a bare error line; still capped so one failure cannot
#: dominate the review-model's shared token budget the way a full log would.
MAX_EVIDENCE_CHARS = 6_000


def failure_signature(deployment: Deployment, log_lines: list[str]) -> str:
    """A stable id for "this exact failure". Changes if the error or the log tail changes,
    so a re-deploy that fails differently is analysed fresh rather than served a stale cache
    hit, and a re-deploy that fails identically reuses the existing analysis."""
    parts = [
        deployment.error_code or "",
        deployment.error_message or "",
        deployment.error_step or "",
        "\n".join(log_lines[-20:]),
    ]
    return hashlib.sha256("\x1f".join(parts).encode("utf-8", "replace")).hexdigest()


def _build_evidence(deployment: Deployment, log_lines: list[str]) -> str:
    """Only fields Vercel actually returned. Nothing here is invented or backfilled."""
    lines = ["## Vercel deployment failure report", ""]
    lines.append(f"Status: {deployment.state}")
    lines.append(f"Environment: {deployment.environment}")
    if deployment.framework:
        lines.append(f"Framework: {deployment.framework}")
    if deployment.commit_ref:
        lines.append(f"Branch: {deployment.commit_ref}")
    if deployment.commit_message:
        lines.append(f"Commit message: {deployment.commit_message}")
    if deployment.error_code:
        lines.append(f"\nError code: {deployment.error_code}")
    if deployment.error_step:
        lines.append(f"Failed during: {deployment.error_step}")
    if deployment.error_message:
        lines.append(f"\nError message:\n{deployment.error_message}")
    if log_lines:
        lines.append("\nBuild log (most recent lines):")
        lines.append("\n".join(log_lines))
    text = "\n".join(lines)
    return redact(text)[:MAX_EVIDENCE_CHARS]


def _has_useful_evidence(deployment: Deployment, log_lines: list[str]) -> bool:
    """Vercel sometimes reports only a bare state with no error detail at all - a deployment
    marked CANCELED by a user, for instance. Analysing that would only produce a guess."""
    return bool(deployment.error_code or deployment.error_message or log_lines)


class DeploymentAnalysisService:
    def __init__(self, connections: ConnectionService, writer: AIWriter) -> None:
        self._connections = connections
        self._writer = writer

    # ------------------------------------------------------------------ reads (proxy Vercel)
    async def list_deployments(
        self,
        db: Session,
        user: User,
        *,
        status: str | None = None,
        environment: str | None = None,
        search: str | None = None,
    ) -> list[Deployment]:
        """The connected project's recent deployments, filtered in KIO rather than asking
        Vercel to - the connector's `sync` already fetches one page, and these filters are
        cheap over a page that size."""
        _row, connector, creds = self._connections.active_connection(db, user, "vercel")
        assert isinstance(connector, PullingConnector)
        until = datetime.now(UTC).replace(tzinfo=None)
        since = until - timedelta(days=30)
        # Left uncaught: the API layer's _as_http() already tells a dead credential
        # (ConnectorAuthError -> reconnect) apart from Vercel merely being unreachable
        # (ConnectorUnavailable -> retry) apart from anything else (-> the user's to fix).
        # Catching ConnectorError here would collapse all three into one wrong status code.
        found = await connector.sync(creds, since=since, until=until)
        if status:
            wanted = status.upper()
            found = [d for d in found if d.state == wanted]
        if environment:
            found = [d for d in found if d.environment == environment]
        if search:
            needle = search.lower()
            found = [
                d
                for d in found
                if needle in (d.commit_ref or "").lower()
                or needle in (d.commit_message or "").lower()
                or needle in (d.commit_sha or "").lower()
                or needle in d.project.lower()
            ]
        return sorted(found, key=lambda d: d.created_at, reverse=True)

    async def get_deployment(self, db: Session, user: User, deployment_id: str) -> Deployment:
        _row, connector, creds = self._connections.active_connection(db, user, "vercel")
        if not isinstance(connector, VercelConnector):
            raise ConflictError("KIO has no Vercel connector.")
        try:
            return await connector.fetch_detail(creds, deployment_id)
        except ConnectorAuthError:
            raise  # a dead credential, not a missing deployment - let _as_http map it
        except ConnectorError as exc:
            raise NotFoundError(str(exc)) from exc

    # ------------------------------------------------------------------ analysis
    async def analyze(self, db: Session, user: User, deployment_id: str) -> DeploymentAnalysis:
        deployment = await self.get_deployment(db, user, deployment_id)
        if deployment.state not in FAILED_STATES:
            raise ConflictError(
                f"Deployment is {deployment.state.lower()}, not failed - nothing to analyze."
            )

        # get_deployment above already proved the connection is active and Vercel-typed.
        _row, connector, creds = self._connections.active_connection(db, user, "vercel")
        assert isinstance(connector, VercelConnector)
        try:
            log_lines = await connector.build_logs(creds, deployment_id)
        except ConnectorError:
            log_lines = []

        signature = failure_signature(deployment, log_lines)
        cached = db.execute(
            select(DeploymentAnalysis).where(
                DeploymentAnalysis.deployment_id == deployment_id,
                DeploymentAnalysis.failure_signature == signature,
                DeploymentAnalysis.user_id == user.id,
            )
        ).scalar_one_or_none()
        if cached is not None:
            return cached

        if not _has_useful_evidence(deployment, log_lines):
            return self._store(
                db,
                user,
                deployment_id,
                signature,
                status="insufficient_evidence",
                output=None,
                run=None,
                llm_error=None,
            )

        evidence = _build_evidence(deployment, log_lines)
        try:
            output, run = await self._writer.analyze_deployment(evidence)
        except (AIOutputInvalid, DependencyUnavailable) as exc:
            log.info("deployment analysis: model unavailable (%s)", exc.message)
            return self._store(
                db,
                user,
                deployment_id,
                signature,
                status="failed",
                output=None,
                run=None,
                llm_error=exc.message,
            )

        output = _verify_source_location(output, evidence)
        return self._store(
            db,
            user,
            deployment_id,
            signature,
            status="done",
            output=output,
            run=run,
            llm_error=None,
        )

    def _store(
        self,
        db: Session,
        user: User,
        deployment_id: str,
        signature: str,
        *,
        status: str,
        output: DeploymentAnalysisOutput | None,
        run: WriterRun | None,
        llm_error: str | None,
    ) -> DeploymentAnalysis:
        row = DeploymentAnalysis(
            id=uuid.uuid4(),
            user_id=user.id,
            provider="vercel",
            deployment_id=deployment_id,
            failure_signature=signature,
            status=status,
            llm_error=llm_error,
        )
        if output is not None:
            row.category = output.category
            row.summary = output.summary
            row.likely_cause = output.likely_cause
            row.confidence = output.confidence
            row.evidence_json = output.evidence
            row.suggested_action = output.suggested_action
            row.related_files_json = output.related_files
            if output.source_location is not None:
                row.source_file = output.source_location.file
                row.source_line = output.source_location.line
                row.source_column = output.source_location.column
        if isinstance(run, WriterRun):
            row.model = run.model
            row.prompt_version = run.prompt_version
        db.add(row)
        db.commit()
        db.refresh(row)
        return row


def _verify_source_location(
    output: DeploymentAnalysisOutput, evidence: str
) -> DeploymentAnalysisOutput:
    """The model can misattribute a file even when it does not fabricate one outright - so
    the file it names must appear verbatim in the evidence it was given, or the location is
    dropped rather than shown as if it were confirmed."""
    loc = output.source_location
    if loc is None or not loc.file:
        return output
    if loc.file not in evidence:
        log.info("deployment analysis: dropped an unverifiable source location")
        return output.model_copy(update={"source_location": None})
    return output
