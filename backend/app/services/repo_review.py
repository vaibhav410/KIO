"""Repository-level review (no pull request needed).

CodeRabbit-style: the repository is reviewed as a set of *synthetic diffs* (whole files rendered
as added hunks, or the compare diff of the last N commits), chunked so each LLM call stays inside
the same 12K budget a PR review uses. Everything downstream - Context Engine retrieval, prompt,
Pydantic validation, hallucination filter, approval gate - is unchanged.

Scopes:
- auto     : hotspot files picked deterministically from analysis_json (routes, models, most
             depended-on modules) - "just read my repo".
- changes  : files touched by the last N commits on the default branch (GitHub compare API).
- files    : explicit paths chosen by the user.
"""

from __future__ import annotations

from typing import Any

from app.services.context_engine.budget import estimate_tokens
from app.services.context_engine.diff_parser import is_excluded_path

Hotspot = dict[str, Any]

_SKIP_NAMES = {"__init__.py", "conftest.py", "setup.py", "index.ts", "index.js"}


def select_hotspots(analysis: dict[str, Any], *, limit: int = 8) -> list[Hotspot]:
    """Deterministic ranking: dependents x2 + route handlers +5 + models +2 + size bonus."""
    reverse = analysis.get("reverse_imports", {}) or {}
    route_files = {
        str(r.get("handler", "")).split(":")[0] for r in analysis.get("routes", []) or []
    }
    out: list[Hotspot] = []
    for t in analysis.get("tree", []) or []:
        path = str(t.get("path", ""))
        size = int(t.get("size", 0) or 0)
        if t.get("role") != "source" or size == 0 or is_excluded_path(path):
            continue
        if path.rsplit("/", 1)[-1] in _SKIP_NAMES:
            continue
        dependents = len(reverse.get(path, []) or [])
        reasons: list[str] = []
        score = dependents * 2.0
        if dependents:
            reasons.append(f"{dependents} dependents")
        if path in route_files:
            score += 5
            reasons.append("route handler")
        low = path.lower()
        if "/models/" in low or low.startswith("models/") or low.endswith("models.py"):
            score += 2
            reasons.append("data model")
        if "/services/" in low or "/core/" in low:
            score += 1
            reasons.append("service/core")
        score += min(size / 20_000, 2.0)
        if not reasons:
            reasons.append("large source file")
        out.append(
            {"path": path, "score": round(score, 2), "size": size, "reason": ", ".join(reasons)}
        )
    out.sort(key=lambda h: (-h["score"], h["path"]))
    return out[:limit]


def synthetic_file(path: str, text: str) -> dict[str, Any]:
    """Render a whole file as one added hunk so the PR pipeline can consume it unchanged."""
    lines = text.splitlines()
    patch = f"@@ -0,0 +1,{len(lines)} @@\n" + "\n".join("+" + line for line in lines)
    return {
        "filename": path,
        "status": "added",
        "additions": len(lines),
        "deletions": 0,
        "patch": patch,
        "synthetic": True,
    }


def chunk_files(
    files: list[dict[str, Any]], *, budget_tokens: int, max_chunks: int
) -> list[list[dict[str, Any]]]:
    """Group files so each chunk's diff fits the diff budget; oversized files are trimmed."""
    chunks: list[list[dict[str, Any]]] = []
    cur: list[dict[str, Any]] = []
    cur_tokens = 0
    max_chars = budget_tokens * 3  # ~ tokens*4/1.1, keep a margin
    for f in files:
        patch = f.get("patch") or ""
        if estimate_tokens(patch) > budget_tokens:
            f = {**f, "patch": trim_patch(patch, max_chars), "trimmed": True}
            patch = f["patch"]
        t = estimate_tokens(patch) + 20
        if cur and cur_tokens + t > budget_tokens:
            chunks.append(cur)
            cur, cur_tokens = [], 0
        cur.append(f)
        cur_tokens += t
    if cur:
        chunks.append(cur)
    return chunks[:max_chunks]


TRUNCATION_MARK = (
    "[KIO: truncated here for token budget - {n} more line(s) not shown; NOT a syntax error]"
)


def trim_patch(patch: str, max_chars: int) -> str:
    """Cut a patch on a line boundary and say so explicitly, so the model never mistakes the
    cut for broken code. Synthetic whole-file hunks get their header count corrected."""
    lines = patch.splitlines()
    if not lines:
        return patch
    header, body = lines[0], lines[1:]
    kept: list[str] = []
    used = len(header) + 1
    for line in body:
        if used + len(line) + 1 > max_chars:
            break
        kept.append(line)
        used += len(line) + 1
    missing = len(body) - len(kept)
    marker = "+# " + TRUNCATION_MARK.format(n=missing)
    if header.startswith("@@ -0,0 +1,"):
        header = f"@@ -0,0 +1,{len(kept) + 1} @@"
    return "\n".join([header, *kept, marker])


def scope_title(mode: str, *, count: int, branch: str, commits: int) -> str:
    if mode == "changes":
        return f"Last {commits} commits on {branch} ({count} files)"
    if mode == "files":
        return f"Selected files ({count})"
    return f"Repository hotspots ({count} files)"
