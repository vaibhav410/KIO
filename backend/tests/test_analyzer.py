"""Repository Analyzer (FR-B1..B3): analysis_json shape, graph, tests map, routes, caps."""

from __future__ import annotations

import json

from app.services.repo_analyzer.analyzer import analyze_archive, detect_test_command
from app.services.repo_analyzer.parsers import next_app_route, parse_js, parse_python
from tests.conftest import SAMPLE_REPO, build_tarball

META = {"name": "hello-world", "full_name": "octocat/hello-world", "default_branch": "main"}


def _analyze(**kw: object) -> tuple[dict, dict]:  # type: ignore[type-arg]
    return analyze_archive(build_tarball(SAMPLE_REPO), repo_meta=META, ref="main", **kw)  # type: ignore[arg-type]


def test_analysis_shape_and_stats() -> None:
    analysis, mind_map = _analyze()
    assert analysis["version"] == 1 and analysis["ref"] == "main"
    st = analysis["stats"]
    assert st["files"] == len(SAMPLE_REPO)
    assert st["parsed"] >= 12
    assert "Python" in st["languages"] and "TypeScript" in st["languages"]
    assert {"Python", "Node.js", "GitHub Actions"} <= set(st["frameworks"])
    assert st["parse_errors"] == 0
    assert analysis["caps"]["truncated"] is False
    assert "README.md" in analysis["key_files"]
    assert mind_map["nodes"][0]["id"] == "root"
    assert any(n["id"] == "d:app" for n in mind_map["nodes"])


def test_python_symbols_imports_and_routes() -> None:
    analysis, _ = _analyze()
    coupons = analysis["symbols"]["app/api/coupons.py"]
    names = {d["name"] for d in coupons["defs"]}
    assert "redeem" in names
    redeem = next(d for d in coupons["defs"] if d["name"] == "redeem")
    assert redeem["signature"].startswith("def redeem(order: Order, code: str) -> Order")
    assert redeem["line"] == 8 and redeem["end_line"] >= 12
    assert set(coupons["imports"]) == {"app/models/order.py", "app/services/pricing.py"}
    assert analysis["import_graph"]["app/api/routes.py"] == ["app/api/coupons.py"]
    assert "app/api/routes.py" in analysis["reverse_imports"]["app/api/coupons.py"]
    assert "tests/test_coupons.py" in analysis["reverse_imports"]["app/api/coupons.py"]
    order_defs = {d["name"]: d for d in analysis["symbols"]["app/models/order.py"]["defs"]}
    assert (
        order_defs["Coupon"]["kind"] == "class" and order_defs["Coupon.expired"]["kind"] == "method"
    )
    routes = {(r["method"], r["path"]) for r in analysis["routes"]}
    assert ("POST", "/coupons/redeem") in routes
    assert ("ROUTE", "/api/health") in routes
    assert ("GET", "/ping") in routes


def test_test_map_and_test_command() -> None:
    analysis, _ = _analyze()
    assert analysis["test_map"]["app/api/coupons.py"] == ["tests/test_coupons.py"]
    assert analysis["test_map"]["web/src/lib/api.ts"] == ["web/src/lib/api.test.ts"]
    assert analysis["test_command"] == "pytest -q --cov=app"
    assert analysis["test_command_source"] == "ci:.github/workflows/ci.yml"


def test_js_import_resolution() -> None:
    analysis, _ = _analyze()
    assert analysis["import_graph"]["web/src/lib/api.ts"] == ["web/src/lib/utils.ts"]
    assert analysis["import_graph"]["web/src/lib/api.test.ts"] == ["web/src/lib/api.ts"]
    api_defs = {d["name"]: d["kind"] for d in analysis["symbols"]["web/src/lib/api.ts"]["defs"]}
    assert api_defs == {"apiRequest": "function", "API_URL": "const"}


def test_file_cap_marks_truncated_and_size_cap_degrades() -> None:
    analysis, mind_map = _analyze(max_files=5)
    assert analysis["caps"]["truncated"] is True
    assert analysis["stats"]["files"] == 5
    assert mind_map["meta"]["truncated"] is True

    small, _ = _analyze(json_max_bytes=1_500)
    assert small["caps"]["truncated"] is True
    assert small["caps"]["degraded"]
    assert len(json.dumps(small)) < 20_000


def test_detect_test_command_fallbacks() -> None:
    assert detect_test_command(
        {"package.json": '{"scripts":{"test":"jest"}}'}, {"package.json"}
    ) == ("npm test", "package.json")
    assert detect_test_command({}, {"go.mod", "main.go"}) == ("go test ./...", "go.mod")
    assert detect_test_command({}, {"x.py"}) == ("pytest -q", "default:python")
    assert detect_test_command({}, {"README.md"}) == (None, "none")


def test_parsers_are_static_and_tolerant() -> None:
    broken = parse_python("def broken(:\n", "")
    assert broken.parse_error and broken.defs == []
    js = parse_js(
        "import x from 'y'\nexport default function () {}\nclass A {}\nexport interface B {}\n"
    )
    assert [d.kind for d in js.defs] == ["function", "class", "interface"]
    assert next_app_route("src/app/(marketing)/pricing/page.tsx").path == "/pricing"
    assert next_app_route("app/api/users/[id]/route.ts").path == "/api/users/[id]"
    assert next_app_route("src/lib/x.ts") is None
