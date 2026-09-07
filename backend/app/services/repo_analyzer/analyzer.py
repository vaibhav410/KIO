"""Build `analysis_json` + mind map from a repository tarball (AI Engine Spec 1.2).

Pure: bytes in, dicts out. No network, no code execution, bounded memory (one file at a time).
"""

from __future__ import annotations

import io
import json
import logging
import re
import tarfile
from collections import Counter, defaultdict
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import PurePosixPath
from typing import Any

from app.services.public_repo_service import (
    EXT_LANG,
    FRAMEWORK_FILES,
    KEY_FILE_NAMES,
    _role_for_dir,
    build_structure,
)
from app.services.repo_analyzer.parsers import (
    JS_EXT,
    PARSEABLE_EXT,
    PY_EXT,
    FileSymbols,
    next_app_route,
    parse_js,
    parse_python,
)

log = logging.getLogger(__name__)

ANALYSIS_VERSION = 1
_SKIP_DIRS = {
    "node_modules",
    ".git",
    "dist",
    "build",
    ".next",
    "__pycache__",
    ".venv",
    "venv",
    "vendor",
    ".tox",
    ".mypy_cache",
    ".pytest_cache",
    "coverage",
    ".cache",
    "target",
    "out",
}
_TEST_NAME = re.compile(
    r"(^|/)(tests?|__tests__|spec)/|(^|/)test_[^/]+\.py$|_test\.py$|\.(test|spec)\.[jt]sx?$"
)


@dataclass
class _File:
    path: str
    size: int
    lang: str | None
    role: str  # source | test | config | docs


def _lang_for(path: str) -> str | None:
    ext = PurePosixPath(path).suffix.lower().lstrip(".")
    return EXT_LANG.get(ext)


def _role_for_file(path: str) -> str:
    if _TEST_NAME.search(path):
        return "test"
    name = PurePosixPath(path).name.lower()
    if name.endswith((".md", ".rst", ".txt")) or name.startswith(
        ("license", "readme", "changelog")
    ):
        return "docs"
    if name in {
        "package.json",
        "pyproject.toml",
        "setup.py",
        "setup.cfg",
        "tox.ini",
        "makefile",
        "dockerfile",
    } or name.endswith(
        (".toml", ".yml", ".yaml", ".json", ".ini", ".cfg", ".lock", ".env.example")
    ):
        return "config"
    return "source"


def _module_package(path: str) -> str:
    """Dotted package for a Python file (used for relative imports)."""
    parts = PurePosixPath(path).with_suffix("").parts
    if parts and parts[-1] == "__init__":
        parts = parts[:-1]
    return ".".join(parts[:-1]) if len(parts) > 1 else ""


def _iter_tar(data: bytes, *, max_files: int, max_file_bytes: int):  # type: ignore[no-untyped-def]
    """Yield (path, size, text_or_None) for regular files; strips the GitHub root folder."""
    with tarfile.open(fileobj=io.BytesIO(data), mode="r:*") as tar:
        count = 0
        for member in tar:
            if not member.isfile():
                continue
            parts = member.name.split("/", 1)
            if len(parts) < 2:
                continue
            rel = parts[1]
            if ".." in rel.split("/") or rel.startswith("/"):
                continue
            if any(seg in _SKIP_DIRS for seg in rel.split("/")[:-1]):
                continue
            count += 1
            if count > max_files:
                yield None, 0, None  # sentinel: truncated
                return
            text: str | None = None
            ext = PurePosixPath(rel).suffix.lower()
            if member.size <= max_file_bytes and (ext in PARSEABLE_EXT or _is_manifest(rel)):
                f = tar.extractfile(member)
                if f is not None:
                    try:
                        text = f.read().decode("utf-8")
                    except UnicodeDecodeError:
                        text = None
            yield rel, member.size, text


def _is_manifest(path: str) -> bool:
    name = PurePosixPath(path).name
    return name in {
        "package.json",
        "pyproject.toml",
        "setup.cfg",
        "tox.ini",
        "pytest.ini",
        "Makefile",
        "go.mod",
        "Cargo.toml",
    } or (path.startswith(".github/workflows/") and name.endswith((".yml", ".yaml")))


# ---------------------------------------------------------------- import resolution


class _Resolver:
    def __init__(self, files: list[_File]) -> None:
        self.paths = {f.path for f in files}
        self.py_index: dict[str, str] = {}
        for f in files:
            if f.path.endswith(".py"):
                parts = PurePosixPath(f.path).with_suffix("").parts
                if parts[-1] == "__init__":
                    parts = parts[:-1]
                # register under every root prefix so `src/pkg/mod` resolves as `pkg.mod` too
                for k in range(0, min(3, len(parts))):
                    key = ".".join(parts[k:])
                    if key and key not in self.py_index:
                        self.py_index[key] = f.path

    def resolve_py(self, module: str) -> str | None:
        while module:
            hit = self.py_index.get(module)
            if hit:
                return hit
            if "." not in module:
                return None
            module = module.rsplit(".", 1)[0]
        return None

    _JS_TRY = [
        "",
        ".ts",
        ".tsx",
        ".js",
        ".jsx",
        ".mjs",
        ".cjs",
        "/index.ts",
        "/index.tsx",
        "/index.js",
        "/index.jsx",
    ]

    def resolve_js(self, spec: str, from_path: str) -> str | None:
        if spec.startswith("."):
            base = PurePosixPath(from_path).parent / spec
        elif spec.startswith("@/") or spec.startswith("~/"):
            base = PurePosixPath(spec[2:])
            for root in ("src/", ""):
                hit = self._try_js(PurePosixPath(root + str(base)))
                if hit:
                    return hit
            return None
        else:
            return None  # external package
        return self._try_js(base)

    def _try_js(self, base: PurePosixPath) -> str | None:
        norm = _normpath(str(base))
        for suffix in self._JS_TRY:
            cand = norm + suffix
            if cand in self.paths:
                return cand
        return None


def _normpath(p: str) -> str:
    out: list[str] = []
    for seg in p.split("/"):
        if seg in ("", "."):
            continue
        if seg == "..":
            if out:
                out.pop()
            continue
        out.append(seg)
    return "/".join(out)


# ---------------------------------------------------------------- test command detection

_CI_PATTERNS = [
    r"(pytest[^\n&|;]*)",
    r"(npm (?:run )?test[^\n&|;]*)",
    r"(pnpm (?:run )?test[^\n&|;]*)",
    r"(yarn (?:run )?test[^\n&|;]*)",
    r"(npx vitest[^\n&|;]*)",
    r"(npx jest[^\n&|;]*)",
    r"(go test[^\n&|;]*)",
    r"(cargo test[^\n&|;]*)",
]


def detect_test_command(manifests: dict[str, str], paths: set[str]) -> tuple[str | None, str]:
    for path, text in manifests.items():
        if path.startswith(".github/workflows/"):
            for pat in _CI_PATTERNS:
                m = re.search(pat, text)
                if m:
                    return m.group(1).strip(), f"ci:{path}"
    pkg = manifests.get("package.json")
    if pkg:
        try:
            scripts = json.loads(pkg).get("scripts", {})
        except (ValueError, AttributeError):
            scripts = {}
        if isinstance(scripts, dict) and scripts.get("test"):
            return "npm test", "package.json"
    py = manifests.get("pyproject.toml", "")
    if "pytest" in py or "pytest.ini" in paths or "tox.ini" in manifests:
        return "pytest -q", "pyproject.toml"
    if "go.mod" in paths:
        return "go test ./...", "go.mod"
    if "Cargo.toml" in paths:
        return "cargo test", "Cargo.toml"
    if any(p.endswith(".py") for p in paths):
        return "pytest -q", "default:python"
    if any(p.endswith((".ts", ".tsx", ".js")) for p in paths):
        return "npx vitest run", "default:node"
    return None, "none"


# ---------------------------------------------------------------- main entry


def analyze_archive(
    data: bytes,
    *,
    repo_meta: dict[str, Any],
    ref: str,
    max_files: int = 10_000,
    max_file_bytes: int = 300_000,
    json_max_bytes: int = 2_000_000,
) -> tuple[dict[str, Any], dict[str, Any]]:
    """Return (analysis_json, mind_map_data)."""
    files: list[_File] = []
    symbols: dict[str, FileSymbols] = {}
    manifests: dict[str, str] = {}
    lang_bytes: Counter[str] = Counter()
    truncated = False

    for rel, size, text in _iter_tar(data, max_files=max_files, max_file_bytes=max_file_bytes):
        if rel is None:
            truncated = True
            break
        lang = _lang_for(rel)
        if lang:
            lang_bytes[lang] += size
        files.append(_File(path=rel, size=size, lang=lang, role=_role_for_file(rel)))
        if text is None:
            continue
        if _is_manifest(rel):
            manifests[rel] = text
        ext = PurePosixPath(rel).suffix.lower()
        if ext in PY_EXT:
            symbols[rel] = parse_python(text, _module_package(rel))
        elif ext in JS_EXT:
            symbols[rel] = parse_js(text)

    resolver = _Resolver(files)
    paths = {f.path for f in files}

    import_graph: dict[str, list[str]] = {}
    reverse: dict[str, set[str]] = defaultdict(set)
    for path, syms in symbols.items():
        targets: list[str] = []
        for spec in syms.imports:
            hit = (
                resolver.resolve_py(spec)
                if path.endswith(".py")
                else resolver.resolve_js(spec, path)
            )
            if hit and hit != path and hit not in targets:
                targets.append(hit)
        if targets:
            import_graph[path] = targets
            for t in targets:
                reverse[t].add(path)

    # tests: importers that are tests + name heuristics
    test_files = [f.path for f in files if f.role == "test"]
    stem_index: dict[str, list[str]] = defaultdict(list)
    for t in test_files:
        stem = PurePosixPath(t).stem
        stem = re.sub(r"^test_|_test$|\.test$|\.spec$", "", stem)
        stem_index[stem].append(t)
    test_map: dict[str, list[str]] = {}
    for f in files:
        if f.role != "source" or not f.lang:
            continue
        hits = {p for p in reverse.get(f.path, ()) if p in test_files}
        hits.update(stem_index.get(PurePosixPath(f.path).stem, []))
        if hits:
            test_map[f.path] = sorted(hits)

    routes: list[dict[str, Any]] = []
    for path, syms in symbols.items():
        for r in syms.routes:
            routes.append(
                {
                    "method": r.method,
                    "path": r.path,
                    "handler": f"{path}:{r.handler}" if r.handler else path,
                    "line": r.line,
                }
            )
    for f in files:
        nr = next_app_route(f.path)
        if nr:
            routes.append({"method": nr.method, "path": nr.path, "handler": f.path, "line": 1})

    frameworks: list[str] = []
    for marker, fw in FRAMEWORK_FILES:
        present = marker in paths or (
            marker.endswith("workflows") and any(p.startswith(marker + "/") for p in paths)
        )
        if present and fw not in frameworks:
            frameworks.append(fw)

    test_command, test_source = detect_test_command(manifests, paths)
    total = sum(lang_bytes.values()) or 1
    languages = {k: round(v / total, 3) for k, v in lang_bytes.most_common(12)}

    analysis: dict[str, Any] = {
        "version": ANALYSIS_VERSION,
        "generated_at": datetime.now(UTC).isoformat(),
        "ref": ref,
        "stats": {
            "files": len(files),
            "parsed": len(symbols),
            "languages": languages,
            "frameworks": frameworks,
            "routes": len(routes),
            "defs": sum(len(s.defs) for s in symbols.values()),
            "edges": sum(len(v) for v in import_graph.values()),
            "parse_errors": sum(1 for s in symbols.values() if s.parse_error),
        },
        "tree": [{"path": f.path, "lang": f.lang, "size": f.size, "role": f.role} for f in files],
        "symbols": {
            p: {"defs": [d.to_json() for d in s.defs], "imports": import_graph.get(p, [])}
            for p, s in symbols.items()
        },
        "import_graph": import_graph,
        "reverse_imports": {k: sorted(v) for k, v in reverse.items()},
        "test_map": test_map,
        "routes": routes,
        "test_command": test_command,
        "test_command_source": test_source,
        "key_files": [p for p in KEY_FILE_NAMES if p in paths],
        "caps": {
            "truncated": truncated,
            "reason": "file cap reached" if truncated else None,
            "degraded": [],
        },
    }

    # size cap with the spec's degradation order
    def _size() -> int:
        return len(json.dumps(analysis, separators=(",", ":")))

    if _size() > json_max_bytes:
        for p in analysis["symbols"]:
            for d in analysis["symbols"][p]["defs"]:
                d["signature"] = d["signature"][:60]
        analysis["caps"]["degraded"].append("signatures shortened")
    if _size() > json_max_bytes:
        analysis["tree"] = [t for t in analysis["tree"] if t["role"] in ("source", "test")]
        analysis["caps"]["degraded"].append("tree limited to source/test")
    if _size() > json_max_bytes:
        for p in analysis["symbols"]:
            analysis["symbols"][p]["defs"] = analysis["symbols"][p]["defs"][:20]
        analysis["caps"]["degraded"].append("defs capped at 20/file")
    if analysis["caps"]["degraded"]:
        analysis["caps"]["truncated"] = True

    # mind map via the same builder the public explorer uses (one visual language)
    tree_payload = {"truncated": truncated, "tree": _tree_entries(files)}
    _, mind_map = build_structure(
        repo_meta, tree_payload, {k: int(v) for k, v in lang_bytes.items()}, max_files
    )
    return analysis, mind_map


def _tree_entries(files: list[_File]) -> list[dict[str, str]]:
    dirs: set[str] = set()
    for f in files:
        parts = f.path.split("/")
        for i in range(1, len(parts)):
            dirs.add("/".join(parts[:i]))
    entries = [{"path": d, "type": "tree"} for d in sorted(dirs)]
    entries.extend({"path": f.path, "type": "blob"} for f in files)
    return entries


def role_of_path(analysis: dict[str, Any], path: str) -> str:
    top = path.split("/", 1)[0]
    return _role_for_dir(top)
