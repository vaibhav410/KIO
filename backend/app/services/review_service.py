"""PR review lifecycle (FR-C1..C3, C6, C7): job -> draft -> approve -> (explicit) post.

The approval gate is structural: `post()` refuses anything that is not `approved`, and nothing
in this module (or anywhere in KIO) can commit, push, or open a pull request.
"""

from __future__ import annotations

import asyncio
import logging
import uuid
from collections.abc import Awaitable, Callable
from datetime import UTC, datetime
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.ai.provider import LLMRequestTooLarge
from app.ai.reviewer import AIOutputInvalid, AIReviewer, ReviewRun
from app.core.config import Settings, get_settings
from app.core.errors import ConflictError, DependencyUnavailable, NotFoundError
from app.models import PRFinding, PRReview, Repository, User
from app.services import audit
from app.services.context_engine.diff_parser import from_github_files, is_excluded_path
from app.services.context_engine.service import ContextEngineService
from app.services.jobs import JobService
from app.services.repo_review import (
    chunk_files,
    scope_title,
    select_hotspots,
    synthetic_file,
)
from app.services.repo_service import RepoService
from app.services.static_checks import (
    StaticFinding,
    render_static_section,
    run_static_checks,
)

log = logging.getLogger(__name__)

MAX_PARALLEL_FETCHES = 8  # concurrent GitHub reads; well inside the 5000/hour budget


async def fetch_texts(
    client: Any, repo: Repository, paths: list[str], ref: str
) -> list[str | None]:
    """Read several files at one commit concurrently. Sequential reads were the largest
    non-model cost of a review; these calls are independent, so they overlap."""
    if not paths:
        return []
    semaphore = asyncio.Semaphore(MAX_PARALLEL_FETCHES)

    async def one(path: str) -> str | None:
        async with semaphore:
            try:
                text: str | None = await client.get_file_text(repo.full_name, path, ref)
            except (NotFoundError, DependencyUnavailable):
                return None
            return text

    return list(await asyncio.gather(*(one(p) for p in paths)))


SEVERITY_ORDER = {"CRITICAL": 0, "HIGH": 1, "MEDIUM": 2, "LOW": 3, "INFO": 4}
VERDICT_ORDER = ["HIGH_RISK", "CHANGES_REQUESTED", "APPROVE_WITH_MINOR_CHANGES", "APPROVE"]


def _worst_verdict(verdicts: list[str]) -> str:
    """A repository review is only as good as its worst chunk."""
    present = [v for v in verdicts if v in VERDICT_ORDER]
    return min(present, key=VERDICT_ORDER.index) if present else ""


class ReviewService:
    def __init__(
        self,
        repos: RepoService,
        context: ContextEngineService,
        reviewer: AIReviewer,
        settings: Settings | None = None,
    ) -> None:
        self._repos = repos
        self._context = context
        self._reviewer = reviewer
        self._settings = settings or get_settings()

    # ---- queries ---------------------------------------------------------------------

    def get(self, db: Session, user: User, review_id: uuid.UUID) -> PRReview:
        review = db.get(PRReview, review_id)
        if review is None or review.user_id != user.id:
            raise NotFoundError("review not found")
        return review

    def list_for_user(
        self, db: Session, user: User, repo_id: uuid.UUID | None = None
    ) -> list[PRReview]:
        stmt = select(PRReview).where(PRReview.user_id == user.id)
        if repo_id:
            stmt = stmt.where(PRReview.repo_id == repo_id)
        return list(db.execute(stmt.order_by(PRReview.created_at.desc()).limit(200)).scalars())

    def latest_draft(
        self, db: Session, repo: Repository, pr_number: int, head_sha: str | None
    ) -> PRReview | None:
        stmt = (
            select(PRReview)
            .where(PRReview.repo_id == repo.id, PRReview.pr_number == pr_number)
            .order_by(PRReview.created_at.desc())
        )
        for r in db.execute(stmt).scalars():
            if head_sha is None or r.head_sha == head_sha:
                return r
        return None

    # ---- job body ----------------------------------------------------------------------

    # ---- hybrid pipeline: static checks first, then a budget-aware AI pass ------------------

    async def _static_pass(
        self,
        client: Any,
        repo: Repository,
        files: list[dict[str, Any]],
        *,
        ref: str,
        changed_lines_only: bool,
    ) -> tuple[list[StaticFinding], dict[str, str]]:
        """Deterministic checks on the reviewed files + their texts (for code snippets).
        Never raises; never runs repo code."""
        settings = self._context.settings
        tree = {str(t.get("path")): t for t in (repo.analysis_json or {}).get("tree", [])}
        texts: dict[str, str] = {}
        spans: dict[str, list[tuple[int, int]]] = {}
        remote: list[str] = []
        for f in files[: settings.static_max_files]:
            path = str(f.get("filename") or "")
            patch = f.get("patch")
            if not path or not isinstance(patch, str) or is_excluded_path(path):
                continue
            if f.get("synthetic"):
                texts[path] = "\n".join(
                    line[1:] for line in patch.splitlines()[1:] if line.startswith("+")
                )
            else:
                size = int(tree.get(path, {}).get("size", 0) or 0)
                if size > settings.repo_review_max_file_bytes:
                    continue
                remote.append(path)
            if changed_lines_only:
                fd = from_github_files([{"filename": path, "patch": patch}])[0]
                spans[path] = [(h.new_start, h.new_end) for h in fd.hunks]
        for path, text in zip(remote, await fetch_texts(client, repo, remote, ref), strict=True):
            if text is not None:
                texts[path] = text
        if not texts or not settings.static_checks_enabled:
            return [], texts
        try:
            found = await asyncio.to_thread(
                run_static_checks,
                texts,
                only_lines=spans if changed_lines_only else None,
                max_findings=settings.static_max_findings,
            )
        except Exception as exc:  # static layer must never sink a review
            log.warning("static checks failed: %s", type(exc).__name__)
            found = []
        return found, texts

    async def _ai_pass_result(
        self,
        build: Callable[[float], Awaitable[dict[str, Any]]],
        *,
        hints: str = "",
        first: dict[str, Any] | None = None,
    ) -> tuple[ReviewRun | None, dict[str, Any] | None, str | None, bool]:
        """Call the model on the built context; on a 413 shrink the budget and retry (max 3).

        `first` lets the caller build the context concurrently with the static pass - the two do
        independent GitHub work, so overlapping them takes a whole round trip off the critical
        path. Appending the hints here is what keeps the two phases independent.
        """
        scale = 1.0
        last_error: str | None = None
        for attempt in range(3):
            ctx = first if (attempt == 0 and first is not None) else await build(scale)
            if hints:
                ctx = {**ctx, "context_text": f"{ctx.get('context_text', '')}\n\n{hints}"}
            try:
                run = await self._reviewer.review(_with_hunks(ctx))
                return run, ctx, None, False
            except LLMRequestTooLarge as exc:
                if exc.limit and exc.requested and exc.requested > 0:
                    scale = min(scale * 0.8, scale * exc.limit / exc.requested * 0.85)
                else:
                    scale *= 0.6
                last_error = exc.message
                log.info("LLM request too large; retrying with scale=%.2f", scale)
            except AIOutputInvalid as exc:
                # The model answered, the answer was unusable. Not an outage.
                return None, ctx, exc.message, False
            except DependencyUnavailable as exc:
                return None, ctx, exc.message, True
        return None, None, last_error or "LLM request too large", True

    @staticmethod
    def _merge_findings(
        review: PRReview,
        static: list[StaticFinding],
        runs: list[ReviewRun],
        texts: dict[str, str] | None = None,
    ) -> None:
        texts = texts or {}

        def snippet(path: str, start: int | None, end: int | None) -> str | None:
            text = texts.get(path)
            if text is None or start is None:
                return None
            lines = text.split("\n")
            stop = min(end or start, start + 39)
            return "\n".join(lines[start - 1 : stop]) if 1 <= start <= len(lines) else None

        taken: set[tuple[str, int | None]] = set()
        for run in runs:
            for f in run.output.findings:
                taken.add((f.file_path, f.line_number))
                review.findings.append(
                    PRFinding(
                        file_path=f.file_path,
                        line_number=f.line_number,
                        end_line=f.end_line,
                        severity=f.severity,
                        issue_type=f.issue_type,
                        title=f.title,
                        explanation_json=f.explanation.model_dump(),
                        context_json={
                            "evidence": f.evidence,
                            "source": "ai",
                            "problematic_code": snippet(f.file_path, f.line_number, f.end_line),
                        },
                        suggested_fix=f.suggested_fix,
                        fixed_code=f.fixed_code,
                        needs_verification=f.needs_verification,
                        status="needs_verification" if f.needs_verification else "open",
                    )
                )
        for sf in static:
            if (sf.file_path, sf.line_number) in taken:
                continue  # the AI explained the same spot with more context
            review.findings.append(
                PRFinding(
                    file_path=sf.file_path,
                    line_number=sf.line_number,
                    end_line=sf.end_line or sf.line_number,
                    severity=sf.severity,
                    issue_type=sf.issue_type,
                    title=sf.title,
                    explanation_json=sf.explanation,
                    context_json={
                        "evidence": [sf.file_path],
                        "source": "static",
                        "rule": sf.rule,
                        "tool": sf.tool,
                        "problematic_code": snippet(
                            sf.file_path, sf.line_number, sf.end_line or sf.line_number
                        ),
                    },
                    suggested_fix=sf.suggested_fix,
                    fixed_code=sf.fixed_code,
                    needs_verification=False,
                    status="open",
                )
            )

    @staticmethod
    def _partial_note(reviewed: int, total: int) -> str:
        """Say plainly when only part of the work was reviewed.

        A repository review continues past a chunk the model could not answer, so the result
        can be genuinely partial. Silence here would let a short finding list read as a clean
        bill of health for code that was never looked at.
        """
        if total <= 1 or reviewed >= total:
            return ""
        return (
            f" PARTIAL REVIEW: only {reviewed} of {total} parts of this repository were "
            "reviewed - the rest could not be analysed, so this is not a full result."
        )

    @staticmethod
    def _summary(runs: list[ReviewRun], static: list[StaticFinding], llm_error: str | None) -> str:
        if runs:
            ai = (
                runs[0].output.summary
                if len(runs) == 1
                else " ".join(
                    f"Part {i}/{len(runs)}: {r.output.summary}" for i, r in enumerate(runs, 1)
                )
            )
            if static:
                ai += f" Static checks added {len(static)} deterministic finding(s)."
            return ai
        if not static:
            # Zero findings and zero AI runs must never read as "this code is clean".
            return (
                "This code was NOT reviewed. The AI reviewer could not produce a usable "
                f"result ({llm_error}) and the deterministic checks found nothing to report, "
                "so nothing here says the code is sound. Run the review again."
                if llm_error
                else "No findings. The deterministic checks ran and reported nothing."
            )
        base = f"Static checks only ({len(static)} deterministic finding(s))."
        return f"{base} The AI reviewer was unavailable: {llm_error}" if llm_error else base

    async def run_review(
        self,
        db: Session,
        *,
        repo_id: uuid.UUID,
        user_id: uuid.UUID,
        pr_number: int,
        job_id: uuid.UUID,
    ) -> None:
        repo = db.get(Repository, repo_id)
        user = db.get(User, user_id)
        if repo is None or user is None or repo.user_id != user_id:
            JobService.fail(db, job_id, "repository not found")
            return
        JobService.mark_running(db, job_id, "static checks")
        try:
            client = self._repos.client_for(db, user)
            pr = await client.get_pull(repo.full_name, pr_number)
            pr_files = await client.list_pull_files(repo.full_name, pr_number)
            head_sha = str(pr.get("head", {}).get("sha") or "")
            meta = {
                "number": pr_number,
                "title": pr.get("title"),
                "head_sha": head_sha,
                "base_ref": pr.get("base", {}).get("ref"),
                "changed_files": len(pr_files),
                "html_url": pr.get("html_url"),
            }
            JobService.progress(db, job_id, 25, "static checks + context")

            async def build(scale: float) -> dict[str, Any]:
                return await self._context.build_from_files(
                    db, user, repo, pr_files, ref=head_sha, meta=meta, scale=scale
                )

            # independent GitHub work: overlap it instead of running it back to back
            (static, texts), first_ctx = await asyncio.gather(
                self._static_pass(
                    client,
                    repo,
                    pr_files,
                    ref=head_sha or repo.default_branch,
                    changed_lines_only=True,
                ),
                build(1.0),
            )
            JobService.progress(db, job_id, 45, "reviewing with context")
            hints = render_static_section(static)
            run, context, llm_error, _ = await self._ai_pass_result(
                build, hints=hints, first=first_ctx
            )
            if run is None and not static:
                raise DependencyUnavailable(llm_error or "review unavailable")
            if context is None:
                context = {"candidates": [], "budget": {}, "changed": [], "context_quality": None}
            JobService.progress(db, job_id, 85, "storing draft")
            runs = [run] if run else []
            review = PRReview(
                repo_id=repo.id,
                user_id=user.id,
                pr_number=pr_number,
                pr_title=meta["title"],
                pr_url=meta["html_url"],
                head_sha=head_sha,
                status="draft",
                summary=self._summary(runs, static, llm_error),
                ai_comments_json={
                    "prompt_version": runs[0].prompt_version if runs else None,
                    "provider": runs[0].provider if runs else None,
                    "repaired": any(r.repaired for r in runs),
                    "injection_flags": sum(r.injection_flags for r in runs),
                    "dropped": [d for r in runs for d in r.dropped],
                    "llm_error": llm_error,
                    "static_findings": len(static),
                    "verdict": (run.output.verdict if run else ""),
                    "testing": (run.output.testing if run else ""),
                    "positives": (run.output.positives if run else []),
                    "context": {
                        "candidates": context["candidates"],
                        "budget": context["budget"],
                        "changed": [
                            {k: v for k, v in c.items() if k != "hunks"} for c in context["changed"]
                        ],
                    },
                },
                model=runs[0].model if runs else "static-only",
                prompt_version=runs[0].prompt_version if runs else None,
                context_quality=context.get("context_quality"),
                tokens_prompt=sum(r.prompt_tokens for r in runs),
                tokens_completion=sum(r.completion_tokens for r in runs),
                dropped_findings=sum(len(r.dropped) for r in runs),
            )
            self._merge_findings(review, static, runs, texts)
            db.add(review)
            audit.record(
                db,
                action="review.drafted",
                actor_user_id=user.id,
                target_type="pr_review",
                target_id=str(pr_number),
                metadata={
                    "repo": repo.full_name,
                    "findings": len(review.findings),
                    "static": len(static),
                    "model": review.model,
                    "llm_error": llm_error,
                },
            )
            db.commit()
            db.refresh(review)
            JobService.finish(
                db,
                job_id,
                {
                    "review_id": str(review.id),
                    "findings": len(review.findings),
                    "llm_error": llm_error,
                },
            )
            log.info(
                "review drafted %s#%s findings=%d static=%d",
                repo.full_name,
                pr_number,
                len(review.findings),
                len(static),
            )
        except Exception as exc:
            log.exception("review failed for %s#%s", repo.full_name, pr_number)
            JobService.fail(db, job_id, f"{type(exc).__name__}: {getattr(exc, 'message', exc)}")

    async def run_repo_review(
        self,
        db: Session,
        *,
        repo_id: uuid.UUID,
        user_id: uuid.UUID,
        scope: dict[str, Any],
        job_id: uuid.UUID,
    ) -> None:
        """Review a repository without a PR: hotspots / recent commits / chosen files, chunked."""
        repo = db.get(Repository, repo_id)
        user = db.get(User, user_id)
        if repo is None or user is None or repo.user_id != user_id:
            JobService.fail(db, job_id, "repository not found")
            return
        settings = self._context.settings
        mode = str(scope.get("mode", "auto"))
        commits = int(scope.get("commits", 20) or 20)
        try:
            analysis = repo.analysis_json or {}
            if repo.analysis_status != "done" or not analysis:
                raise ConflictError(
                    "Run repository analysis first", details={"code": "analysis_required"}
                )
            client = self._repos.client_for(db, user)
            JobService.mark_running(db, job_id, "collecting files")
            ref = str(repo.analysis_ref or repo.default_branch)
            files: list[dict[str, Any]] = []
            if mode == "changes":
                history = await client.list_commits(
                    repo.full_name, sha=repo.default_branch, per_page=commits
                )
                if not history:
                    raise ConflictError("no commits on the default branch")
                head = str(history[0].get("sha"))
                parents = history[-1].get("parents") or []
                if not parents:
                    raise ConflictError(
                        "history too short for a change review - use Auto or Pick files"
                    )
                cmp = await client.compare(repo.full_name, str(parents[0]["sha"]), head)
                files = [
                    dict(f) for f in cmp.get("files", []) or [] if isinstance(f.get("patch"), str)
                ][: settings.repo_review_max_files]
                ref = head
                scope = {**scope, "base_sha": str(parents[0]["sha"]), "head_sha": head}
                if not files:
                    raise ConflictError("no reviewable text changes in the selected commits")
            else:
                if mode == "files":
                    paths = [str(p) for p in scope.get("paths", []) or []]
                else:
                    mode = "auto"
                    paths = [
                        h["path"]
                        for h in select_hotspots(analysis, limit=settings.repo_review_max_files)
                    ]
                paths = paths[: settings.repo_review_max_files]
                tree = {str(t.get("path")): t for t in analysis.get("tree", [])}
                skipped: list[str] = []
                for path in paths:
                    size = int(tree.get(path, {}).get("size", 0) or 0)
                    if size > settings.repo_review_max_file_bytes:
                        skipped.append(path)
                        continue
                    try:
                        text = await client.get_file_text(repo.full_name, path, ref)
                    except NotFoundError:
                        text = None
                    if text is None:
                        skipped.append(path)
                        continue
                    files.append(synthetic_file(path, text))
                if not files:
                    raise ConflictError(
                        "none of the selected files could be read", details={"skipped": skipped}
                    )
                scope = {**scope, "skipped": skipped}
            scope = {**scope, "mode": mode, "paths": [f["filename"] for f in files]}

            JobService.progress(db, job_id, 8, "static checks")
            static, texts = await self._static_pass(
                client, repo, files, ref=ref, changed_lines_only=(mode == "changes")
            )
            hints = render_static_section(static)
            chunks = chunk_files(
                files,
                budget_tokens=settings.diff_token_budget,
                max_chunks=settings.repo_review_max_chunks,
            )
            title = scope_title(
                mode, count=sum(len(c) for c in chunks), branch=repo.default_branch, commits=commits
            )
            meta = {
                "number": 0,
                "title": title,
                "base_ref": repo.default_branch,
                "changed_files": len(files),
                "html_url": f"{repo.html_url}/tree/{ref}",
            }
            runs: list[ReviewRun] = []
            contexts: list[dict[str, Any]] = []
            llm_error: str | None = None
            for i, chunk in enumerate(chunks, start=1):
                JobService.progress(
                    db,
                    job_id,
                    10 + int(70 * (i - 1) / len(chunks)),
                    f"reviewing part {i}/{len(chunks)}",
                )

                async def build(
                    scale: float, _chunk: list[dict[str, Any]] = chunk
                ) -> dict[str, Any]:
                    return await self._context.build_from_files(
                        db, user, repo, _chunk, ref=ref, meta=meta, scale=scale
                    )

                run, ctx, err, fatal = await self._ai_pass_result(build, hints=hints)
                if run is not None and ctx is not None:
                    runs.append(run)
                    contexts.append(ctx)
                elif err:
                    llm_error = err
                    if ctx is not None:
                        contexts.append(ctx)
                    if fatal:
                        break  # the provider itself is down; the next chunk would fail too
                    # One unusable response is not an outage - the next chunk may be fine,
                    # and a repository review that dies on its first chunk returns nothing.
                    log.warning("chunk %d/%d produced no usable review: %s", i, len(chunks), err)
            if not runs and not static and not llm_error:
                raise DependencyUnavailable("review unavailable")
            if not runs:
                # Store the failure as a draft instead of discarding the run: the summary
                # says plainly that nothing was reviewed, and llm_error carries the reason.
                log.warning(
                    "repo review produced no AI output for %s: %s", repo.full_name, llm_error
                )
            JobService.progress(db, job_id, 85, "storing draft")

            seen: set[str] = set()
            candidates: list[dict[str, Any]] = []
            changed: list[dict[str, Any]] = []
            for ctx in contexts:
                for c in ctx["candidates"]:
                    if c["path"] not in seen:
                        seen.add(c["path"])
                        candidates.append(c)
                changed.extend({k: v for k, v in c.items() if k != "hunks"} for c in ctx["changed"])
            quality = (
                "degraded"
                if any(c.get("context_quality") == "degraded" for c in contexts) or not runs
                else "full"
            )
            review = PRReview(
                repo_id=repo.id,
                user_id=user.id,
                pr_number=None,
                target_kind="repo",
                scope_json=scope,
                pr_title=title,
                pr_url=meta["html_url"],
                head_sha=ref,
                status="draft",
                summary=self._summary(runs, static, llm_error)
                + self._partial_note(len(runs), len(chunks)),
                ai_comments_json={
                    "prompt_version": runs[0].prompt_version if runs else None,
                    "provider": runs[0].provider if runs else None,
                    "repaired": any(r.repaired for r in runs),
                    "injection_flags": sum(r.injection_flags for r in runs),
                    "dropped": [d for r in runs for d in r.dropped],
                    "chunks": len(chunks),
                    "chunks_reviewed": len(runs),
                    "verdict": _worst_verdict([r.output.verdict for r in runs]),
                    "testing": " ".join(r.output.testing for r in runs if r.output.testing)[:1500],
                    "positives": [p for r in runs for p in r.output.positives][:10],
                    "llm_error": llm_error,
                    "static_findings": len(static),
                    "context": {
                        "candidates": candidates,
                        "budget": contexts[0]["budget"] if contexts else {},
                        "changed": changed,
                    },
                },
                model=runs[0].model if runs else "static-only",
                prompt_version=runs[0].prompt_version if runs else None,
                context_quality=quality,
                tokens_prompt=sum(r.prompt_tokens for r in runs),
                tokens_completion=sum(r.completion_tokens for r in runs),
                dropped_findings=sum(len(r.dropped) for r in runs),
            )
            self._merge_findings(review, static, runs, texts)
            db.add(review)
            audit.record(
                db,
                action="review.drafted",
                actor_user_id=user.id,
                target_type="repo_review",
                target_id=str(repo.id),
                metadata={
                    "repo": repo.full_name,
                    "mode": mode,
                    "files": len(files),
                    "chunks": len(runs),
                    "static": len(static),
                    "findings": len(review.findings),
                    "model": review.model,
                    "llm_error": llm_error,
                },
            )
            db.commit()
            db.refresh(review)
            JobService.finish(
                db,
                job_id,
                {
                    "review_id": str(review.id),
                    "findings": len(review.findings),
                    "llm_error": llm_error,
                },
            )
            log.info(
                "repo review drafted %s mode=%s files=%d static=%d findings=%d",
                repo.full_name,
                mode,
                len(files),
                len(static),
                len(review.findings),
            )
        except Exception as exc:
            log.exception("repo review failed for %s", repo.full_name)
            JobService.fail(db, job_id, f"{type(exc).__name__}: {getattr(exc, 'message', exc)}")

    # ---- reviewed code (read-only, live from GitHub) -----------------------------------

    async def reviewed_files(
        self, db: Session, user: User, review: PRReview, *, max_files: int = 20
    ) -> dict[str, Any]:
        """Files a review looked at, with their diff (when there is one) and current content
        at the reviewed ref, so the UI can show the code inline. Never writes anything."""
        repo = self._repos.get(db, user, review.repo_id)
        client = self._repos.client_for(db, user)
        settings = self._context.settings
        ref = review.head_sha or repo.default_branch
        scope = review.scope_json or {}
        raw: list[dict[str, Any]] = []
        source = "pr"
        if review.pr_number is not None:
            raw = await client.list_pull_files(repo.full_name, review.pr_number)
        elif scope.get("mode") == "changes" and scope.get("base_sha") and scope.get("head_sha"):
            source = "compare"
            cmp = await client.compare(
                repo.full_name, str(scope["base_sha"]), str(scope["head_sha"])
            )
            raw = [dict(f) for f in cmp.get("files", []) or []]
        else:
            source = "files"
            raw = [{"filename": p, "status": "reviewed"} for p in scope.get("paths", []) or []]
        tree = {str(t.get("path")): t for t in (repo.analysis_json or {}).get("tree", [])}
        items: list[dict[str, Any]] = []
        for f in raw[:max_files]:
            path = str(f.get("filename") or "")
            if not path:
                continue
            content: str | None = None
            truncated = False
            size = int(tree.get(path, {}).get("size", 0) or 0)
            binary = is_excluded_path(path)
            if not binary and str(f.get("status")) != "removed":
                try:
                    content = await client.get_file_text(repo.full_name, path, ref)
                except (NotFoundError, DependencyUnavailable):
                    content = None
                if content is not None and len(content) > settings.repo_review_max_file_bytes:
                    content = content[: settings.repo_review_max_file_bytes]
                    truncated = True
            items.append(
                {
                    "path": path,
                    "status": str(f.get("status") or "reviewed"),
                    "additions": int(f.get("additions") or 0),
                    "deletions": int(f.get("deletions") or 0),
                    "patch": f.get("patch") if isinstance(f.get("patch"), str) else None,
                    "content": content,
                    "truncated": truncated,
                    "binary": binary,
                    "size": size or (len(content) if content else 0),
                    "html_url": f"{repo.html_url}/blob/{ref}/{path}",
                }
            )
        return {"ref": ref, "source": source, "repo_html_url": repo.html_url, "items": items}

    # ---- approval gate -----------------------------------------------------------------

    def approve(self, db: Session, user: User, review: PRReview) -> PRReview:
        if review.status not in ("draft", "rejected"):
            raise ConflictError(f"review is {review.status}; only drafts can be approved")
        review.status = "approved"
        review.approved_at = datetime.now(UTC)
        audit.record(
            db,
            action="review.approved",
            actor_user_id=user.id,
            target_type="pr_review",
            target_id=str(review.id),
        )
        db.commit()
        db.refresh(review)
        return review

    def reject(self, db: Session, user: User, review: PRReview) -> PRReview:
        if review.status == "posted":
            raise ConflictError("a posted review cannot be rejected")
        review.status = "rejected"
        audit.record(
            db,
            action="review.rejected",
            actor_user_id=user.id,
            target_type="pr_review",
            target_id=str(review.id),
        )
        db.commit()
        db.refresh(review)
        return review

    async def post(self, db: Session, user: User, review: PRReview) -> PRReview:
        """Explicit second step: post the approved review as ONE PR comment. Never automatic."""
        if not self._settings.github_writes_enabled:
            # CLAUDE.md invariant 1: the kill switch turns *every* write endpoint into a 409.
            raise ConflictError(
                "GitHub writes are disabled on this deployment", details={"code": "writes_disabled"}
            )
        if review.pr_number is None:
            raise ConflictError(
                "repository reviews have no pull request to post to - export the review instead",
                details={"code": "no_pr_target"},
            )
        if review.status != "approved":
            raise ConflictError(
                "review must be approved before it can be posted", details={"status": review.status}
            )
        repo = db.get(Repository, review.repo_id)
        if repo is None:
            raise NotFoundError("repository not found")
        body = render_comment(review)
        client = self._repos.client_for(db, user)
        result = await client.create_issue_comment(repo.full_name, review.pr_number, body)
        review.status = "posted"
        review.posted_at = datetime.now(UTC)
        review.posted_comment_url = str(result.get("html_url") or "")
        audit.record(
            db,
            action="review.posted",
            actor_user_id=user.id,
            target_type="pr_review",
            target_id=str(review.id),
            metadata={"comment_url": review.posted_comment_url},
        )
        db.commit()
        db.refresh(review)
        return review

    @staticmethod
    def set_finding_status(
        db: Session, user: User, review: PRReview, finding_id: uuid.UUID, status: str
    ) -> PRFinding:
        finding = next((f for f in review.findings if f.id == finding_id), None)
        if finding is None:
            raise NotFoundError("finding not found")
        if status not in ("open", "needs_verification", "resolved", "dismissed"):
            raise ConflictError("invalid finding status")
        finding.status = status
        audit.record(
            db,
            action=f"finding.{status}",
            actor_user_id=user.id,
            target_type="pr_finding",
            target_id=str(finding.id),
        )
        db.commit()
        db.refresh(finding)
        return finding


def _with_hunks(context: dict[str, Any]) -> dict[str, Any]:
    """Attach hunk bounds to `changed` entries (the context payload strips them for the API)."""
    out = dict(context)
    changed = []
    for c in context.get("changed", []):
        entry = dict(c)
        if "hunks" not in entry and "patch" in entry:
            fd = from_github_files([{"filename": entry["path"], "patch": entry["patch"]}])[0]
            entry["hunks"] = [{"new_start": h.new_start, "new_end": h.new_end} for h in fd.hunks]
        changed.append(entry)
    out["changed"] = changed
    return out


def render_comment(review: PRReview) -> str:
    """Markdown body for the single GitHub comment (only ever sent after approval)."""
    meta = review.ai_comments_json or {}
    verdict = str(meta.get("verdict") or "")
    lines = ["## KIO review", ""]
    if verdict:
        lines += [f"**Verdict:** `{verdict.replace(chr(95), chr(32))}`", ""]
    lines += [review.summary or "_No summary._", ""]
    active = [f for f in review.findings if f.status not in ("dismissed",)]
    if not active:
        lines.append("No functional issues found with the available evidence.")
    for f in sorted(active, key=lambda x: SEVERITY_ORDER.get(x.severity, 9)):
        loc = f"`{f.file_path}`" + (f" L{f.line_number}" if f.line_number else "")
        flag = " _(needs verification)_" if f.needs_verification else ""
        ex = f.explanation_json or {}
        lines.append(f"### {f.severity} · {f.title}{flag}")
        lines.append(f"{loc} · `{f.issue_type}`")
        lines.append("")
        lines.append(f"**What:** {ex.get('what', '')}")
        if ex.get("why"):
            lines.append(f"**Why:** {ex.get('why')}")
        if ex.get("impact"):
            lines.append(f"**Impact:** {ex.get('impact')}")
        if f.suggested_fix:
            lines.append(f"**Suggested fix:** {f.suggested_fix}")
        lines.append("")
    testing = str(meta.get("testing") or "")
    if testing:
        lines += ["### Testing assessment", "", testing, ""]
    positives = list(meta.get("positives") or [])
    if positives:
        lines += ["### Done well", "", *[f"- {p}" for p in positives], ""]
    lines.append("---")
    lines.append(
        f"_AI-generated by KIO ({review.model}, {review.prompt_version}); "
        "approved by a human before posting._"
    )
    return "\n".join(lines)
