"""Context Engine service: PR -> diff -> changed symbols -> candidates -> budgeted context."""

from __future__ import annotations

import asyncio
import logging
from typing import Any

from sqlalchemy.orm import Session

from app.core.config import Settings
from app.core.errors import ConflictError
from app.models import Repository, User
from app.services.context_engine.budget import TokenBudget, signatures_from_analysis
from app.services.context_engine.diff_parser import changed_symbols, from_github_files, render_diff
from app.services.context_engine.retriever import retrieve
from app.services.repo_service import RepoService

log = logging.getLogger(__name__)

MAX_FETCH_BYTES = 200_000  # never fetch huge files; fall back to signatures
MAX_PARALLEL_FETCHES = 8  # concurrent GitHub reads; well inside the 5000/hour budget


class ContextEngineService:
    def __init__(self, settings: Settings, repos: RepoService) -> None:
        self._settings = settings
        self._repos = repos

    async def build(
        self,
        db: Session,
        user: User,
        repo: Repository,
        pr_number: int,
        *,
        scale: float = 1.0,
        extra: str | None = None,
    ) -> dict[str, Any]:
        analysis = repo.analysis_json
        if not analysis or repo.analysis_status != "done":
            raise ConflictError(
                "Repository analysis is required before context retrieval - run analysis first",
                details={"code": "analysis_required", "analysis_status": repo.analysis_status},
            )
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
        return await self.build_from_files(
            db, user, repo, pr_files, ref=head_sha, meta=meta, scale=scale, extra=extra
        )

    @property
    def settings(self) -> Settings:
        return self._settings

    async def build_from_files(
        self,
        db: Session,
        user: User,
        repo: Repository,
        pr_files: list[dict[str, Any]],
        *,
        ref: str,
        meta: dict[str, Any],
        scale: float = 1.0,
        extra: str | None = None,
    ) -> dict[str, Any]:
        """Diff payload (PR files, compare files, or synthetic whole-file hunks) -> context."""
        analysis = repo.analysis_json
        if not analysis or repo.analysis_status != "done":
            raise ConflictError(
                "Repository analysis is required before context retrieval - run analysis first",
                details={"code": "analysis_required", "analysis_status": repo.analysis_status},
            )
        client = self._repos.client_for(db, user)
        head_sha = ref
        pr_number = meta.get("number")

        diffs = from_github_files(pr_files)
        symbols = changed_symbols(analysis, diffs)
        candidates = retrieve(analysis, diffs)
        diff_text = render_diff(diffs, pr_files)

        tree = {str(t.get("path")): t for t in analysis.get("tree", [])}
        cache: dict[str, str | None] = {}

        async def fetch(path: str) -> str | None:
            if path in cache:
                return cache[path]
            size = int(tree.get(path, {}).get("size", 0))
            if size > MAX_FETCH_BYTES:
                cache[path] = None
                return None
            try:
                text = await client.get_file_text(
                    repo.full_name, path, head_sha or repo.default_branch
                )
            except Exception as exc:
                log.warning("context fetch failed for %s: %s", path, type(exc).__name__)
                text = None
            cache[path] = text
            return text

        # Pre-fetch in ranked order until the budget is plausibly exhausted (size-based estimate).
        scale = max(0.2, min(1.0, scale))
        budget = TokenBudget(
            diff_budget=max(300, int(self._settings.diff_token_budget * scale)),
            context_budget=max(300, int(self._settings.context_token_budget * scale)),
        )
        # Fetch the ranked candidates concurrently: these are independent GitHub round
        # trips, and doing them one at a time was the largest non-model cost of a review.
        remaining_estimate = budget.context_budget * 3
        wanted: list[str] = []
        for c in candidates:
            if c.size <= remaining_estimate:
                wanted.append(c.path)
                remaining_estimate -= c.size
        if wanted:
            semaphore = asyncio.Semaphore(MAX_PARALLEL_FETCHES)

            async def limited(path: str) -> None:
                async with semaphore:
                    await fetch(path)

            await asyncio.gather(*(limited(path) for path in wanted))

        plan, texts = budget.plan(
            diff_text,
            candidates,
            content_of=lambda p: cache.get(p),
            signatures_of=lambda p: signatures_from_analysis(analysis, p),
        )
        stale = (
            repo.analysis_ref
            and head_sha
            and not analysis.get("caps", {}).get("truncated")
            and False
        )
        quality = plan.quality
        if analysis.get("caps", {}).get("truncated") or stale:
            quality = "degraded"

        context_text = _assemble(analysis, diff_text, plan.items, texts, extra=extra)
        return {
            "pr": {**meta, "number": pr_number, "head_sha": head_sha},
            "changed": [
                {
                    "path": d.path,
                    "status": d.status,
                    "excluded": d.excluded,
                    "added": d.added,
                    "removed": d.removed,
                    "symbols": symbols.get(d.path, []),
                    "hunks": [{"new_start": h.new_start, "new_end": h.new_end} for h in d.hunks],
                }
                for d in diffs
            ],
            "candidates": [c.to_json() for c in candidates],
            "budget": {**plan.to_json(), "scale": scale},
            "context_quality": quality,
            "analysis_ref": repo.analysis_ref,
            "context_text": context_text,
        }


def _assemble(
    analysis: dict[str, Any],
    diff_text: str,
    items: list[Any],
    texts: dict[str, str],
    *,
    extra: str | None = None,
) -> str:
    stats = analysis.get("stats", {})
    parts = [
        "## Repository facts",
        f"languages: {stats.get('languages')}",
        f"frameworks: {stats.get('frameworks')}",
        f"test_command: {analysis.get('test_command')}",
        "",
        "## Changed code (diff)",
        diff_text,
        "",
    ]
    if extra:
        parts += [extra, ""]
    parts.append("## Related context")
    for it in items:
        if it.mode == "not_sent":
            continue
        parts.append(f"### {it.path}  (reason: {it.reason}; mode: {it.mode})")
        parts.append(texts.get(it.path, ""))
        parts.append("")
    return "\n".join(parts)
