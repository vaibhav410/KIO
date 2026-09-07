"""Deterministic, graph-based candidate retrieval (AI Engine Spec 2.2).

No embeddings. Fixed weights, depth <= 2, <= 24 candidates, every candidate carries the reason
the UI shows. Same PR + same analysis => same result.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from app.services.context_engine.diff_parser import FileDiff

W_TEST = 0.95
W_IMPORT = 0.90
W_REVERSE = 0.80
W_MODEL = 0.75
W_ROUTE = 0.65
W_DEPTH2 = 0.40
MAX_CANDIDATES = 24

REASONS = {
    W_TEST: "Tests this file",
    W_IMPORT: "Imported by the changed code",
    W_REVERSE: "Depends on the changed code",
    W_MODEL: "Defines data model used here",
    W_ROUTE: "Connected API route",
    W_DEPTH2: "Related module",
}


@dataclass
class Candidate:
    path: str
    weight: float
    reason: str
    via: str  # changed file that produced this candidate
    overlap: int = 0  # symbol-name overlap with the diff (tie-break)
    size: int = 0
    role: str = "source"
    sources: list[str] = field(default_factory=list)

    def to_json(self) -> dict[str, Any]:
        return {
            "path": self.path,
            "weight": self.weight,
            "reason": self.reason,
            "via": self.via,
            "role": self.role,
            "size": self.size,
        }


def _tree_index(analysis: dict[str, Any]) -> dict[str, dict[str, Any]]:
    return {str(t.get("path")): t for t in analysis.get("tree", [])}


def _model_files(analysis: dict[str, Any]) -> dict[str, set[str]]:
    """Files that look like data models -> the class names they define."""
    out: dict[str, set[str]] = {}
    for path, syms in analysis.get("symbols", {}).items():
        lowered = path.lower()
        if not any(k in lowered for k in ("model", "schema", "types", "entities", "dto", "orm")):
            continue
        names = {
            str(d.get("name"))
            for d in syms.get("defs", [])
            if d.get("kind") in ("class", "interface", "type")
        }
        if names:
            out[path] = names
    return out


def retrieve(analysis: dict[str, Any], diffs: list[FileDiff]) -> list[Candidate]:
    changed = [d for d in diffs if not d.excluded and d.status != "removed"]
    changed_paths = {d.path for d in changed}
    tree = _tree_index(analysis)
    import_graph: dict[str, list[str]] = analysis.get("import_graph", {})
    reverse: dict[str, list[str]] = analysis.get("reverse_imports", {})
    test_map: dict[str, list[str]] = analysis.get("test_map", {})
    models = _model_files(analysis)
    routes = analysis.get("routes", [])
    diff_text = "\n".join(line for d in changed for line in d.added_text)

    best: dict[str, Candidate] = {}

    def offer(path: str, weight: float, via: str) -> None:
        if path in changed_paths or path not in tree:
            return
        existing = best.get(path)
        if existing is None or weight > existing.weight:
            entry = tree[path]
            best[path] = Candidate(
                path=path,
                weight=weight,
                reason=REASONS[weight],
                via=via,
                size=int(entry.get("size", 0)),
                role=str(entry.get("role", "source")),
                sources=[via],
            )
        elif via not in existing.sources:
            existing.sources.append(via)

    for d in changed:
        for t in test_map.get(d.path, []):
            offer(t, W_TEST, d.path)
        for imp in import_graph.get(d.path, []):
            offer(imp, W_IMPORT, d.path)
        for dep in reverse.get(d.path, []):
            offer(dep, W_REVERSE, d.path)
        for mpath, names in models.items():
            if any(n and n in diff_text for n in names):
                offer(mpath, W_MODEL, d.path)
        for r in routes:
            handler = str(r.get("handler", ""))
            handler_file = handler.split(":", 1)[0]
            if handler_file == d.path:
                continue
            # a route is "connected" when its handler file touches the changed file either way
            if d.path in import_graph.get(handler_file, []) or handler_file in import_graph.get(
                d.path, []
            ):
                offer(handler_file, W_ROUTE, d.path)

    # depth 2: imports of imports (and dependents of dependents) - lowest weight
    level1 = list(best.keys())
    for p in level1:
        for nxt in import_graph.get(p, []) + reverse.get(p, []):
            offer(nxt, W_DEPTH2, p)

    # symbol overlap for tie-breaks
    symbols = analysis.get("symbols", {})
    for c in best.values():
        def_names = [
            str(d.get("name", "")).split(".")[-1] for d in symbols.get(c.path, {}).get("defs", [])
        ]
        c.overlap = sum(1 for n in def_names if n and len(n) > 2 and n in diff_text)

    ranked = sorted(best.values(), key=lambda c: (-c.weight, -c.overlap, c.size, c.path))
    return ranked[:MAX_CANDIDATES]
