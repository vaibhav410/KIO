"""Runs repository analysis as a job and stores the artifact on the repository row."""

from __future__ import annotations

import logging
import uuid
from datetime import UTC, datetime

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.config import Settings
from app.core.crypto import TokenCipher
from app.core.errors import GitHubNotConnected, NotFoundError
from app.models import GitHubConnection, Repository
from app.services import audit
from app.services.github_client import GitHubClientFactory
from app.services.jobs import JobService
from app.services.repo_analyzer.analyzer import analyze_archive

log = logging.getLogger(__name__)


class RepositoryAnalysisService:
    def __init__(
        self, settings: Settings, cipher: TokenCipher, factory: GitHubClientFactory
    ) -> None:
        self._settings = settings
        self._cipher = cipher
        self._factory = factory

    async def run(
        self, db: Session, *, repo_id: uuid.UUID, user_id: uuid.UUID, job_id: uuid.UUID
    ) -> None:
        repo = db.get(Repository, repo_id)
        if repo is None or repo.user_id != user_id:
            JobService.fail(db, job_id, "repository not found")
            return
        connection = db.execute(
            select(GitHubConnection).where(GitHubConnection.user_id == user_id)
        ).scalar_one_or_none()
        if connection is None:
            repo.analysis_status = "failed"
            repo.analysis_error = "GitHub not connected"
            db.commit()
            JobService.fail(db, job_id, "GitHub not connected")
            return

        JobService.mark_running(db, job_id, "downloading repository archive")
        repo.analysis_status = "running"
        repo.analysis_error = None
        db.commit()
        try:
            token = self._cipher.decrypt(connection.token_encrypted)
            client = self._factory.for_token(token)
            meta = await client.get_repo(repo.full_name)
            ref = str(meta.get("default_branch") or repo.default_branch or "main")
            archive = await client.download_tarball(
                repo.full_name, ref, max_bytes=self._settings.analysis_max_archive_bytes
            )
            JobService.progress(db, job_id, 40, "parsing files")
            analysis, mind_map = analyze_archive(
                archive,
                repo_meta=meta,
                ref=ref,
                max_files=self._settings.analysis_max_files,
                max_file_bytes=self._settings.analysis_max_file_bytes,
                json_max_bytes=self._settings.analysis_json_max_bytes,
            )
            JobService.progress(db, job_id, 90, "storing analysis")
            repo.analysis_json = analysis
            repo.mind_map_data = mind_map
            repo.analysis_ref = ref
            repo.default_branch = ref
            repo.analysis_status = "done"
            repo.last_synced_at = datetime.now(UTC)
            audit.record(
                db,
                action="repo.analyzed",
                actor_user_id=user_id,
                target_type="repository",
                target_id=str(repo.github_repo_id),
                metadata={"files": analysis["stats"]["files"], "ref": ref},
            )
            db.commit()
            JobService.finish(
                db,
                job_id,
                {
                    "files": analysis["stats"]["files"],
                    "defs": analysis["stats"]["defs"],
                    "ref": ref,
                },
            )
            log.info("analysis done %s files=%s", repo.full_name, analysis["stats"]["files"])
        except (GitHubNotConnected, NotFoundError) as exc:
            self._fail(db, repo, job_id, exc.message)
        except Exception as exc:
            log.exception("analysis failed for %s", repo.full_name)
            self._fail(db, repo, job_id, f"{type(exc).__name__}: {exc}")

    @staticmethod
    def _fail(db: Session, repo: Repository, job_id: uuid.UUID, error: str) -> None:
        repo.analysis_status = "failed"
        repo.analysis_error = error[:1000]
        db.commit()
        JobService.fail(db, job_id, error)
