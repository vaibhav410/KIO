"""Context Engine (FR-C5): diff parsing, changed symbols, weighted retrieval, token budget."""

from __future__ import annotations

from app.services.context_engine import (
    TokenBudget,
    changed_symbols,
    estimate_tokens,
    parse_unified_diff,
    retrieve,
)
from app.services.context_engine.budget import (
    RESPONSE_TOKENS,
    SYSTEM_TOKENS,
    signatures_from_analysis,
)
from app.services.context_engine.diff_parser import Hunk, from_github_files
from app.services.repo_analyzer.analyzer import analyze_archive
from tests.conftest import COUPONS_PATCH, SAMPLE_REPO, build_tarball

META = {"name": "hello-world", "full_name": "octocat/hello-world", "default_branch": "main"}
ANALYSIS, _ = analyze_archive(build_tarball(SAMPLE_REPO), repo_meta=META, ref="main")

GIT_DIFF = """diff --git a/app/api/coupons.py b/app/api/coupons.py
index 1..2 100644
--- a/app/api/coupons.py
+++ b/app/api/coupons.py
@@ -8,4 +8,5 @@ def redeem(order: Order, code: str) -> Order:
     coupon = Coupon()
-    order.total -= coupon.amount
+    order.total = apply_discount(order.total, coupon)
+    # note
     if coupon.expired():
diff --git a/package-lock.json b/package-lock.json
new file mode 100644
--- /dev/null
+++ b/package-lock.json
@@ -0,0 +1,2 @@
+{
+}
diff --git a/assets/logo.png b/assets/logo.png
Binary files differ
"""


def test_parse_unified_diff_hunks_and_exclusions() -> None:
    diffs = parse_unified_diff(GIT_DIFF)
    assert [d.path for d in diffs] == ["app/api/coupons.py", "package-lock.json", "assets/logo.png"]
    coupons = diffs[0]
    assert coupons.hunks == [Hunk(8, 4, 8, 5)] and coupons.added == 2 and coupons.removed == 1
    assert diffs[1].status == "added" and diffs[1].excluded  # lockfile: generated
    assert diffs[2].excluded  # binary


def test_changed_symbols_intersect_hunks() -> None:
    diffs = parse_unified_diff(GIT_DIFF)
    hits = changed_symbols(ANALYSIS, diffs)
    assert [h["name"] for h in hits["app/api/coupons.py"]] == ["redeem"]


def test_retrieval_weights_reasons_and_determinism() -> None:
    diffs = parse_unified_diff(GIT_DIFF)
    cands = retrieve(ANALYSIS, diffs)
    by_path = {c.path: c for c in cands}
    assert by_path["tests/test_coupons.py"].weight == 0.95
    assert by_path["tests/test_coupons.py"].reason == "Tests this file"
    assert by_path["app/models/order.py"].weight == 0.90
    assert by_path["app/services/pricing.py"].weight == 0.90
    assert by_path["app/api/routes.py"].weight == 0.80
    assert "app/api/coupons.py" not in by_path  # changed file itself never a candidate
    assert cands == retrieve(ANALYSIS, diffs)  # deterministic
    assert [c.weight for c in cands] == sorted((c.weight for c in cands), reverse=True)
    assert len(cands) <= 24


def test_from_github_files_marks_missing_patch_as_excluded() -> None:
    diffs = from_github_files(
        [
            {
                "filename": "app/api/coupons.py",
                "status": "modified",
                "patch": COUPONS_PATCH,
                "additions": 2,
                "deletions": 1,
            },
            {"filename": "assets/logo.png", "status": "added"},
        ]
    )
    assert diffs[0].hunks and not diffs[0].excluded
    assert diffs[1].excluded


def test_budget_fills_full_then_signatures_then_not_sent() -> None:
    diffs = parse_unified_diff(GIT_DIFF)
    cands = retrieve(ANALYSIS, diffs)
    bodies = {p: SAMPLE_REPO[p] for p in SAMPLE_REPO}
    # 52 tokens: the top candidate fits in full, the next only as signatures, the rest not at all
    plan, texts = TokenBudget(diff_budget=4000, context_budget=52).plan(
        GIT_DIFF,
        cands,
        content_of=lambda p: bodies.get(p),
        signatures_of=lambda p: signatures_from_analysis(ANALYSIS, p),
    )
    modes = [i.mode for i in plan.items]
    assert modes[0] == "full"
    assert "signatures" in modes
    assert "not_sent" in modes
    assert plan.context_used <= 52
    assert all(p in texts for i in plan.items if i.mode != "not_sent" for p in [i.path])
    # against the constants, not copies of them: the slots get retuned for the free tier
    assert plan.total_request_tokens == (
        SYSTEM_TOKENS + plan.diff_tokens + plan.context_used + RESPONSE_TOKENS
    )

    big_diff = "x" * 40_000
    plan2, _ = TokenBudget().plan(
        big_diff, [], content_of=lambda p: None, signatures_of=lambda p: ""
    )
    assert plan2.diff_split_required and plan2.quality == "degraded"
    assert estimate_tokens("abcd" * 100) == 147
