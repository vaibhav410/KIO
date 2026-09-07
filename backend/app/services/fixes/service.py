"""FixService: FR-D1 generate -> FR-D2 diff -> FR-D3/D4 verify -> FR-D5 accept/reject -> ADR-0006 push.

Every step is user-triggered. Generation and verification run as jobs; accept/reject/push are
synchronous. Verification runs the nine stages of AI Engine Spec §4.2 inside `sandbox.Workspace`.
"""

from __future__ import annotations

import asyncio
import base64
import logging
import time
import uuid
from datetime import UTC, datetime
from typing import Any

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.ai.fixer import AIFixer
from app.ai.reviewer import AIOutputInvalid
from app.core.config import Settings
from app.core.errors import (
    ConflictError,
    DependencyUnavailable,
    KIOError,
    NotFoundError,
    ValidationFailed,
)
from app.models import PRFinding, PRReview, Repository, User
from app.models.fix import ProposedFix, VerificationResult
from app.services import audit
from app.services.context_engine.budget import signatures_from_analysis
from app.services.context_engine.diff_parser import is_excluded_path
from app.services.fixes.patch import apply_edits, check_in_scratch, git_apply, unified_diff
from app.services.fixes.sandbox import TestCounts, Workspace
from app.services.fixes.verdict import FAIL, NEEDS_MANUAL, Stage, TestComparison, compare, decide
from app.services.jobs import JobService
from app.services.repo_service import RepoService
from app.services.review_service import ReviewService
from app.services.static_checks import run_static_checks

log = logging.getLogger(__name__)

WINDOW = 45  # lines of context around the finding shown to the fixer
MAX_WINDOW_LINES = 160


def _finding_dict(f: PRFinding) -> dict[str, Any]:
    ex = f.explanation_json or {}
    return {
        "id": str(f.id),
        "severity": f.severity,
        "issue_type": f.issue_type,
        "title": f.title,
        "file_path": f.file_path,
        "line_number": f.line_number,
        "end_line": f.end_line or f.line_number,
        "what": ex.get("what", ""),
        "why": ex.get("why", ""),
        "impact": ex.get("impact", ""),
        "suggested_fix": f.suggested_fix,
        "fixed_code": f.fixed_code,
        "evidence": list((f.context_json or {}).get("evidence", [])),
    }


def _written_by(ranges: dict[str, list[tuple[int, int]]], issue: Any) -> bool:
    """True when the issue sits on a line this fix wrote.

    Without a line number there is no evidence tying the issue to the patch, so it counts as
    pre-existing - KIO never claims a fix caused something it cannot show.
    """
    spans = ranges.get(getattr(issue, "file_path", "") or "")
    line = getattr(issue, "line_number", None)
    if not spans or line is None:
        return False
    return any(lo <= int(line) <= hi for lo, hi in spans)


def window_of(
    text: str, start: int | None, end: int | None, *, radius: int = WINDOW
) -> dict[str, Any]:
    lines = text.split("\n")
    if start is None:
        lo, hi = 1, min(len(lines), MAX_WINDOW_LINES)
    else:
        lo = max(1, start - radius)
        hi = min(len(lines), (end or start) + radius)
        if hi - lo + 1 > MAX_WINDOW_LINES:
            hi = lo + MAX_WINDOW_LINES - 1
    return {"start": lo, "lines": lines[lo - 1 : hi], "total": len(lines)}


class FixService:
    def __init__(
        self,
        settings: Settings,
        repos: RepoService,
        reviews: ReviewService,
        fixer: AIFixer,
    ) -> None:
        self._settings = settings
        self._repos = repos
        self._reviews = reviews
        self._fixer = fixer

    # ---- queries -----------------------------------------------------------------------

    def get(self, db: Session, user: User, fix_id: uuid.UUID) -> ProposedFix:
        fix = db.get(ProposedFix, fix_id)
        if fix is None or fix.user_id != user.id:
            raise NotFoundError("fix not found")
        return fix

    def list_for_review(self, db: Session, user: User, review_id: uuid.UUID) -> list[ProposedFix]:
        stmt = (
            select(ProposedFix)
            .where(ProposedFix.user_id == user.id, ProposedFix.review_id == review_id)
            .order_by(ProposedFix.created_at.desc())
        )
        return list(db.execute(stmt).scalars())

    def finding_for(
        self, db: Session, user: User, finding_id: uuid.UUID
    ) -> tuple[PRFinding, PRReview]:
        finding = db.get(PRFinding, finding_id)
        if finding is None:
            raise NotFoundError("finding not found")
        review = self._reviews.get(db, user, finding.pr_review_id)
        return finding, review

    # ---- FR-D1/D2: generate --------------------------------------------------------------

    async def run_generate(
        self, db: Session, *, finding_id: uuid.UUID, user_id: uuid.UUID, job_id: uuid.UUID
    ) -> None:
        user = db.get(User, user_id)
        finding = db.get(PRFinding, finding_id)
        if user is None or finding is None:
            JobService.fail(db, job_id, "finding not found")
            return
        try:
            review = self._reviews.get(db, user, finding.pr_review_id)
            repo = self._repos.get(db, user, review.repo_id)
            client = self._repos.client_for(db, user)
            analysis = repo.analysis_json or {}
            head = review.head_sha or repo.default_branch
            base_ref = repo.default_branch
            if review.pr_number is not None:
                pull = await client.get_pull(repo.full_name, review.pr_number)
                base_ref = str((pull.get("head") or {}).get("ref") or base_ref)
            JobService.mark_running(db, job_id, "reading the affected file")

            fd = _finding_dict(finding)
            text = await client.get_file_text(repo.full_name, finding.file_path, head)
            if text is None:
                raise ConflictError(f"{finding.file_path} is not readable at {head[:7]}")
            texts: dict[str, str] = {finding.file_path: text}
            windows = [
                {
                    "path": finding.file_path,
                    **window_of(text, finding.line_number, finding.end_line),
                }
            ]
            evidence_parts = []
            for path in fd["evidence"][:6]:
                if path == finding.file_path:
                    continue
                sig = signatures_from_analysis(analysis, path)
                if sig:
                    evidence_parts.append(f"### {path}\n{sig}")
            evidence = "\n".join(evidence_parts)[:3000]

            JobService.progress(db, job_id, 30, "generating fix")
            run = await self._fixer.generate(fd, windows, evidence)
            applied = await self._apply_with_fetch(client, repo, head, texts, run.output)
            if applied.errors:
                JobService.progress(db, job_id, 55, "repairing edits")
                run = await self._fixer.generate(
                    fd, windows, evidence, previous_error="\n".join(applied.errors)[:1500]
                )
                applied = await self._apply_with_fetch(client, repo, head, texts, run.output)

            diff = unified_diff(texts, applied.texts) if applied.texts else ""
            apply_ok, apply_msg = False, "; ".join(applied.errors) or "no changes produced"
            if diff and not applied.errors:
                res = await asyncio.to_thread(check_in_scratch, texts, diff)
                apply_ok, apply_msg = res.ok, res.message
            for path in run.output.affected_files:
                if path not in texts and not any(t.path == path for t in run.output.new_test_files):
                    apply_ok = False
                    apply_msg = f"{path}: not part of the repository"

            fix = ProposedFix(
                finding_id=finding.id,
                review_id=review.id,
                repo_id=repo.id,
                user_id=user.id,
                status="draft",
                diff=diff,
                edits_json={
                    "edits": [e.model_dump() for e in run.output.edits],
                    "new_test_files": [t.model_dump() for t in run.output.new_test_files],
                    "relocated": applied.relocated,
                    "tests_note": run.output.tests_note,
                    "repaired": run.repaired,
                },
                affected_json={"files": run.output.affected_files},
                rationale=run.output.rationale,
                apply_clean=apply_ok,
                apply_error=None if apply_ok else apply_msg,
                model=run.model,
                prompt_version=run.prompt_version,
                tokens_prompt=run.prompt_tokens,
                tokens_completion=run.completion_tokens,
                base_ref=base_ref,
                head_sha=head,
            )
            db.add(fix)
            audit.record(
                db,
                action="fix.generated",
                actor_user_id=user.id,
                target_type="proposed_fix",
                target_id=str(finding.id),
                metadata={
                    "repo": repo.full_name,
                    "apply_clean": apply_ok,
                    "files": run.output.affected_files,
                },
            )
            db.commit()
            db.refresh(fix)
            JobService.finish(
                db,
                job_id,
                {
                    "fix_id": str(fix.id),
                    "apply_clean": apply_ok,
                    "files": run.output.affected_files,
                },
            )
        except Exception as exc:
            log.exception("fix generation failed for finding %s", finding_id)
            JobService.fail(db, job_id, f"{type(exc).__name__}: {getattr(exc, 'message', exc)}")

    async def _apply_with_fetch(
        self, client: Any, repo: Repository, head: str, texts: dict[str, str], output: Any
    ) -> Any:
        """Fetch any additional edited files at head, then apply the structured edits."""
        for e in output.edits:
            if e.file_path not in texts and not is_excluded_path(e.file_path):
                try:
                    t = await client.get_file_text(repo.full_name, e.file_path, head)
                except NotFoundError:
                    t = None
                if t is not None:
                    texts[e.file_path] = t
        return apply_edits(texts, output.edits, output.new_test_files)

    # ---- FR-D3/D4: verify ----------------------------------------------------------------

    async def run_verify(
        self, db: Session, *, fix_id: uuid.UUID, user_id: uuid.UUID, job_id: uuid.UUID
    ) -> None:
        user = db.get(User, user_id)
        fix = db.get(ProposedFix, fix_id)
        if user is None or fix is None or fix.user_id != user_id:
            JobService.fail(db, job_id, "fix not found")
            return
        s = self._settings
        started = time.monotonic()
        stages: list[Stage] = [
            Stage("ai_fix", "pass", f"{len(fix.affected_files)} file(s) touched")
        ]
        baseline: TestCounts | None = None
        after: TestCounts | None = None
        comparison = TestComparison()
        rereview_json: dict[str, Any] | None = None
        test_command: str | None = None
        timed_out = False
        covered = False
        full_suite_ran = True
        verdict = NEEDS_MANUAL
        workspace_id: str | None = None
        log_lines: list[str] = []
        try:
            finding = db.get(PRFinding, fix.finding_id)
            review = db.get(PRReview, fix.review_id)
            repo = self._repos.get(db, user, fix.repo_id)
            if finding is None or review is None:
                raise NotFoundError("finding or review is gone")
            client = self._repos.client_for(db, user)
            analysis = repo.analysis_json or {}
            head = fix.head_sha or review.head_sha or repo.default_branch
            edits_json = fix.edits_json or {}
            from app.ai.fix_schemas import FixEdit, NewTestFile

            edits = [FixEdit.model_validate(e) for e in edits_json.get("edits", [])]
            new_tests = [
                NewTestFile.model_validate(t) for t in edits_json.get("new_test_files", [])
            ]

            JobService.mark_running(db, job_id, "preparing sandbox")
            tarball = await client.download_tarball(
                repo.full_name, head, max_bytes=s.analysis_max_archive_bytes
            )

            def pipeline() -> None:
                nonlocal baseline, after, comparison, test_command, timed_out, covered
                nonlocal full_suite_ran, verdict, workspace_id, rereview_json
                with Workspace(s.sandbox_root or None) as ws:
                    workspace_id = ws.id
                    ws.materialize(tarball, max_bytes=s.analysis_max_archive_bytes)
                    # normalize EOF newlines on touched files so `git apply` never trips on them
                    originals: dict[str, str] = {}
                    for path in fix.affected_files:
                        t = ws.read_text(path)
                        if t is not None:
                            if not t.endswith("\n"):
                                t += "\n"
                                ws.write_text(path, t)
                            originals[path] = t
                    # 2 - patch validation
                    res = git_apply(ws.path, fix.diff, check_only=True) if fix.diff else None
                    if res is None or not res.ok:
                        stages.append(
                            Stage("patch_validation", "fail", res.message if res else "empty diff")
                        )
                        verdict = FAIL
                        return
                    stages.append(Stage("patch_validation", "pass", res.message))
                    # 3 - static checks: new HIGH errors introduced by the patch?
                    applied = apply_edits(originals, edits, new_tests)
                    before = run_static_checks(
                        {p: originals[p] for p in originals}, max_findings=100
                    )
                    after_texts = {**originals, **applied.texts}
                    after_static = run_static_checks(after_texts, max_findings=100)
                    before_keys = {(f.file_path, f.rule, f.title) for f in before}
                    new_static = [
                        f for f in after_static if (f.file_path, f.rule, f.title) not in before_keys
                    ]
                    new_high = [f for f in new_static if f.severity in ("CRITICAL", "HIGH")]
                    stages.append(
                        Stage(
                            "static_checks",
                            "fail" if new_high else "pass",
                            f"{len(new_high)} new blocking error(s), {len(new_static) - len(new_high)} new minor",
                            {"new": [f.to_json() for f in new_static[:20]]},
                        )
                    )
                    if new_high:
                        verdict = FAIL
                        return
                    # 4 - baseline tests
                    test_command = analysis.get("test_command")
                    if not test_command:
                        stages.append(Stage("baseline_tests", "na", "no test command detected"))
                        stages.append(Stage("patch_and_tests", "skip", ""))
                        stages.append(Stage("regression_check", "skip", ""))
                        verdict = NEEDS_MANUAL
                        return
                    if s.sandbox_install_deps:
                        inst = ws.install_python_deps(
                            timeout=s.sandbox_install_timeout_seconds,
                            output_cap=s.sandbox_output_cap_bytes,
                            test_command=test_command,
                        )
                        if inst is None:
                            inst = ws.install_node_deps(
                                timeout=s.sandbox_install_timeout_seconds,
                                output_cap=s.sandbox_output_cap_bytes,
                            )
                        if inst is not None:
                            log_lines.append(f"[deps] {inst.command} -> exit {inst.exit_code}")
                    cmd = ws.resolve_test_command(test_command)
                    base_run = ws.run(
                        cmd,
                        timeout=s.sandbox_timeout_seconds,
                        output_cap=s.sandbox_output_cap_bytes,
                    )
                    baseline = ws.test_counts(base_run)
                    timed_out = base_run.timed_out
                    stages.append(
                        Stage(
                            "baseline_tests",
                            "pass"
                            if baseline.parsable and not timed_out and baseline.executed > 0
                            else "na",
                            f"{baseline.passed} passed, {baseline.failed} failed, {baseline.errors} errors"
                            if baseline.parsable and baseline.executed > 0
                            else (
                                "timeout"
                                if timed_out
                                else ("no tests ran" if baseline.parsable else "unparseable output")
                            ),
                            {"run": base_run.to_json(), "counts": baseline.to_json()},
                        )
                    )
                    # 5 - apply + tests
                    ap = git_apply(ws.path, fix.diff, check_only=False)
                    if not ap.ok:
                        stages.append(Stage("patch_and_tests", "fail", ap.message))
                        verdict = FAIL
                        return
                    after_run = ws.run(
                        cmd,
                        timeout=s.sandbox_timeout_seconds,
                        output_cap=s.sandbox_output_cap_bytes,
                    )
                    after = ws.test_counts(after_run)
                    timed_out = timed_out or after_run.timed_out
                    stages.append(
                        Stage(
                            "patch_and_tests",
                            "pass" if after.parsable and not after_run.timed_out else "na",
                            f"{after.passed} passed, {after.failed} failed, {after.errors} errors"
                            if after.parsable
                            else ("timeout" if after_run.timed_out else "unparseable output"),
                            {"run": after_run.to_json(), "counts": after.to_json()},
                        )
                    )
                    # 6 - regression check: compare test identities, never counts
                    comparison = compare(baseline, after)
                    counts = comparison.to_json()["counts"]
                    detail = (
                        f"{counts['new_regressions']} new regression(s), "
                        f"{counts['new_errors']} new error(s), "
                        f"{counts['pre_existing_failures']} pre-existing failure(s), "
                        f"{counts['fixed_failures']} failure(s) fixed"
                    )
                    stages.append(
                        Stage(
                            "regression_check",
                            "fail" if comparison.introduced else "pass",
                            detail,
                            {
                                "regressions": (comparison.new_regressions + comparison.new_errors)[
                                    :50
                                ],
                                "comparison": comparison.to_json(),
                            },
                        )
                    )
                    # coverage: mapped tests exist for the affected code (or the fix ships a test)
                    test_map = analysis.get("test_map", {}) or {}
                    covered = (
                        any(test_map.get(p) for p in fix.affected_files)
                        or any(
                            p.startswith(("tests/", "test/")) or "test" in p.rsplit("/", 1)[-1]
                            for p in fix.affected_files
                        )
                        or (after is not None and after.executed > 0 and not test_map)
                    )

            await asyncio.to_thread(pipeline)
            log_lines.extend([])

            # 7 - AI re-review (outside the sandbox thread; needs the event loop)
            rereview_available = False
            original_resolved = False
            new_high = new_other = 0
            if verdict != FAIL and fix.diff:
                JobService.progress(db, job_id, 80, "AI re-review")
                try:
                    patched_windows = []
                    # patched text = originals at head + edits
                    originals_head: dict[str, str] = {}
                    for path in fix.affected_files:
                        t = await client.get_file_text(repo.full_name, path, head)
                        if t is not None:
                            originals_head[path] = t
                    applied_head = apply_edits(originals_head, edits, new_tests)
                    for path, text in list(applied_head.texts.items())[:3]:
                        first_edit = next((e for e in edits if e.file_path == path), None)
                        patched_windows.append(
                            {
                                "path": path,
                                **window_of(
                                    text,
                                    first_edit.start_line if first_edit else None,
                                    None,
                                    radius=30,
                                ),
                            }
                        )
                    rr = await self._fixer.rereview(
                        _finding_dict(finding), fix.diff, patched_windows
                    )
                    rereview_available = True
                    original_resolved = rr.output.original_issue_resolved
                    allowed = set(fix.affected_files)
                    issues = [i for i in rr.output.new_issues if i.file_path in allowed]
                    # Attribution is evidence-based, not the model's opinion: an issue belongs to
                    # this fix only if it sits on a line the patch actually wrote. Anything else
                    # was already in the file and is reported as pre-existing.
                    introduced = [i for i in issues if _written_by(applied_head.ranges, i)]
                    pre_existing = [i for i in issues if not _written_by(applied_head.ranges, i)]
                    new_high = sum(1 for i in introduced if i.severity in ("CRITICAL", "HIGH"))
                    new_other = len(introduced) - new_high
                    rereview_json = {
                        "original_issue_resolved": original_resolved,
                        "reason": rr.output.reason,
                        "introduced": [i.model_dump() for i in introduced],
                        "pre_existing": [i.model_dump() for i in pre_existing],
                        "counts": {
                            "introduced": len(introduced),
                            "pre_existing": len(pre_existing),
                        },
                        "new_issues": [i.model_dump() for i in introduced],
                        "dropped": len(rr.output.new_issues) - len(issues),
                        "model": rr.model,
                        "finding_id": str(finding.id),
                    }
                    stages.append(
                        Stage(
                            "ai_rereview",
                            "pass"
                            if original_resolved and not new_high
                            else ("fail" if new_high else "na"),
                            f"resolved={original_resolved}, new issues: {new_high} blocking / {new_other} minor",
                        )
                    )
                except (DependencyUnavailable, AIOutputInvalid) as exc:
                    stages.append(Stage("ai_rereview", "na", f"unavailable: {exc.message}"))
            else:
                stages.append(Stage("ai_rereview", "skip", "short-circuited by an earlier FAIL"))

            # 8 - verdict engine (pure rules)
            if verdict != FAIL or any(st.status == "fail" for st in stages):
                verdict = decide(
                    apply_ok=not any(
                        st.stage in ("patch_validation", "patch_and_tests") and st.status == "fail"
                        for st in stages
                    ),
                    static_new_high=sum(
                        1 for st in stages if st.stage == "static_checks" and st.status == "fail"
                    ),
                    tests_available=bool(test_command),
                    baseline=baseline,
                    after=after,
                    timed_out=timed_out,
                    comparison=comparison,
                    covered=covered,
                    full_suite_ran=full_suite_ran,
                    rereview_available=rereview_available,
                    original_resolved=original_resolved,
                    new_high=new_high,
                    new_other=new_other,
                )
            stages.append(Stage("verdict", "pass" if verdict == "PASS" else "na", verdict))

            result = VerificationResult(
                fix_id=fix.id,
                verdict=verdict,
                stages_json={"stages": [st.to_json() for st in stages]},
                test_command=test_command,
                baseline_json=baseline.to_json() if baseline else None,
                after_json=after.to_json() if after else None,
                regressions_json={
                    "items": comparison.new_regressions + comparison.new_errors,
                    "comparison": comparison.to_json(),
                },
                rereview_json=rereview_json,
                output="\n".join(log_lines)[:200_000],
                workspace_id=workspace_id,
                duration_ms=int((time.monotonic() - started) * 1000),
            )
            db.add(result)
            fix.status = "verified" if fix.status in ("draft", "verified") else fix.status
            audit.record(
                db,
                action="fix.verified",
                actor_user_id=user.id,
                target_type="proposed_fix",
                target_id=str(fix.id),
                metadata={
                    "verdict": verdict,
                    "test_command": test_command,
                    "workspace": workspace_id,
                },
            )
            db.commit()
            db.refresh(result)
            JobService.finish(
                db,
                job_id,
                {"fix_id": str(fix.id), "verification_id": str(result.id), "verdict": verdict},
            )
        except Exception as exc:
            log.exception("verification failed for fix %s", fix_id)
            JobService.fail(db, job_id, f"{type(exc).__name__}: {getattr(exc, 'message', exc)}")

    # ---- FR-D5: human decision -------------------------------------------------------------

    def accept(self, db: Session, user: User, fix: ProposedFix) -> ProposedFix:
        if fix.status in ("pushed",):
            raise ConflictError("fix already pushed")
        if not fix.verifications:
            raise ConflictError(
                "verify the fix before accepting it", details={"code": "verify_first"}
            )
        fix.status = "accepted"
        fix.accepted_at = datetime.now(UTC)
        audit.record(
            db,
            action="fix.accepted",
            actor_user_id=user.id,
            target_type="proposed_fix",
            target_id=str(fix.id),
        )
        db.commit()
        db.refresh(fix)
        return fix

    def reject(self, db: Session, user: User, fix: ProposedFix) -> ProposedFix:
        if fix.status == "pushed":
            raise ConflictError("a pushed fix cannot be rejected here - close the PR on GitHub")
        fix.status = "rejected"
        fix.rejected_at = datetime.now(UTC)
        audit.record(
            db,
            action="fix.rejected",
            actor_user_id=user.id,
            target_type="proposed_fix",
            target_id=str(fix.id),
        )
        db.commit()
        db.refresh(fix)
        return fix

    # ---- ADR-0006: push to a kio/fix-* branch and open a PR ---------------------------------

    async def push(self, db: Session, user: User, fix: ProposedFix) -> ProposedFix:
        if not self._settings.github_writes_enabled:
            raise ConflictError(
                "GitHub writes are disabled on this deployment", details={"code": "writes_disabled"}
            )
        if fix.status != "accepted":
            raise ConflictError(
                "only an accepted fix can be pushed", details={"status": fix.status}
            )
        if not fix.apply_clean or not fix.diff:
            raise ConflictError("this fix does not apply cleanly; it cannot be pushed")
        finding = db.get(PRFinding, fix.finding_id)
        repo = self._repos.get(db, user, fix.repo_id)
        client = self._repos.client_for(db, user)
        from app.ai.fix_schemas import FixEdit, NewTestFile

        edits_json = fix.edits_json or {}
        edits = [FixEdit.model_validate(e) for e in edits_json.get("edits", [])]
        new_tests = [NewTestFile.model_validate(t) for t in edits_json.get("new_test_files", [])]
        head = fix.head_sha or repo.default_branch
        originals: dict[str, str] = {}
        for path in fix.affected_files:
            t = await client.get_file_text(repo.full_name, path, head)
            if t is not None:
                originals[path] = t
        applied = apply_edits(originals, edits, new_tests)
        if applied.errors or not applied.texts:
            raise ConflictError(
                "the repository changed since the fix was generated - regenerate the fix",
                details={"errors": applied.errors[:5]},
            )
        # `head` may be a branch name (repository reviews record the analysed branch),
        # so resolve it before touching the Git Data API - both the base tree and the
        # commit parent need a real SHA.
        base = await client.resolve_commit(repo.full_name, head)
        base_sha, base_tree = base["sha"], base["tree_sha"]
        entries = []
        for path, text in applied.texts.items():
            blob = await client.create_blob(repo.full_name, text)
            entries.append({"path": path, "mode": "100644", "type": "blob", "sha": blob})
        tree = await client.create_tree(repo.full_name, base_tree, entries)
        verdict = fix.verifications[-1].verdict if fix.verifications else "UNVERIFIED"
        title = f"fix: {finding.title if finding else 'KIO fix'}"[:72]
        message = (
            f"{title}\n\n{fix.rationale or ''}\n\nKIO verification: {verdict}\n"
            f"Finding: {finding.file_path if finding else ''}"
            f"{f':{finding.line_number}' if finding and finding.line_number else ''}\n\n"
            "AI-generated by KIO; reviewed and approved by a human before this push."
        )
        commit = await client.create_commit(repo.full_name, message, tree, [base_sha])
        branch = f"kio/fix-{fix.id.hex[:8]}"
        try:
            await client.create_ref(repo.full_name, f"refs/heads/{branch}", commit)
        except KIOError as exc:
            raise ConflictError(
                f"could not create branch {branch} on GitHub - it may already exist; delete it or regenerate the fix",
                details={"branch": branch, "github": exc.message},
            ) from exc
        body = _pr_body(fix, finding, verdict)
        pull = await client.create_pull(
            repo.full_name,
            title=f"[KIO] {title[5:]}",
            head=branch,
            base=fix.base_ref or repo.default_branch,
            body=body,
        )
        fix.status = "pushed"
        fix.pushed_branch = branch
        fix.pushed_commit_sha = commit
        fix.pushed_pr_url = pull.get("html_url")
        fix.pushed_at = datetime.now(UTC)
        audit.record(
            db,
            action="fix.pushed",
            actor_user_id=user.id,
            target_type="proposed_fix",
            target_id=str(fix.id),
            metadata={
                "repo": repo.full_name,
                "branch": branch,
                "commit": commit,
                "pr": pull.get("html_url"),
                "verdict": verdict,
            },
        )
        db.commit()
        db.refresh(fix)
        return fix


def _pr_body(fix: ProposedFix, finding: PRFinding | None, verdict: str) -> str:
    lines = ["## KIO fix", ""]
    if finding:
        lines += [
            f"**Finding:** [{finding.severity}] {finding.title}",
            f"`{finding.file_path}`" + (f" L{finding.line_number}" if finding.line_number else ""),
            "",
        ]
    lines += [fix.rationale or "", "", f"**Verification verdict:** `{verdict}`"]
    if fix.verifications:
        v = fix.verifications[-1]
        for st in (v.stages_json or {}).get("stages", []):
            lines.append(
                f"- {st.get('stage')}: {st.get('status')} {st.get('detail') or ''}".rstrip()
            )
    lines += [
        "",
        "_AI-generated by KIO; a human reviewed the verified diff and approved this pull request. KIO never merges._",
    ]
    return "\n".join(lines)


def encode_content(text: str) -> str:
    return base64.b64encode(text.encode("utf-8")).decode("ascii")


def validate_finding_for_fix(finding: PRFinding) -> None:
    if is_excluded_path(finding.file_path):
        raise ValidationFailed(
            "this finding points at a binary or generated file; no fix can be generated"
        )
