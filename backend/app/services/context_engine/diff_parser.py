"""Unified diff parsing + changed-symbol resolution (AI Engine Spec 2.1)."""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Any

_HUNK = re.compile(r"^@@ -(\d+)(?:,(\d+))? \+(\d+)(?:,(\d+))? @@")
_GENERATED = re.compile(
    r"(^|/)(package-lock\.json|pnpm-lock\.yaml|yarn\.lock|poetry\.lock|Cargo\.lock|go\.sum)$"
    r"|(^|/)(dist|build|\.next|node_modules|vendor)/|\.min\.(js|css)$|\.(png|jpe?g|gif|svg|ico|woff2?|ttf|pdf|zip|gz)$"
)


@dataclass
class Hunk:
    old_start: int
    old_len: int
    new_start: int
    new_len: int

    @property
    def new_end(self) -> int:
        return self.new_start + max(self.new_len, 1) - 1


@dataclass
class FileDiff:
    path: str
    status: str = "modified"  # added | removed | modified | renamed
    old_path: str | None = None
    hunks: list[Hunk] = field(default_factory=list)
    added: int = 0
    removed: int = 0
    excluded: bool = False  # binary / generated / vendored
    added_text: list[str] = field(default_factory=list)


def is_excluded_path(path: str) -> bool:
    return bool(_GENERATED.search(path))


def parse_unified_diff(text: str) -> list[FileDiff]:
    """Parse a multi-file unified diff (git format)."""
    files: list[FileDiff] = []
    current: FileDiff | None = None
    for raw in text.splitlines():
        if raw.startswith("diff --git "):
            m = re.match(r"diff --git a/(.+?) b/(.+)$", raw)
            new_path = m.group(2) if m else raw.split(" b/")[-1]
            old_path = m.group(1) if m else None
            current = FileDiff(path=new_path, old_path=old_path if old_path != new_path else None)
            current.excluded = is_excluded_path(new_path)
            files.append(current)
            continue
        if current is None:
            continue
        if raw.startswith("new file mode"):
            current.status = "added"
        elif raw.startswith("deleted file mode"):
            current.status = "removed"
        elif raw.startswith("rename from "):
            current.status = "renamed"
        elif raw.startswith("Binary files") or raw.startswith("GIT binary patch"):
            current.excluded = True
        elif raw.startswith("@@"):
            m = _HUNK.match(raw)
            if m:
                current.hunks.append(
                    Hunk(
                        old_start=int(m.group(1)),
                        old_len=int(m.group(2) or 1),
                        new_start=int(m.group(3)),
                        new_len=int(m.group(4) or 1),
                    )
                )
        elif raw.startswith("+") and not raw.startswith("+++"):
            current.added += 1
            current.added_text.append(raw[1:])
        elif raw.startswith("-") and not raw.startswith("---"):
            current.removed += 1
    return files


def from_github_files(pr_files: list[dict[str, Any]]) -> list[FileDiff]:
    """Build FileDiffs from GitHub's /pulls/{n}/files payload (each has a `patch` hunk text)."""
    out: list[FileDiff] = []
    for f in pr_files:
        path = str(f.get("filename", ""))
        fd = FileDiff(
            path=path,
            status={"added": "added", "removed": "removed", "renamed": "renamed"}.get(
                str(f.get("status")), "modified"
            ),
            old_path=f.get("previous_filename"),
            added=int(f.get("additions", 0) or 0),
            removed=int(f.get("deletions", 0) or 0),
            excluded=is_excluded_path(path) or f.get("patch") is None,
        )
        patch = f.get("patch")
        if isinstance(patch, str):
            for line in patch.splitlines():
                if line.startswith("@@"):
                    m = _HUNK.match(line)
                    if m:
                        fd.hunks.append(
                            Hunk(
                                int(m.group(1)),
                                int(m.group(2) or 1),
                                int(m.group(3)),
                                int(m.group(4) or 1),
                            )
                        )
                elif line.startswith("+") and not line.startswith("+++"):
                    fd.added_text.append(line[1:])
        out.append(fd)
    return out


def changed_symbols(
    analysis: dict[str, Any], diffs: list[FileDiff]
) -> dict[str, list[dict[str, Any]]]:
    """Symbols whose line span intersects a hunk (new-side line numbers)."""
    symbols = analysis.get("symbols", {})
    out: dict[str, list[dict[str, Any]]] = {}
    for fd in diffs:
        if fd.excluded or fd.status == "removed":
            continue
        defs = symbols.get(fd.path, {}).get("defs", [])
        hits: list[dict[str, Any]] = []
        for d in defs:
            start, end = int(d.get("line", 0)), int(d.get("end_line", d.get("line", 0)))
            if any(h.new_start <= end and h.new_end >= start for h in fd.hunks):
                hits.append(
                    {"name": d.get("name"), "kind": d.get("kind"), "line": start, "end_line": end}
                )
        if hits:
            out[fd.path] = hits
    return out


def render_diff(diffs: list[FileDiff], pr_files: list[dict[str, Any]] | None = None) -> str:
    """Compact diff text for the prompt: file headers + patches (excluded files listed only)."""
    patches = {str(f.get("filename")): f.get("patch") for f in (pr_files or [])}
    parts: list[str] = []
    for fd in diffs:
        header = f"### {fd.status} {fd.path}" + (f" (was {fd.old_path})" if fd.old_path else "")
        if fd.excluded:
            parts.append(header + " [excluded: binary/generated]")
            continue
        patch = patches.get(fd.path)
        parts.append(header)
        if patch:
            parts.append(patch)
    return "\n".join(parts)
