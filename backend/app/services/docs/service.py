"""DocsService: user-triggered documentation generation and approval (FR-E1)."""

from __future__ import annotations

import logging
import uuid
from datetime import UTC, datetime

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.ai.reviewer import AIOutputInvalid
from app.ai.writer import AIWriter
from app.core.errors import ConflictError, DependencyUnavailable, NotFoundError
from app.models import User
from app.models.docs import GeneratedDoc
from app.services import audit
from app.services.docs.generator import build_facts, facts_prompt_text, render_markdown
from app.services.jobs import JobService
from app.services.repo_service import RepoService

log = logging.getLogger(__name__)

KINDS = ("readme", "api")


class DocsService:
    def __init__(self, repos: RepoService, writer: AIWriter) -> None:
        self._repos = repos
        self._writer = writer

    # ---- queries -----------------------------------------------------------------------

    def get(self, db: Session, user: User, doc_id: uuid.UUID) -> GeneratedDoc:
        doc = db.get(GeneratedDoc, doc_id)
        if doc is None or doc.user_id != user.id:
            raise NotFoundError("document not found")
        return doc

    def list_for_user(
        self, db: Session, user: User, repo_id: uuid.UUID | None = None
    ) -> list[GeneratedDoc]:
        stmt = select(GeneratedDoc).where(GeneratedDoc.user_id == user.id)
        if repo_id:
            stmt = stmt.where(GeneratedDoc.repo_id == repo_id)
        return list(db.execute(stmt.order_by(GeneratedDoc.created_at.desc()).limit(100)).scalars())

    # ---- job body ----------------------------------------------------------------------

    async def run_generate(
        self,
        db: Session,
        *,
        repo_id: uuid.UUID,
        user_id: uuid.UUID,
        kind: str,
        job_id: uuid.UUID,
    ) -> None:
        user = db.get(User, user_id)
        if user is None:
            JobService.fail(db, job_id, "user not found")
            return
        try:
            repo = self._repos.get(db, user, repo_id)
            analysis = repo.analysis_json or {}
            if repo.analysis_status != "done" or not analysis:
                raise ConflictError(
                    "Run repository analysis first",
                    details={"code": "analysis_required", "analysis_status": repo.analysis_status},
                )
            JobService.mark_running(db, job_id, "reading the repository graph")
            facts = build_facts(repo, analysis)
            known = {str(t.get("path")) for t in (analysis.get("tree") or [])}

            JobService.progress(db, job_id, 45, "writing documentation")
            ai = None
            llm_error: str | None = None
            run = None
            try:
                ai, run = await self._writer.document(facts_prompt_text(facts, kind), known)
            except (DependencyUnavailable, AIOutputInvalid) as exc:
                llm_error = exc.message
                log.info("docs: AI prose unavailable (%s) - writing facts only", exc.message)

            content = render_markdown(kind, facts, ai, llm_error=llm_error)
            title = repo.full_name if kind == "readme" else f"{repo.full_name} - API reference"
            doc = GeneratedDoc(
                repo_id=repo.id,
                user_id=user.id,
                kind=kind,
                title=title,
                content_md=content,
                sections_json=(ai.model_dump() if ai else {}),
                facts_json=facts,
                status="draft",
                model=(run.model if run else "facts-only"),
                prompt_version=(run.prompt_version if run else None),
                llm_error=llm_error,
                tokens_prompt=(run.prompt_tokens if run else 0),
                tokens_completion=(run.completion_tokens if run else 0),
                analysis_ref=str(facts.get("ref") or repo.default_branch),
            )
            db.add(doc)
            audit.record(
                db,
                action="docs.generated",
                actor_user_id=user.id,
                target_type="generated_doc",
                target_id=str(repo.id),
                metadata={
                    "repo": repo.full_name,
                    "kind": kind,
                    "modules": len(facts["modules"]),
                    "routes": len(facts["routes"]),
                    "llm_error": llm_error,
                    "dropped_modules": (run.dropped if run else 0),
                },
            )
            db.commit()
            db.refresh(doc)
            JobService.finish(
                db, job_id, {"doc_id": str(doc.id), "kind": kind, "llm_error": llm_error}
            )
            log.info("docs generated %s (%s) for %s", doc.id, kind, repo.full_name)
        except Exception as exc:
            log.exception("docs generation failed for repo %s", repo_id)
            JobService.fail(db, job_id, f"{type(exc).__name__}: {getattr(exc, 'message', exc)}")

    # ---- human gate --------------------------------------------------------------------

    def approve(self, db: Session, user: User, doc: GeneratedDoc) -> GeneratedDoc:
        if doc.status == "approved":
            raise ConflictError("document is already approved")
        doc.status = "approved"
        doc.approved_at = datetime.now(UTC)
        audit.record(
            db,
            action="docs.approved",
            actor_user_id=user.id,
            target_type="generated_doc",
            target_id=str(doc.id),
        )
        db.commit()
        db.refresh(doc)
        return doc

    def delete(self, db: Session, user: User, doc: GeneratedDoc) -> None:
        audit.record(
            db,
            action="docs.deleted",
            actor_user_id=user.id,
            target_type="generated_doc",
            target_id=str(doc.id),
        )
        db.delete(doc)
        db.commit()
