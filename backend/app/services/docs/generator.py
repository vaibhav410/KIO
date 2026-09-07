"""README / API reference built from `analysis_json` (FR-E1).

Everything factual - modules, routes, signatures, commands, language mix - is derived
deterministically from the stored analysis. The model only writes connective prose, and any
module path it names that the analysis never saw is dropped. If the model is unavailable the
document is still produced, from the facts alone.
"""

from __future__ import annotations

from typing import Any

MAX_MODULES = 18
MAX_ROUTES = 60
MAX_DEFS_PER_MODULE = 12

INSTALL_HINTS: list[tuple[str, str]] = [
    ("package-lock.json", "npm ci"),
    ("pnpm-lock.yaml", "pnpm install --frozen-lockfile"),
    ("yarn.lock", "yarn install --frozen-lockfile"),
    ("package.json", "npm install"),
    ("requirements.txt", "pip install -r requirements.txt"),
    ("pyproject.toml", "pip install -e ."),
    ("go.mod", "go mod download"),
    ("Cargo.toml", "cargo build"),
    ("Gemfile", "bundle install"),
]


def _pct(x: float) -> str:
    return f"{x * 100:.0f}%"


def build_facts(repo: Any, analysis: dict[str, Any]) -> dict[str, Any]:
    """Deterministic, citable facts. Nothing here comes from a model."""
    stats = analysis.get("stats", {}) or {}
    tree = analysis.get("tree", []) or []
    symbols = analysis.get("symbols", {}) or {}
    reverse = analysis.get("reverse_imports", {}) or {}
    routes = analysis.get("routes", []) or []
    test_map = analysis.get("test_map", {}) or {}
    key_files = list(analysis.get("key_files", []) or [])

    sources = [t for t in tree if t.get("role") == "source"]
    tests = [t for t in tree if t.get("role") == "test"]
    ranked = sorted(
        sources,
        key=lambda t: (-len(reverse.get(str(t.get("path")), [])), -int(t.get("size", 0) or 0)),
    )
    modules: list[dict[str, Any]] = []
    for t in ranked[:MAX_MODULES]:
        path = str(t.get("path"))
        defs = (symbols.get(path, {}) or {}).get("defs", []) or []
        modules.append(
            {
                "path": path,
                "lang": t.get("lang"),
                "size": int(t.get("size", 0) or 0),
                "dependents": len(reverse.get(path, [])),
                "imports": len((symbols.get(path, {}) or {}).get("imports", []) or []),
                "tests": list(test_map.get(path, []) or [])[:5],
                "defs": [
                    {
                        "name": d.get("name"),
                        "kind": d.get("kind"),
                        "signature": d.get("signature") or d.get("name"),
                        "line": d.get("line"),
                    }
                    for d in defs[:MAX_DEFS_PER_MODULE]
                ],
            }
        )

    dirs: dict[str, int] = {}
    for t in tree:
        head = (
            str(t.get("path", "")).split("/", 1)[0] if "/" in str(t.get("path", "")) else "(root)"
        )
        dirs[head] = dirs.get(head, 0) + 1

    install = [cmd for name, cmd in INSTALL_HINTS if name in key_files]
    return {
        "repo": {
            "full_name": repo.full_name,
            "name": repo.name,
            "owner": repo.owner,
            "description": repo.description,
            "language": repo.language,
            "default_branch": repo.default_branch,
            "html_url": repo.html_url,
            "private": bool(repo.private),
        },
        "ref": analysis.get("ref") or repo.default_branch,
        "generated_at": analysis.get("generated_at"),
        "stats": {
            "files": stats.get("files", len(tree)),
            "source_files": len(sources),
            "test_files": len(tests),
            "languages": stats.get("languages", {}),
            "frameworks": stats.get("frameworks", []),
            "routes": len(routes),
            "defs": stats.get("defs", 0),
            "edges": stats.get("edges", 0),
        },
        "key_files": key_files,
        "install_commands": install,
        "test_command": analysis.get("test_command"),
        "test_command_source": analysis.get("test_command_source"),
        "modules": modules,
        "routes": [
            {
                "method": str(r.get("method", "")),
                "path": str(r.get("path", "")),
                "handler": str(r.get("handler", "")),
                "line": r.get("line"),
            }
            for r in routes[:MAX_ROUTES]
        ],
        "top_dirs": sorted(dirs.items(), key=lambda kv: -kv[1])[:8],
        "caps": analysis.get("caps", {}),
    }


def facts_prompt_text(facts: dict[str, Any], kind: str) -> str:
    """Compact fact sheet for the writer. Small on purpose - it fits the free-tier budget."""
    r = facts["repo"]
    st = facts["stats"]
    langs = ", ".join(f"{k} {_pct(v)}" for k, v in list(st["languages"].items())[:5]) or "unknown"
    lines = [
        f"## Repository facts ({kind})",
        f"name: {r['full_name']}",
        f"description: {r['description'] or '(none on GitHub)'}",
        f"default branch: {r['default_branch']}  analysed ref: {facts['ref']}",
        f"languages: {langs}",
        f"frameworks detected: {', '.join(st['frameworks']) or 'none detected'}",
        f"files: {st['files']} ({st['source_files']} source, {st['test_files']} test), "
        f"public definitions: {st['defs']}, import edges: {st['edges']}, routes: {st['routes']}",
        f"key files: {', '.join(facts['key_files']) or 'none of the usual manifests'}",
        f"install commands detected: {', '.join(facts['install_commands']) or 'none'}",
        f"test command detected: {facts['test_command'] or 'none'} "
        f"(source: {facts['test_command_source']})",
        f"top directories: {', '.join(f'{d} ({n} files)' for d, n in facts['top_dirs'])}",
        "",
        "## Modules (most depended-on first)",
    ]
    for m in facts["modules"]:
        names = ", ".join(str(d["name"]) for d in m["defs"][:6]) or "no public definitions parsed"
        lines.append(
            f"- {m['path']} [{m['lang'] or '?'}] dependents={m['dependents']} "
            f"imports={m['imports']} defines: {names}"
        )
    if facts["routes"]:
        lines += ["", "## HTTP routes"]
        lines += [f"- {r['method']} {r['path']} -> {r['handler']}" for r in facts["routes"][:25]]
    return "\n".join(lines)


# ---- markdown rendering ------------------------------------------------------------------


def _table(headers: list[str], rows: list[list[str]]) -> list[str]:
    if not rows:
        return []
    out = ["| " + " | ".join(headers) + " |", "|" + "|".join(["---"] * len(headers)) + "|"]
    out += ["| " + " | ".join(c.replace("|", "\\|") for c in row) + " |" for row in rows]
    return out


def render_markdown(
    kind: str, facts: dict[str, Any], ai: Any | None, *, llm_error: str | None
) -> str:
    r = facts["repo"]
    st = facts["stats"]
    title = r["full_name"] if kind == "readme" else f"{r['full_name']} - API reference"
    purpose = {m.path: m.purpose for m in (ai.modules if ai else [])}
    lines: list[str] = [
        f"# {title}",
        "",
        f"> Generated by KIO from static analysis of `{facts['ref']}`"
        f"{' - AI prose unavailable for this run' if llm_error else ''}."
        " AI-generated; review before publishing.",
        "",
    ]

    if kind == "readme":
        lines += ["## Overview", ""]
        if ai and ai.overview:
            lines += [ai.overview, ""]
        else:
            langs = ", ".join(f"{k} ({_pct(v)})" for k, v in list(st["languages"].items())[:3])
            lines += [
                f"`{r['full_name']}` is a {langs or 'multi-language'} repository with "
                f"{st['files']} files ({st['source_files']} source, {st['test_files']} test) and "
                f"{st['defs']} parsed definitions."
                + (
                    f" Frameworks detected: {', '.join(st['frameworks'])}."
                    if st["frameworks"]
                    else ""
                ),
                "",
            ]

        lines += ["## At a glance", ""]
        lines += _table(
            ["Fact", "Value"],
            [
                ["Default branch", f"`{r['default_branch']}`"],
                ["Analysed ref", f"`{facts['ref']}`"],
                [
                    "Languages",
                    ", ".join(f"{k} {_pct(v)}" for k, v in list(st["languages"].items())[:5])
                    or "-",
                ],
                ["Frameworks", ", ".join(st["frameworks"]) or "none detected"],
                ["Files", f"{st['files']} ({st['source_files']} source / {st['test_files']} test)"],
                ["HTTP routes", str(st["routes"])],
                [
                    "Test command",
                    f"`{facts['test_command']}`" if facts["test_command"] else "none detected",
                ],
            ],
        )
        lines.append("")

        lines += ["## Getting started", ""]
        if ai and ai.getting_started:
            lines += [ai.getting_started, ""]
        cmds = [f"git clone {r['html_url']}.git", f"cd {r['name']}"]
        cmds += facts["install_commands"]
        if facts["test_command"]:
            cmds.append(facts["test_command"])
        lines += ["```bash", *cmds, "```", ""]
        if not facts["install_commands"]:
            lines += [
                "_No dependency manifest was detected, so no install step is asserted here._",
                "",
            ]

        lines += ["## Architecture", ""]
        if ai and ai.architecture:
            lines += [ai.architecture, ""]
        lines += _table(
            ["Area", "Files"],
            [[f"`{d}`", str(n)] for d, n in facts["top_dirs"]],
        )
        lines.append("")

    lines += ["## Modules", ""]
    lines += _table(
        ["Module", "Depended on by", "Purpose"]
        if kind == "readme"
        else ["Module", "Language", "Public definitions"],
        [
            (
                [f"`{m['path']}`", str(m["dependents"]), purpose.get(m["path"], "-")]
                if kind == "readme"
                else [f"`{m['path']}`", str(m["lang"] or "-"), str(len(m["defs"]))]
            )
            for m in facts["modules"]
        ],
    )
    lines.append("")

    if facts["routes"]:
        lines += ["## HTTP routes", ""]
        lines += _table(
            ["Method", "Path", "Handler"],
            [[f"`{x['method']}`", f"`{x['path']}`", f"`{x['handler']}`"] for x in facts["routes"]],
        )
        lines.append("")

    if kind == "api":
        lines += ["## Public definitions", ""]
        for m in facts["modules"]:
            if not m["defs"]:
                continue
            lines += [f"### `{m['path']}`", ""]
            if purpose.get(m["path"]):
                lines += [purpose[m["path"]], ""]
            for d in m["defs"]:
                loc = f" — line {d['line']}" if d.get("line") else ""
                lines.append(f"- `{d['signature']}` ({d['kind']}){loc}")
            lines.append("")

    lines += ["## Testing", ""]
    if facts["test_command"]:
        lines += [
            f"The repository's own test command is `{facts['test_command']}` "
            f"(detected from {facts['test_command_source']}).",
            "",
            "```bash",
            facts["test_command"],
            "```",
            "",
        ]
    else:
        lines += ["No test command was detected in the manifests or CI configuration.", ""]
    mapped = [m for m in facts["modules"] if m["tests"]]
    if mapped:
        lines += _table(
            ["Module", "Covering tests"],
            [[f"`{m['path']}`", ", ".join(f"`{t}`" for t in m["tests"])] for m in mapped],
        )
        lines.append("")

    notes = list(ai.notes) if ai and ai.notes else []
    if facts.get("caps", {}).get("truncated"):
        notes.append(
            "The analysis hit its size cap, so parts of the repository were not parsed; "
            "this document covers only what was analysed."
        )
    if llm_error:
        notes.append(
            f"AI prose was unavailable for this run ({llm_error}); the facts above are unaffected."
        )
    if notes:
        lines += ["## Notes", ""] + [f"- {n}" for n in notes] + [""]

    lines += [
        "---",
        "",
        "_Generated by KIO from static analysis. No code was executed to produce this document._",
    ]
    return "\n".join(lines)
