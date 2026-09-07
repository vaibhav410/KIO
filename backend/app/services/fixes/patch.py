"""Structured edits -> file contents -> unified diff, plus `git apply --check` (stage 2).

Deterministic and side-effect free except for `git_apply`, which runs KIO's own git binary on
files inside a workspace directory that KIO created.
"""

from __future__ import annotations

import contextlib
import difflib
import itertools
import logging
import os
import shutil
import subprocess
import tempfile
from dataclasses import dataclass, field
from pathlib import Path

from app.ai.fix_schemas import FixEdit, NewTestFile

log = logging.getLogger(__name__)


def _norm(s: str) -> str:
    return "\n".join(line.rstrip() for line in s.strip("\n").split("\n"))


def _lines(text: str) -> list[str]:
    return text.split("\n")


@dataclass
class AppliedEdits:
    texts: dict[str, str]  # path -> new content (only files that changed / were created)
    errors: list[str]
    relocated: list[str]  # edits whose range was found elsewhere (informational)
    # path -> line ranges in the PATCHED file that this fix wrote. Only an issue inside one
    # of these ranges can be attributed to the fix; anything else was already there.
    ranges: dict[str, list[tuple[int, int]]] = field(default_factory=dict)


def apply_edits(
    originals: dict[str, str], edits: list[FixEdit], new_files: list[NewTestFile]
) -> AppliedEdits:
    """Apply edits bottom-up per file. Every edit's `original` must match the current lines
    (whitespace-insensitive at line ends); if it does not, KIO looks for a unique occurrence
    of that block elsewhere in the file and uses it, otherwise the edit is rejected."""
    errors: list[str] = []
    relocated: list[str] = []
    out: dict[str, str] = {}
    ranges: dict[str, list[tuple[int, int]]] = {}
    by_file: dict[str, list[FixEdit]] = {}
    for e in edits:
        by_file.setdefault(e.file_path, []).append(e)
    for path, file_edits in by_file.items():
        if path not in originals:
            errors.append(f"{path}: file is not part of the reviewed repository")
            continue
        text = originals[path]
        trailing_newline = text.endswith("\n")
        lines = _lines(text[:-1] if trailing_newline else text)
        planned: list[tuple[int, int, list[str]]] = []
        for e in sorted(file_edits, key=lambda x: x.start_line):
            want = _norm(e.original)
            span = (e.start_line, e.end_line)
            have = _norm("\n".join(lines[span[0] - 1 : span[1]])) if span[0] <= len(lines) else None
            if have != want:
                # try to locate the block elsewhere (line numbers drift between review and fix)
                block = _lines(want)
                hits = [
                    i
                    for i in range(len(lines) - len(block) + 1)
                    if _norm("\n".join(lines[i : i + len(block)])) == want
                ]
                if len(hits) == 1 and want:
                    span = (hits[0] + 1, hits[0] + len(block))
                    relocated.append(f"{path}:{e.start_line}-{e.end_line} -> {span[0]}-{span[1]}")
                else:
                    errors.append(
                        f"{path}:{e.start_line}-{e.end_line}: 'original' does not match the file "
                        f"({'not found' if not hits else 'ambiguous'})"
                    )
                    continue
            repl = [] if e.replacement == "" else _lines(e.replacement)
            planned.append((span[0], span[1], repl))
        if any(a <= d and c <= b for (a, b, _), (c, d, _) in itertools.pairwise(planned)):
            errors.append(f"{path}: overlapping edits")
            continue
        for start, end, repl in sorted(planned, key=lambda p: p[0], reverse=True):
            lines[start - 1 : end] = repl
        # where those replacements ended up after every edit below them shifted the file
        delta = 0
        written: list[tuple[int, int]] = []
        for start, end, repl in sorted(planned, key=lambda p: p[0]):
            new_start = start + delta
            if repl:
                written.append((new_start, new_start + len(repl) - 1))
            delta += len(repl) - (end - start + 1)
        new_text = "\n".join(lines) + ("\n" if trailing_newline else "")
        if new_text != text:
            out[path] = new_text
            ranges[path] = written
    for nf in new_files:
        if nf.path in originals:
            errors.append(f"{nf.path}: already exists; new files are only for new tests")
            continue
        out[nf.path] = nf.content
        ranges[nf.path] = [(1, nf.content.count("\n") + 1)]
    return AppliedEdits(texts=out, errors=errors, relocated=relocated, ranges=ranges)


def unified_diff(originals: dict[str, str], updated: dict[str, str]) -> str:
    """git-style unified diff (a/ b/ prefixes, `diff --git` headers, new-file headers)."""
    parts: list[str] = []
    for path in sorted(updated):
        new = updated[path]
        if path in originals:
            old = originals[path]
            body = list(
                difflib.unified_diff(
                    old.splitlines(keepends=True),
                    new.splitlines(keepends=True),
                    fromfile=f"a/{path}",
                    tofile=f"b/{path}",
                    n=3,
                )
            )
            if not body:
                continue
            parts.append(f"diff --git a/{path} b/{path}\n")
            for chunk in body:
                parts.append(
                    chunk if chunk.endswith("\n") else chunk + "\n\\ No newline at end of file\n"
                )
        else:
            lines = new.splitlines(keepends=True)
            parts.append(
                f"diff --git a/{path} b/{path}\nnew file mode 100644\n--- /dev/null\n+++ b/{path}\n"
            )
            parts.append(f"@@ -0,0 +1,{len(lines)} @@\n")
            for line in lines:
                parts.append(
                    "+"
                    + (line if line.endswith("\n") else line + "\n\\ No newline at end of file\n")
                )
    return "".join(parts)


@dataclass
class ApplyResult:
    ok: bool
    message: str


def _git() -> str | None:
    return shutil.which("git")


def git_apply(workspace: Path, diff: str, *, check_only: bool) -> ApplyResult:
    """Run `git apply [--check] --recount` inside the workspace. No repo is required."""
    git = _git()
    if git is None:
        return ApplyResult(False, "git binary not available on this worker")
    patch_path = workspace / ".kio-fix.patch"
    patch_path.write_text(diff, encoding="utf-8", newline="\n")
    cmd = [git, "apply", "--recount", "--whitespace=nowarn"]
    if check_only:
        cmd.append("--check")
    cmd.append(str(patch_path))
    try:
        proc = subprocess.run(  # noqa: S603 - fixed argv, KIO's git, KIO's workspace
            cmd,
            cwd=str(workspace),
            capture_output=True,
            text=True,
            timeout=60,
            encoding="utf-8",
            errors="replace",
            env={**_safe_env(), "GIT_CONFIG_NOSYSTEM": "1", "HOME": str(workspace)},
        )
    except (OSError, subprocess.TimeoutExpired) as exc:
        return ApplyResult(False, f"git apply failed to run: {type(exc).__name__}")
    finally:
        with contextlib.suppress(OSError):
            patch_path.unlink()
    if proc.returncode == 0:
        return ApplyResult(True, "patch applies cleanly")
    return ApplyResult(False, (proc.stderr or proc.stdout).strip()[:2000] or "git apply failed")


def _safe_env() -> dict[str, str]:
    keep = ("PATH", "SYSTEMROOT", "COMSPEC", "TEMP", "TMP", "LANG", "LC_ALL")
    return {k: os.environ[k] for k in keep if k in os.environ}


def check_in_scratch(originals: dict[str, str], diff: str) -> ApplyResult:
    """Stage-2 pre-check at generation time: materialize just the touched files and run
    `git apply --check` so a bad diff is caught before anyone clicks Verify."""
    root = Path(tempfile.mkdtemp(prefix="kio-applycheck-"))
    try:
        for path, text in originals.items():
            target = root / path
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_text(text, encoding="utf-8", newline="\n")
        return git_apply(root, diff, check_only=True)
    finally:
        shutil.rmtree(root, ignore_errors=True)
