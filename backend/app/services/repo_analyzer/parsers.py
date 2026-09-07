"""Static parsers - repository code is NEVER imported or executed (AI Engine Spec 1.2).

Python: stdlib `ast` (signatures, imports, route decorators).
JavaScript/TypeScript: regex extraction (imports, top-level defs, Express/Next routes).
"""

from __future__ import annotations

import ast
import re
from dataclasses import dataclass, field

PY_EXT = {".py"}
JS_EXT = {".js", ".jsx", ".mjs", ".cjs", ".ts", ".tsx"}
PARSEABLE_EXT = PY_EXT | JS_EXT


@dataclass
class Def:
    name: str
    kind: str  # function | class | method | const | interface | type
    signature: str
    line: int
    end_line: int

    def to_json(self) -> dict[str, object]:
        return {
            "name": self.name,
            "kind": self.kind,
            "signature": self.signature,
            "line": self.line,
            "end_line": self.end_line,
        }


@dataclass
class Route:
    method: str
    path: str
    handler: str
    line: int


@dataclass
class FileSymbols:
    defs: list[Def] = field(default_factory=list)
    imports: list[str] = field(default_factory=list)  # raw module / specifier strings
    routes: list[Route] = field(default_factory=list)
    parse_error: bool = False


# ---------------------------------------------------------------- python


def _py_signature(node: ast.FunctionDef | ast.AsyncFunctionDef) -> str:
    try:
        args = ast.unparse(node.args)
    except Exception:
        args = "..."
    ret = ""
    if node.returns is not None:
        try:
            ret = f" -> {ast.unparse(node.returns)}"
        except Exception:
            ret = ""
    prefix = "async def" if isinstance(node, ast.AsyncFunctionDef) else "def"
    return f"{prefix} {node.name}({args}){ret}"


_ROUTE_METHODS = {"get", "post", "put", "patch", "delete", "route", "api_route", "websocket"}


def _decorator_route(dec: ast.expr, handler: str, line: int) -> Route | None:
    if not isinstance(dec, ast.Call) or not isinstance(dec.func, ast.Attribute):
        return None
    attr = dec.func.attr
    if attr not in _ROUTE_METHODS or not dec.args:
        return None
    first = dec.args[0]
    if not (isinstance(first, ast.Constant) and isinstance(first.value, str)):
        return None
    path = first.value
    method = attr.upper()
    if attr in ("route", "api_route"):
        method = "ANY"
        for kw in dec.keywords:
            if kw.arg == "methods" and isinstance(kw.value, (ast.List, ast.Tuple)):
                methods = [
                    e.value.upper()
                    for e in kw.value.elts
                    if isinstance(e, ast.Constant) and isinstance(e.value, str)
                ]
                if methods:
                    method = ",".join(methods)
    return Route(method=method, path=path, handler=handler, line=line)


def parse_python(text: str, module_package: str) -> FileSymbols:
    out = FileSymbols()
    try:
        tree = ast.parse(text)
    except (SyntaxError, ValueError, RecursionError):
        out.parse_error = True
        return out

    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            out.imports.extend(alias.name for alias in node.names)
        elif isinstance(node, ast.ImportFrom):
            base = node.module or ""
            if node.level:
                # relative import: resolve against the file's package
                parts = module_package.split(".") if module_package else []
                anchor = (
                    ".".join(parts[: len(parts) - node.level + 1])
                    if node.level <= len(parts) + 1
                    else ""
                )
                base = f"{anchor}.{base}".strip(".") if base else anchor
            if base:
                out.imports.append(base)
                out.imports.extend(f"{base}.{a.name}" for a in node.names if a.name != "*")

    def visit(body: list[ast.stmt], owner: str | None) -> None:
        for node in body:
            if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef)):
                name = f"{owner}.{node.name}" if owner else node.name
                out.defs.append(
                    Def(
                        name=name,
                        kind="method" if owner else "function",
                        signature=_py_signature(node),
                        line=node.lineno,
                        end_line=getattr(node, "end_lineno", node.lineno) or node.lineno,
                    )
                )
                for dec in node.decorator_list:
                    route = _decorator_route(dec, name, node.lineno)
                    if route:
                        out.routes.append(route)
            elif isinstance(node, ast.ClassDef):
                bases = ", ".join(ast.unparse(b) for b in node.bases) if node.bases else ""
                out.defs.append(
                    Def(
                        name=node.name,
                        kind="class",
                        signature=f"class {node.name}({bases})" if bases else f"class {node.name}",
                        line=node.lineno,
                        end_line=getattr(node, "end_lineno", node.lineno) or node.lineno,
                    )
                )
                visit(node.body, node.name)

    visit(tree.body, None)
    return out


# ---------------------------------------------------------------- javascript / typescript

_JS_IMPORT = re.compile(
    r"""(?:^|[\s;])(?:import|export)\s+(?:[^'"]*?\s+from\s+)?['"]([^'"]+)['"]"""
    r"""|require\(\s*['"]([^'"]+)['"]\s*\)"""
    r"""|import\(\s*['"]([^'"]+)['"]\s*\)""",
    re.M,
)
_JS_DEFS = [
    (re.compile(r"^\s*export\s+default\s+(?:async\s+)?function\s*\*?\s*(\w+)?", re.M), "function"),
    (re.compile(r"^\s*(?:export\s+)?(?:async\s+)?function\s*\*?\s*(\w+)", re.M), "function"),
    (re.compile(r"^\s*(?:export\s+)?(?:abstract\s+)?class\s+(\w+)", re.M), "class"),
    (re.compile(r"^\s*(?:export\s+)?(?:const|let|var)\s+(\w+)\s*(?::[^=]+)?=", re.M), "const"),
    (re.compile(r"^\s*(?:export\s+)?interface\s+(\w+)", re.M), "interface"),
    (re.compile(r"^\s*(?:export\s+)?type\s+(\w+)\s*=", re.M), "type"),
]
_JS_ROUTE = re.compile(
    r"""\b(?:app|router|server|api)\.(get|post|put|patch|delete|all|use)\(\s*['"`]([^'"`]+)['"`]"""
)


def parse_js(text: str) -> FileSymbols:
    out = FileSymbols()
    for m in _JS_IMPORT.finditer(text):
        spec = m.group(1) or m.group(2) or m.group(3)
        if spec:
            out.imports.append(spec)

    found: list[tuple[int, str, str, str]] = []
    for pattern, kind in _JS_DEFS:
        for m in pattern.finditer(text):
            name = m.group(1) or "default"
            line = text.count("\n", 0, m.start()) + 1
            sig = text[
                m.start() : text.find("\n", m.start())
                if text.find("\n", m.start()) != -1
                else len(text)
            ]
            found.append((line, name, kind, sig.strip()[:160]))
    found.sort()
    seen: set[tuple[int, str]] = set()
    total_lines = text.count("\n") + 1
    for idx, (line, name, kind, sig) in enumerate(found):
        if (line, name) in seen:
            continue
        seen.add((line, name))
        next_line = found[idx + 1][0] - 1 if idx + 1 < len(found) else total_lines
        out.defs.append(
            Def(name=name, kind=kind, signature=sig, line=line, end_line=max(line, next_line))
        )

    for m in _JS_ROUTE.finditer(text):
        line = text.count("\n", 0, m.start()) + 1
        out.routes.append(Route(method=m.group(1).upper(), path=m.group(2), handler="", line=line))
    return out


def next_app_route(path: str) -> Route | None:
    """Next.js App Router conventions: app/**/route.ts -> API route, app/**/page.tsx -> page."""
    m = re.search(r"(?:^|/)app/(.*?)(?:/)?(route|page)\.(tsx?|jsx?)$", path)
    if not m:
        return None
    segments = [
        s for s in m.group(1).split("/") if s and not (s.startswith("(") and s.endswith(")"))
    ]
    url = "/" + "/".join(segments)
    kind = m.group(2)
    return Route(
        method="ROUTE" if kind == "route" else "PAGE", path=url or "/", handler=path, line=1
    )
