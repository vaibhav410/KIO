"""Weekly report metrics (FR-E2).

Every number is counted, never estimated: KIO's own tables for review/fix activity, GitHub for
pull-request and issue activity in the same window. GitHub failures degrade the report to
KIO-only metrics with the error recorded - they never fail the job.
"""

from __future__ import annotations

import logging
import uuid
from datetime import UTC, datetime, timedelta
from typing import Any

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.core.errors import KIOError
from app.models import Job, PRFinding, PRReview, Repository
from app.models.fix import ProposedFix, VerificationResult

log = logging.getLogger(__name__)

MAX_REPOS_FROM_GITHUB = 6
SEVERITIES = ("CRITICAL", "HIGH", "MEDIUM", "LOW", "INFO")


def as_utc(dt: datetime) -> datetime:
    """SQLite hands back naive datetimes, Postgres aware ones. Normalise before comparing."""
    return dt.replace(tzinfo=UTC) if dt.tzinfo is None else dt.astimezone(UTC)


def week_window(end: datetime | None = None) -> tuple[datetime, datetime]:
    """The seven days ending at `end` (default: now, UTC)."""
    finish = as_utc(end or datetime.now(UTC))
    return finish - timedelta(days=7), finish


def _parse(value: Any) -> datetime | None:
    if not value:
        return None
    try:
        return datetime.fromisoformat(str(value).replace("Z", "+00:00")).astimezone(UTC)
    except ValueError:
        return None


def _in_window(dt: datetime | None, start: datetime, end: datetime) -> bool:
    return dt is not None and start <= dt <= end


def collect_kio_metrics(
    db: Session,
    user_id: uuid.UUID,
    start: datetime,
    end: datetime,
    repo_id: uuid.UUID | None,
) -> dict[str, Any]:
    """Counts from KIO's own records. Pure SQL aggregation - no network, no model."""

    def window(stmt: Any, column: Any) -> Any:
        return stmt.where(column >= start, column <= end)

    review_q = select(PRReview).where(PRReview.user_id == user_id)
    if repo_id:
        review_q = review_q.where(PRReview.repo_id == repo_id)
    reviews = list(db.execute(window(review_q, PRReview.created_at)).scalars())

    finding_q = (
        select(PRFinding)
        .join(PRReview, PRFinding.pr_review_id == PRReview.id)
        .where(PRReview.user_id == user_id)
    )
    if repo_id:
        finding_q = finding_q.where(PRReview.repo_id == repo_id)
    findings = list(db.execute(window(finding_q, PRFinding.created_at)).scalars())

    fix_q = select(ProposedFix).where(ProposedFix.user_id == user_id)
    if repo_id:
        fix_q = fix_q.where(ProposedFix.repo_id == repo_id)
    fixes = list(db.execute(window(fix_q, ProposedFix.created_at)).scalars())

    ver_q = (
        select(VerificationResult)
        .join(ProposedFix, VerificationResult.fix_id == ProposedFix.id)
        .where(ProposedFix.user_id == user_id)
    )
    if repo_id:
        ver_q = ver_q.where(ProposedFix.repo_id == repo_id)
    verifications = list(db.execute(window(ver_q, VerificationResult.created_at)).scalars())

    jobs = list(
        db.execute(window(select(Job).where(Job.user_id == user_id), Job.created_at)).scalars()
    )
    job_kinds: dict[str, dict[str, int]] = {}
    for j in jobs:
        bucket = job_kinds.setdefault(j.kind, {"total": 0, "done": 0, "failed": 0})
        bucket["total"] += 1
        if j.status == "done":
            bucket["done"] += 1
        elif j.status == "failed":
            bucket["failed"] += 1
    done = sum(b["done"] for b in job_kinds.values())
    failed = sum(b["failed"] for b in job_kinds.values())
    finished = done + failed

    repos_q = select(func.count()).select_from(Repository).where(Repository.user_id == user_id)
    connected = int(db.execute(repos_q).scalar_one())
    analyzed = int(db.execute(repos_q.where(Repository.analysis_status == "done")).scalar_one())

    def by(items: list[Any], attr: str, keys: tuple[str, ...] | None = None) -> dict[str, int]:
        out: dict[str, int] = dict.fromkeys(keys, 0) if keys else {}
        for it in items:
            key = str(getattr(it, attr))
            out[key] = out.get(key, 0) + 1
        return out

    return {
        "reviews": {
            "created": len(reviews),
            "pr_reviews": sum(1 for r in reviews if r.pr_number is not None),
            "repo_reviews": sum(1 for r in reviews if r.pr_number is None),
            "by_status": by(reviews, "status"),
            "approved": sum(
                1
                for r in reviews
                if r.approved_at and _in_window(as_utc(r.approved_at), start, end)
            ),
            "posted": sum(1 for r in reviews if r.posted_at is not None),
        },
        "findings": {
            "total": len(findings),
            "by_severity": by(findings, "severity", SEVERITIES),
            "by_status": by(findings, "status"),
            "needs_verification": sum(1 for f in findings if f.needs_verification),
            "from_static": sum(
                1 for f in findings if (f.context_json or {}).get("source") == "static"
            ),
        },
        "fixes": {
            "generated": len(fixes),
            "by_status": by(fixes, "status"),
            "apply_clean": sum(1 for f in fixes if f.apply_clean),
            "pushed": sum(1 for f in fixes if f.status == "pushed"),
        },
        "verifications": {
            "runs": len(verifications),
            "by_verdict": by(verifications, "verdict"),
            "regressions": sum(
                len((v.regressions_json or {}).get("items", [])) for v in verifications
            ),
        },
        "jobs": {
            "total": len(jobs),
            "done": done,
            "failed": failed,
            "success_rate": round(done / finished, 3) if finished else None,
            "by_kind": job_kinds,
        },
        "repositories": {"connected": connected, "analyzed": analyzed},
    }


async def collect_github_metrics(
    client: Any, repos: list[Repository], start: datetime, end: datetime
) -> tuple[dict[str, Any], str | None]:
    """PR + issue activity per repository in the window. Read-only; capped for the free tier."""
    per_repo: list[dict[str, Any]] = []
    error: str | None = None
    totals = {"opened": 0, "merged": 0, "closed": 0, "open_now": 0, "open_issues": 0}
    for repo in repos[:MAX_REPOS_FROM_GITHUB]:
        try:
            pulls = await client.list_pulls(repo.full_name, state="all")
            issues = await client.list_open_issues(repo.full_name)
        except KIOError as exc:
            error = exc.message
            log.info("weekly report: GitHub unavailable for %s (%s)", repo.full_name, exc.message)
            continue
        opened = merged = closed = open_now = 0
        merged_prs: list[dict[str, Any]] = []
        for p in pulls:
            created = _parse(p.get("created_at"))
            merged_at = _parse(p.get("merged_at"))
            closed_at = _parse(p.get("closed_at"))
            if _in_window(created, start, end):
                opened += 1
            if _in_window(merged_at, start, end):
                merged += 1
                merged_prs.append(
                    {
                        "number": p.get("number"),
                        "title": str(p.get("title") or "")[:160],
                        "url": p.get("html_url"),
                    }
                )
            elif _in_window(closed_at, start, end):
                closed += 1
            if str(p.get("state")) == "open":
                open_now += 1
        counts = {
            "opened": opened,
            "merged": merged,
            "closed": closed,
            "open_now": open_now,
            "open_issues": len([i for i in issues if not i.get("pull_request")]),
        }
        per_repo.append({"repo": repo.full_name, **counts, "merged_prs": merged_prs[:10]})
        for key, value in counts.items():
            totals[key] += value
    return {"totals": totals, "repos": per_repo, "counted_repos": len(per_repo)}, error


def metrics_prompt_text(metrics: dict[str, Any], window: dict[str, str]) -> str:
    k, g = metrics["kio"], metrics.get("github") or {}
    t = g.get("totals", {})
    lines = [
        f"## Week {window['start'][:10]} to {window['end'][:10]} (UTC)",
        "",
        "### KIO activity",
        f"reviews created: {k['reviews']['created']} ({k['reviews']['pr_reviews']} on pull requests, {k['reviews']['repo_reviews']} repository-wide)",
        f"review status now: {k['reviews']['by_status']}",
        f"findings: {k['findings']['total']} by severity {k['findings']['by_severity']}, status {k['findings']['by_status']}, {k['findings']['needs_verification']} need verification, {k['findings']['from_static']} from deterministic static checks",
        f"fixes generated: {k['fixes']['generated']}, status {k['fixes']['by_status']}, pushed as pull requests: {k['fixes']['pushed']}",
        f"verification runs: {k['verifications']['runs']}, verdicts {k['verifications']['by_verdict']}, regressions caught: {k['verifications']['regressions']}",
        f"background jobs: {k['jobs']['total']} ({k['jobs']['failed']} failed, success rate {k['jobs']['success_rate']})",
        f"repositories: {k['repositories']['connected']} connected, {k['repositories']['analyzed']} analysed",
        "",
        "### GitHub activity",
        f"pull requests opened: {t.get('opened', 0)}, merged: {t.get('merged', 0)}, closed without merge: {t.get('closed', 0)}, open right now: {t.get('open_now', 0)}",
        f"open issues across counted repositories: {t.get('open_issues', 0)} (from {g.get('counted_repos', 0)} repositories)",
    ]
    for r in g.get("repos", [])[:6]:
        lines.append(
            f"- {r['repo']}: {r['opened']} opened / {r['merged']} merged / {r['closed']} closed / {r['open_issues']} open issues"
        )
    return "\n".join(lines)


def deterministic_summary(metrics: dict[str, Any]) -> str:
    k = metrics["kio"]
    t = (metrics.get("github") or {}).get("totals", {})
    sev = k["findings"]["by_severity"]
    return (
        f"{k['reviews']['created']} review(s) produced {k['findings']['total']} finding(s) "
        f"({sev.get('HIGH', 0)} high, {sev.get('CRITICAL', 0)} critical); "
        f"{k['fixes']['generated']} fix(es) generated and {k['verifications']['runs']} verified. "
        f"On GitHub: {t.get('opened', 0)} pull request(s) opened and {t.get('merged', 0)} merged."
    )


def render_markdown(
    *,
    window: dict[str, str],
    scope_label: str,
    metrics: dict[str, Any],
    narrative: Any | None,
    llm_error: str | None,
    github_error: str | None,
    vercel_error: str | None = None,
) -> str:
    k = metrics["kio"]
    g = metrics.get("github") or {}
    t = g.get("totals", {})
    sev = k["findings"]["by_severity"]
    rate = k["jobs"]["success_rate"]
    lines = [
        f"# Weekly engineering report - {scope_label}",
        "",
        f"**Week:** {window['start'][:10]} to {window['end'][:10]} (UTC)",
        "",
        "## Summary",
        "",
        (narrative.summary if narrative and narrative.summary else deterministic_summary(metrics)),
        "",
        "## Numbers",
        "",
        "| Metric | Value |",
        "|---|---|",
        f"| Reviews created | {k['reviews']['created']} |",
        f"| - on pull requests | {k['reviews']['pr_reviews']} |",
        f"| - repository-wide | {k['reviews']['repo_reviews']} |",
        f"| Reviews posted to GitHub | {k['reviews']['posted']} |",
        f"| Findings | {k['findings']['total']} |",
        f"| - critical / high | {sev.get('CRITICAL', 0)} / {sev.get('HIGH', 0)} |",
        f"| - medium / low / info | {sev.get('MEDIUM', 0)} / {sev.get('LOW', 0)} / {sev.get('INFO', 0)} |",
        f"| - from deterministic checks | {k['findings']['from_static']} |",
        f"| - need verification | {k['findings']['needs_verification']} |",
        f"| Fixes generated | {k['fixes']['generated']} |",
        f"| - pushed as pull requests | {k['fixes']['pushed']} |",
        f"| Verification runs | {k['verifications']['runs']} |",
        f"| - regressions caught | {k['verifications']['regressions']} |",
        f"| Background jobs | {k['jobs']['total']} ({k['jobs']['failed']} failed) |",
        f"| Job success rate | {rate if rate is not None else 'n/a'} |",
        f"| Repositories connected / analysed | {k['repositories']['connected']} / {k['repositories']['analyzed']} |",
        "",
    ]
    if k["verifications"]["by_verdict"]:
        verdicts = ", ".join(f"{v} x {n}" for v, n in k["verifications"]["by_verdict"].items())
        lines += [f"**Verification verdicts:** {verdicts}", ""]

    lines += ["## GitHub activity", ""]
    if github_error:
        lines += [
            f"> GitHub data was unavailable for this run ({github_error}). KIO's own numbers above are unaffected.",
            "",
        ]
    lines += [
        "| Metric | Value |",
        "|---|---|",
        f"| Pull requests opened | {t.get('opened', 0)} |",
        f"| Merged | {t.get('merged', 0)} |",
        f"| Closed without merge | {t.get('closed', 0)} |",
        f"| Open right now | {t.get('open_now', 0)} |",
        f"| Open issues | {t.get('open_issues', 0)} |",
        "",
    ]
    if g.get("repos"):
        lines += [
            "| Repository | Opened | Merged | Closed | Open issues |",
            "|---|---|---|---|---|",
        ]
        lines += [
            f"| `{r['repo']}` | {r['opened']} | {r['merged']} | {r['closed']} | {r['open_issues']} |"
            for r in g["repos"]
        ]
        lines.append("")
        merged = [(r["repo"], p) for r in g["repos"] for p in r.get("merged_prs", [])]
        if merged:
            lines += ["### Merged this week", ""]
            lines += [f"- `{repo}` #{p['number']} {p['title']}" for repo, p in merged[:15]]
            lines.append("")

    v = metrics.get("vercel")
    if v or vercel_error:
        lines += ["## Deployments", ""]
    if vercel_error:
        lines += [
            f"> Vercel data was unavailable for this run ({vercel_error}). "
            "Everything above is unaffected.",
            "",
        ]
    if v:
        avg = f"{v['avg_build_seconds']}s" if v["avg_build_seconds"] is not None else "n/a"
        lines += [
            "| Metric | Value |",
            "|---|---|",
            f"| Project | `{v['project']}` |",
            f"| Deployments | {v['total']} |",
            f"| - production / preview | {v['production']} / {v['preview']} |",
            f"| - succeeded / failed | {v['succeeded']} / {v['failed']} |",
            f"| Average build time | {avg} |",
            "",
        ]
        last = v.get("last_production")
        if last:
            lines += [
                f"**Last production deploy:** {last['state']} - "
                f"{last.get('message') or 'no commit message'}",
                "",
            ]
        if v["failures"]:
            lines += ["### Failed deployments", ""]
            lines += [
                f"- `{f['ref'] or '?'}` ({f['environment']}) {f['message'] or ''}".rstrip()
                for f in v["failures"]
            ]
            lines.append("")

    if narrative:
        for heading, items in (
            ("Highlights", narrative.highlights),
            ("Risks", narrative.risks),
            ("Suggested next steps", narrative.next_steps),
        ):
            if items:
                lines += [f"## {heading}", ""] + [f"- {i}" for i in items] + [""]
    if llm_error:
        lines += [
            f"> The narrative writer was unavailable for this run ({llm_error}); every number above is counted, not generated.",
            "",
        ]

    lines += [
        "---",
        "",
        "_Generated by KIO. Numbers are counted from KIO's records and the GitHub API; "
        "prose is AI-generated and labelled as such._",
    ]
    return "\n".join(lines)
