"""Deterministic static layer: ruff for Python, regex rules for every language."""

from __future__ import annotations

from app.services.static_checks import render_static_section, run_static_checks

PY_BAD = """import os

def redeem(order, coupon, seen=[]):
    total = apply_discount(order.total, coupon)
    try:
        save(total)
    except:
        pass
    return totl
"""

JS_BAD = """export function render(el, html) {
  el.innerHTML = html;
  try { risky(); } catch (e) {}
  const v = eval(html);
  console.log(v);
  return v; // TODO: remove
}
"""


def test_ruff_flags_undefined_names_and_bugbear_on_python():
    found = run_static_checks({"app/api/coupons.py": PY_BAD})
    rules = {f.rule for f in found}
    assert "F821" in rules  # apply_discount / totl undefined -> HIGH broken_dependency
    assert "B006" in rules  # mutable default argument
    assert "E722" in rules  # bare except
    assert "F401" in rules  # unused import -> LOW
    high = [f for f in found if f.rule == "F821"]
    assert high and high[0].severity == "HIGH" and high[0].issue_type == "broken_dependency"
    assert high[0].line_number in (4, 9)
    unused = next(f for f in found if f.rule == "F401")
    assert unused.severity == "LOW" and unused.suggested_fix  # ruff's fix message
    # sorted by severity: HIGH first
    assert found[0].severity == "HIGH"


def test_regex_rules_cover_js_and_secrets():
    found = run_static_checks(
        {
            "web/src/render.ts": JS_BAD,
            "config.py": 'API_KEY = "abcdefghijklmnopqrstuvwxyz"\nTOKEN = "ghp_" + "a" * 36\n',
        }
    )
    rules = {f.rule for f in found}
    assert {
        "KIO-JS-EVAL",
        "KIO-JS-INNERHTML",
        "KIO-JS-EMPTY-CATCH",
        "KIO-JS-CONSOLE",
        "KIO-TODO",
    } <= rules
    assert "KIO-SECRET-ASSIGN" in rules
    eval_hit = next(f for f in found if f.rule == "KIO-JS-EVAL")
    assert eval_hit.line_number == 4 and eval_hit.severity == "HIGH"


def test_only_changed_lines_filter_and_caps():
    found_all = run_static_checks({"a.py": PY_BAD})
    found_changed = run_static_checks({"a.py": PY_BAD}, only_lines={"a.py": [(3, 3)]})
    assert len(found_changed) < len(found_all)
    assert all(f.line_number == 3 for f in found_changed if f.line_number)
    capped = run_static_checks({"a.py": PY_BAD}, max_findings=2)
    assert len(capped) == 2


def test_non_source_files_and_empty_input_are_ignored():
    assert run_static_checks({"README.md": "TODO everything", "logo.png": "TODO"}) == []
    assert run_static_checks({}) == []


def test_render_static_section_is_compact_and_labelled():
    found = run_static_checks({"a.py": PY_BAD})
    text = render_static_section(found)
    assert text.startswith("## Static analysis (deterministic")
    assert "[F821]" in text and "a.py:" in text
    assert render_static_section([]) == ""
