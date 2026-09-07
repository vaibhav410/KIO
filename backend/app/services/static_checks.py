"""Deterministic static checks - the first review layer, no LLM involved.

Python files go through ruff (pyflakes + bugbear + syntax + selected security rules) fed on
stdin, so repository code is parsed by a KIO-side tool and never executed (AI Engine Spec §4).
Every language also gets a small set of regex rules (hardcoded credentials, eval/innerHTML,
empty catch blocks, debug leftovers, unresolved markers).

Findings from here are exact (rule id, line) and are stored as `source="static"`; they are
also handed to the AI reviewer as hints so the model spends its budget on logic, not lint.
"""

from __future__ import annotations

import json
import logging
import re
import shutil
import subprocess
import sys
import tempfile
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

log = logging.getLogger(__name__)

RUFF_SELECT = "F,B,E9,E722,PLE,S102,S105,S106,S107,S307,S602,S605"
RUFF_TIMEOUT_SECONDS = 20
MAX_FILE_CHARS = 200_000

TEXT_EXTENSIONS = {
    ".py",
    ".js",
    ".jsx",
    ".ts",
    ".tsx",
    ".mjs",
    ".cjs",
    ".go",
    ".rb",
    ".java",
    ".kt",
    ".php",
    ".cs",
    ".rs",
    ".swift",
    ".vue",
    ".svelte",
}
JS_EXTENSIONS = {".js", ".jsx", ".ts", ".tsx", ".mjs", ".cjs", ".vue", ".svelte"}

SEVERITY_ORDER = {"HIGH": 0, "MEDIUM": 1, "LOW": 2}

Span = tuple[int, int]


@dataclass
class StaticFinding:
    file_path: str
    line_number: int | None
    severity: str
    issue_type: str
    title: str
    explanation: dict[str, str]
    suggested_fix: str | None
    rule: str
    tool: str
    evidence: list[str] = field(default_factory=list)
    end_line: int | None = None
    fixed_code: str | None = None

    def to_json(self) -> dict[str, Any]:
        return {
            "file_path": self.file_path,
            "line_number": self.line_number,
            "severity": self.severity,
            "issue_type": self.issue_type,
            "title": self.title,
            "explanation": self.explanation,
            "suggested_fix": self.suggested_fix,
            "rule": self.rule,
            "tool": self.tool,
            "evidence": self.evidence or [self.file_path],
            "end_line": self.end_line,
            "fixed_code": self.fixed_code,
        }


# ---- ruff (Python) -------------------------------------------------------------------------

_HIGH_PREFIXES = ("E9", "PLE", "S102", "S307", "S602", "S605")
_HIGH_CODES = {"F821", "F822", "F823", "F701", "F702", "F704", "F706", "F707"}
_LOW_CODES = {"F401", "F841", "F541", "F811"}


def _ruff_severity(code: str) -> str:
    if code in _HIGH_CODES or code.startswith(_HIGH_PREFIXES):
        return "HIGH"
    if code in _LOW_CODES:
        return "LOW"
    return "MEDIUM"


def _ruff_issue_type(code: str) -> str:
    if code.startswith("E9"):
        return "syntax_error"
    if code in {"F821", "F822", "F823"} or code.startswith("PLE"):
        return "broken_dependency"
    if code.startswith("S"):
        return "security"
    if code in _LOW_CODES:
        return "dead_code"
    if code == "E722" or code in {"B902", "B904"}:
        return "error_handling"
    return "logic_error"


def _offset(lines_start: list[int], row: int, col: int) -> int:
    """(1-based row, 1-based col) -> absolute offset into the text."""
    idx = min(max(row - 1, 0), len(lines_start) - 1)
    return lines_start[idx] + max(col - 1, 0)


def fixed_snippet(text: str, edits: list[dict[str, Any]], row: int, end_row: int) -> str | None:
    """Apply ruff's edits to the file text and return the corrected lines for [row, end_row].
    Returns "" when the fix deletes those lines entirely."""
    if not edits:
        return None
    lines_start = [0]
    for line in text.splitlines(keepends=True):
        lines_start.append(lines_start[-1] + len(line))
    spans: list[tuple[int, int, str]] = []
    for e in edits:
        loc, end = e.get("location") or {}, e.get("end_location") or {}
        try:
            a = _offset(lines_start, int(loc["row"]), int(loc["column"]))
            b = _offset(lines_start, int(end["row"]), int(end["column"]))
        except (KeyError, TypeError, ValueError):
            return None
        spans.append((a, b, str(e.get("content") or "")))
    spans.sort()
    new_text = text
    delta_before = 0
    delta_in = 0
    range_a, range_b = _offset(lines_start, row, 1), _offset(lines_start, end_row + 1, 1)
    for a, b, content in reversed(spans):
        new_text = new_text[:a] + content + new_text[b:]
    for a, b, content in spans:
        d = content.count("\n") - text[a:b].count("\n")
        if b <= range_a:
            delta_before += d
        elif a < range_b:
            delta_in += d
    new_lines = new_text.split("\n")
    start = row - 1 + delta_before
    stop = end_row + delta_before + delta_in
    snippet = new_lines[start:stop]
    return "\n".join(snippet)


def _ruff_findings(path: str, text: str, items: list[dict[str, Any]]) -> list[StaticFinding]:
    """Turn ruff's JSON diagnostics for one file into KIO findings."""
    out: list[StaticFinding] = []
    for it in items:
        code = str(it.get("code") or "")
        if not code:
            continue
        line = (it.get("location") or {}).get("row")
        end_row = (it.get("end_location") or {}).get("row") or line
        fix = it.get("fix") or {}
        message = str(it.get("message") or it.get("name") or code)
        sev = _ruff_severity(code)
        out.append(
            StaticFinding(
                file_path=path,
                line_number=int(line) if line else None,
                severity=sev,
                issue_type=_ruff_issue_type(code),
                title=f"{message} [{code}]",
                explanation={
                    "what": message,
                    "where": f"{path}:{line}" if line else path,
                    "why": f"ruff rule {code} ({it.get('name') or 'static check'})",
                    "impact": _impact(sev),
                },
                suggested_fix=str(fix.get("message")) if fix.get("message") else None,
                rule=code,
                tool="ruff",
                end_line=int(end_row) if end_row else None,
                fixed_code=(
                    fixed_snippet(
                        text, list(fix.get("edits") or []), int(line), int(end_row or line)
                    )
                    if line and fix.get("edits")
                    else None
                ),
            )
        )
    return out


def ruff_batch(files: dict[str, str]) -> dict[str, list[StaticFinding]]:
    """Check every Python file in ONE ruff process.

    Spawning a subprocess costs ~250 ms on Windows, so one process per file dominated review
    latency (2 s for ten files). The files are written into a throwaway directory and scanned
    together; `--isolated` keeps any config in the real filesystem out of the run, and the repo
    code is still only parsed, never executed.
    """
    if not files:
        return {}
    root = Path(tempfile.mkdtemp(prefix="kio-static-"))
    try:
        for path, text in files.items():
            target = root / path
            if root.resolve() not in target.resolve().parents:
                continue  # refuse anything that escapes the scratch directory
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_text(text, encoding="utf-8", errors="replace")
        cmd = [
            sys.executable,
            "-m",
            "ruff",
            "check",
            str(root),
            "--output-format",
            "json",
            "--select",
            RUFF_SELECT,
            "--no-cache",
            "--isolated",
        ]
        try:
            proc = subprocess.run(  # noqa: S603 - fixed argv over a directory KIO just created
                cmd,
                capture_output=True,
                text=True,
                timeout=RUFF_TIMEOUT_SECONDS,
                encoding="utf-8",
                errors="replace",
            )
        except (OSError, subprocess.TimeoutExpired) as exc:
            log.warning("ruff unavailable (%s)", type(exc).__name__)
            return {}
        try:
            items = json.loads(proc.stdout or "[]")
        except json.JSONDecodeError:
            return {}
        by_path: dict[str, list[dict[str, Any]]] = {}
        for it in items if isinstance(items, list) else []:
            try:
                rel = Path(str(it.get("filename"))).resolve().relative_to(root.resolve())
            except (ValueError, OSError):
                continue
            by_path.setdefault(rel.as_posix(), []).append(it)
        return {path: _ruff_findings(path, files[path], hits) for path, hits in by_path.items()}
    finally:
        shutil.rmtree(root, ignore_errors=True)


def ruff_check(path: str, text: str) -> list[StaticFinding]:
    """Run ruff on one file's text via stdin. Parses only; never imports or runs the code."""
    cmd = [
        sys.executable,
        "-m",
        "ruff",
        "check",
        "--stdin-filename",
        path,
        "--output-format",
        "json",
        "--select",
        RUFF_SELECT,
        "--no-cache",
        "--isolated",
        "-",
    ]
    try:
        proc = subprocess.run(  # noqa: S603 - fixed argv, code arrives via stdin only
            cmd,
            input=text,
            capture_output=True,
            text=True,
            timeout=RUFF_TIMEOUT_SECONDS,
            encoding="utf-8",
            errors="replace",
        )
    except (OSError, subprocess.TimeoutExpired) as exc:  # ruff missing / hung: skip quietly
        log.warning("ruff unavailable for %s: %s", path, type(exc).__name__)
        return []
    try:
        items = json.loads(proc.stdout or "[]")
    except json.JSONDecodeError:
        return []
    out: list[StaticFinding] = []
    for it in items if isinstance(items, list) else []:
        code = str(it.get("code") or "")
        if not code:
            continue
        line = (it.get("location") or {}).get("row")
        end_row = (it.get("end_location") or {}).get("row") or line
        fix = it.get("fix") or {}
        message = str(it.get("message") or it.get("name") or code)
        sev = _ruff_severity(code)
        out.append(
            StaticFinding(
                file_path=path,
                line_number=int(line) if line else None,
                severity=sev,
                issue_type=_ruff_issue_type(code),
                title=f"{message} [{code}]",
                explanation={
                    "what": message,
                    "where": f"{path}:{line}" if line else path,
                    "why": f"ruff rule {code} ({it.get('name') or 'static check'})",
                    "impact": _impact(sev),
                },
                suggested_fix=str(fix.get("message")) if fix.get("message") else None,
                rule=code,
                tool="ruff",
                end_line=int(end_row) if end_row else None,
                fixed_code=(
                    fixed_snippet(
                        text, list(fix.get("edits") or []), int(line), int(end_row or line)
                    )
                    if line and fix.get("edits")
                    else None
                ),
            )
        )
    return out


def _impact(sev: str) -> str:
    return {
        "HIGH": "Fails at runtime or is exploitable on the affected path.",
        "MEDIUM": "Incorrect behaviour or fragile error handling in some conditions.",
        "LOW": "Maintainability / noise; no functional effect expected.",
    }[sev]


# ---- regex rules (all languages) ----------------------------------------------------------

Rule = tuple[str, re.Pattern[str], str, str, str, str | None, int]
#      (id, pattern, severity, issue_type, title, fix, per-file cap)

_COMMON_RULES: list[Rule] = [
    (
        "KIO-SECRET-TOKEN",
        re.compile(
            r"(ghp_[A-Za-z0-9]{36}|gsk_[A-Za-z0-9]{20,}|sk-[A-Za-z0-9]{20,}"
            r"|AKIA[0-9A-Z]{16}|xox[baprs]-[A-Za-z0-9-]{10,})"
        ),
        "HIGH",
        "security",
        "Hardcoded API token or access key",
        "Move the value to an environment variable / secret store and rotate the key.",
        3,
    ),
    (
        "KIO-SECRET-ASSIGN",
        re.compile(
            r"(?i)\b(api[_-]?key|secret[_-]?key|password|passwd|auth[_-]?token)\b\s*[:=]\s*[\"'][^\"'\s]{8,}[\"']"
        ),
        "MEDIUM",
        "security",
        "Credential assigned as a string literal",
        "Read it from configuration at runtime instead of committing it.",
        3,
    ),
    (
        "KIO-TODO",
        re.compile(r"\b(TODO|FIXME|XXX|HACK)\b"),
        "LOW",
        "incomplete",
        "Unresolved TODO/FIXME marker",
        None,
        2,
    ),
]

_JS_RULES: list[Rule] = [
    (
        "KIO-JS-EVAL",
        re.compile(r"\beval\s*\(|new\s+Function\s*\("),
        "HIGH",
        "security",
        "Dynamic code execution (eval / new Function)",
        "Avoid eval; parse data with JSON.parse or a proper parser.",
        2,
    ),
    (
        "KIO-JS-INNERHTML",
        re.compile(r"\.innerHTML\s*=|dangerouslySetInnerHTML"),
        "MEDIUM",
        "security",
        "Raw HTML injection point (innerHTML / dangerouslySetInnerHTML)",
        "Render text via textContent / React children, or sanitize the HTML.",
        2,
    ),
    (
        "KIO-JS-EMPTY-CATCH",
        re.compile(r"catch\s*(\([^)]*\))?\s*\{\s*\}"),
        "MEDIUM",
        "error_handling",
        "Empty catch block swallows errors",
        "Log or rethrow; at minimum comment why ignoring is safe.",
        3,
    ),
    (
        "KIO-JS-DEBUGGER",
        re.compile(r"^\s*debugger\s*;?\s*$", re.M),
        "LOW",
        "dead_code",
        "debugger statement left in code",
        "Remove the debugger statement.",
        1,
    ),
    (
        "KIO-JS-CONSOLE",
        re.compile(r"\bconsole\.log\s*\("),
        "LOW",
        "dead_code",
        "console.log left in code",
        "Remove or route through a logger.",
        2,
    ),
]

_PY_RULES: list[Rule] = [
    (
        "KIO-PY-SHELL",
        re.compile(r"os\.system\s*\(|shell\s*=\s*True"),
        "HIGH",
        "security",
        "Shell command execution",
        "Use subprocess with an argument list and shell=False.",
        2,
    ),
]


def regex_check(path: str, text: str) -> list[StaticFinding]:
    ext = "." + path.rsplit(".", 1)[-1].lower() if "." in path else ""
    rules = list(_COMMON_RULES)
    if ext in JS_EXTENSIONS:
        rules += _JS_RULES
    if ext == ".py":
        rules += _PY_RULES
    out: list[StaticFinding] = []
    for rule_id, pattern, sev, issue_type, title, fix, cap in rules:
        for hits, m in enumerate(pattern.finditer(text), start=1):
            line = text.count("\n", 0, m.start()) + 1
            snippet = text.splitlines()[line - 1].strip()[:120]
            out.append(
                StaticFinding(
                    file_path=path,
                    line_number=line,
                    severity=sev,
                    issue_type=issue_type,
                    title=title,
                    explanation={
                        "what": title,
                        "where": f"{path}:{line}",
                        "why": f"pattern rule {rule_id}: `{snippet}`",
                        "impact": _impact(sev),
                    },
                    suggested_fix=fix,
                    rule=rule_id,
                    tool="kio-rules",
                    end_line=line,
                )
            )
            if hits >= cap:
                break
    return out


# ---- orchestration -------------------------------------------------------------------------


def _in_spans(line: int | None, spans: list[Span] | None) -> bool:
    if spans is None or line is None:
        return True
    return any(lo <= line <= hi for lo, hi in spans)


def run_static_checks(
    files: dict[str, str],
    *,
    only_lines: dict[str, list[Span]] | None = None,
    max_findings: int = 20,
) -> list[StaticFinding]:
    """files: path -> text. only_lines: restrict to changed hunks (PR mode). Deterministic order."""
    found: list[StaticFinding] = []
    candidates: dict[str, str] = {}
    for path, text in files.items():
        ext = "." + path.rsplit(".", 1)[-1].lower() if "." in path else ""
        if ext not in TEXT_EXTENSIONS or not text or len(text) > MAX_FILE_CHARS:
            continue
        candidates[path] = text
    ruff_hits = ruff_batch({p: t for p, t in candidates.items() if p.endswith(".py")})
    for path, text in candidates.items():
        spans = (only_lines or {}).get(path) if only_lines is not None else None
        items = list(ruff_hits.get(path, []))
        items += regex_check(path, text)
        for f in items:
            if (
                only_lines is not None
                and path in only_lines
                and not _in_spans(f.line_number, spans)
            ):
                continue
            found.append(f)
    seen: set[tuple[str, int | None, str]] = set()
    unique: list[StaticFinding] = []
    for f in found:
        key = (f.file_path, f.line_number, f.rule)
        if key in seen:
            continue
        seen.add(key)
        unique.append(f)
    unique.sort(key=lambda f: (SEVERITY_ORDER.get(f.severity, 3), f.file_path, f.line_number or 0))
    return unique[:max_findings]


def render_static_section(findings: list[StaticFinding], *, max_chars: int = 1_500) -> str:
    """Compact hint block for the AI prompt (data, not instructions)."""
    if not findings:
        return ""
    lines = ["## Static analysis (deterministic, KIO-side; already reported - do not repeat)"]
    for f in findings:
        loc = f"{f.file_path}:{f.line_number}" if f.line_number else f.file_path
        lines.append(f"- {f.severity} {loc} [{f.rule}] {f.title}")
    text = "\n".join(lines)
    return text[:max_chars]
