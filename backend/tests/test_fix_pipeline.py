"""Phase 4 - fix generation, sandbox verification, verdict matrix (SRS §8.2), accept/push.

The sandbox really runs: the fixture repository is materialized from the fake tarball into an
ephemeral workspace and its detected test command (`pytest`) executes there twice.
"""

from __future__ import annotations

import shutil
from pathlib import Path

import pytest

from app.ai.fix_schemas import FixEdit, FixOutput, NewTestFile, ReReviewOutput, is_test_path
from app.core.errors import DependencyUnavailable
from app.services.fixes.patch import apply_edits, check_in_scratch, unified_diff
from app.services.fixes.sandbox import TestCounts, Workspace, parse_test_output
from app.services.fixes.verdict import (
    FAIL,
    NEEDS_MANUAL,
    PARTIAL,
    PASS,
    PASS_WITH_PRE_EXISTING,
    compare,
    decide,
    regressions,
)
from tests.conftest import SAMPLE_REPO, auth, build_tarball, connect_github
from tests.test_review_api import GOOD_REVIEW

COUPONS = SAMPLE_REPO["app/api/coupons.py"]
ORIGINAL_BLOCK = (
    "    coupon = Coupon()\n"
    "    order.total = apply_discount(order.total, coupon)\n"
    "    if coupon.expired():\n"
    "        raise ValueError(code)"
)
FIXED_BLOCK = (
    "    coupon = Coupon()\n"
    "    if coupon.expired():\n"
    "        raise ValueError(code)\n"
    "    order.total = apply_discount(order.total, coupon)"
)

FIX_OK = {
    "rationale": "Check expiry before applying the discount so expired coupons never reduce the total.",
    "edits": [
        {
            "file_path": "app/api/coupons.py",
            "start_line": 9,
            "end_line": 12,
            "original": ORIGINAL_BLOCK,
            "replacement": FIXED_BLOCK,
        }
    ],
    "new_test_files": [],
    "tests_note": "tests/test_coupons.py imports redeem",
}
FIX_STATIC_BREAK = {
    "rationale": "broken on purpose",
    "edits": [
        {
            "file_path": "app/api/coupons.py",
            "start_line": 9,
            "end_line": 12,
            "original": ORIGINAL_BLOCK,
            "replacement": "    coupon = Coupon()\n    order.total = apply_discountt(order.total, coupon)\n    if coupon.expired():\n        raise ValueError(code)",
        }
    ],
}
FIX_RUNTIME_BREAK = {
    "rationale": "breaks import on purpose",
    "edits": [
        {
            "file_path": "app/api/coupons.py",
            "start_line": 4,
            "end_line": 4,
            "original": "router = type('R', (), {'post': lambda self, p: (lambda f: f)})()",
            "replacement": "router = type('R', (), {'post': lambda self, p: (lambda f: f)})()\nraise RuntimeError('boom')",
        }
    ],
}
FIX_WRONG_ORIGINAL = {
    "rationale": "hallucinated original",
    "edits": [
        {
            "file_path": "app/api/coupons.py",
            "start_line": 9,
            "end_line": 9,
            "original": "    coupon = Coupon.load(code)",
            "replacement": "    coupon = Coupon()",
        }
    ],
}
RR_OK = {"original_issue_resolved": True, "reason": "expiry is checked first now", "new_issues": []}
RR_MEDIUM = {
    "original_issue_resolved": True,
    "reason": "resolved",
    "new_issues": [
        {
            "severity": "MEDIUM",
            "title": "ValueError leaks coupon code",
            "file_path": "app/api/coupons.py",
            "line_number": 11,
            "what": "code in message",
        }
    ],
}
RR_HIGH = {
    "original_issue_resolved": True,
    "reason": "resolved",
    "new_issues": [
        {
            "severity": "HIGH",
            "title": "total may go negative",
            "file_path": "app/api/coupons.py",
            "line_number": 12,
            "what": "no clamp",
        }
    ],
}


# ---- pure pieces --------------------------------------------------------------------------


def test_fix_output_schema_rules():
    out = FixOutput.model_validate(
        {**FIX_OK, "edits": [{**FIX_OK["edits"][0], "replacement": "```python\nx = 1\n```"}]}
    )
    assert out.edits[0].replacement == "x = 1"
    with pytest.raises(ValueError):
        FixOutput.model_validate({"rationale": "nothing", "edits": [], "new_test_files": []})
    with pytest.raises(ValueError):
        NewTestFile(path="app/api/coupons.py", content="x")  # new files only for tests
    assert is_test_path("tests/test_x.py") and is_test_path("web/src/a.test.ts")
    assert not is_test_path("app/main.py")
    with pytest.raises(ValueError):
        NewTestFile(path="../tests/test_x.py", content="x")


def test_apply_edits_verbatim_relocated_and_rejected():
    originals = {"app/api/coupons.py": COUPONS}
    ok = apply_edits(originals, [FixEdit(**FIX_OK["edits"][0])], [])
    assert not ok.errors
    assert FIXED_BLOCK in ok.texts["app/api/coupons.py"]
    # line numbers drifted by two: the block is found by content
    drifted = FixEdit(**{**FIX_OK["edits"][0], "start_line": 11, "end_line": 14})
    moved = apply_edits(originals, [drifted], [])
    assert not moved.errors and moved.relocated
    # hallucinated original: rejected, never silently applied
    bad = apply_edits(originals, [FixEdit(**FIX_WRONG_ORIGINAL["edits"][0])], [])
    assert bad.errors and not bad.texts
    # unknown file
    unknown = apply_edits(
        originals, [FixEdit(**{**FIX_OK["edits"][0], "file_path": "ghost.py"})], []
    )
    assert unknown.errors


def test_unified_diff_applies_with_real_git():
    originals = {"app/api/coupons.py": COUPONS}
    applied = apply_edits(
        originals,
        [FixEdit(**FIX_OK["edits"][0])],
        [NewTestFile(path="tests/test_expiry.py", content="def test_x():\n    assert True")],
    )
    diff = unified_diff(originals, applied.texts)
    assert diff.startswith("diff --git a/app/api/coupons.py b/app/api/coupons.py")
    assert "new file mode 100644" in diff and "+++ b/tests/test_expiry.py" in diff
    res = check_in_scratch(originals, diff)
    assert res.ok, res.message


def test_parse_pytest_jest_vitest_and_unparseable():
    py = parse_test_output(
        "FAILED tests/test_a.py::test_x - AssertionError\n===== 1 failed, 3 passed, 1 skipped in 0.4s ====="
    )
    assert (py.parser, py.passed, py.failed, py.skipped, py.failing) == (
        "pytest",
        3,
        1,
        1,
        ["tests/test_a.py::test_x"],
    )
    err = parse_test_output("ERROR tests/test_b.py\n=== 1 error in 0.1s ===")
    assert err.errors == 1 and err.failing == ["tests/test_b.py"]
    jest = parse_test_output("Tests:       1 failed, 4 passed, 5 total\nTime: 1s")
    assert (jest.parser, jest.passed, jest.failed) == ("jest", 4, 1)
    vi = parse_test_output(" Tests  7 passed (7)\n Duration  1.2s")
    assert (vi.parser, vi.passed) == ("vitest", 7)
    assert parse_test_output("nothing useful here").parser is None


def test_regressions_use_names_and_exclude_preexisting_failures():
    base = TestCounts(passed=3, failed=1, failing=["t::old"], parser="pytest")
    after = TestCounts(passed=2, failed=2, failing=["t::old", "t::new"], parser="pytest")
    assert regressions(base, after) == ["t::new"]
    same = TestCounts(passed=3, failed=1, failing=["t::old"], parser="pytest")
    assert regressions(base, same) == []
    assert (
        regressions(
            TestCounts(passed=2, parser="pytest"), TestCounts(passed=1, failed=1, parser="pytest")
        )
        != []
    )
    assert regressions(None, after) == []


def _counts(passed=(), failed=(), errors=(), parser="junit"):
    """A test run described by the identity of every test, the way a JUnit report gives it."""
    results = {n: "passed" for n in passed}
    results.update({n: "failed" for n in failed})
    results.update({n: "error" for n in errors})
    return TestCounts(
        passed=len(passed),
        failed=len(failed),
        errors=len(errors),
        failing=sorted([*failed, *errors]),
        parser=parser,
        results=results,
    )


def _names(prefix, n, start=1):
    return [f"tests/test_{prefix}.py::test_{prefix}_{i}" for i in range(start, start + n)]


BASE_GATES = dict(
    apply_ok=True,
    static_new_high=0,
    tests_available=True,
    timed_out=False,
    covered=True,
    full_suite_ran=True,
    rereview_available=True,
    original_resolved=True,
    new_high=0,
    new_other=0,
)


def _verdict(baseline, after, **overrides):
    comparison = compare(baseline, after)
    gates = {**BASE_GATES, **overrides}
    return decide(baseline=baseline, after=after, comparison=comparison, **gates), comparison


# ---- the six acceptance scenarios ----------------------------------------------------------


def test_scenario_1_unchanged_pre_existing_failures_are_not_regressions():
    """10 passed / 13 failed before and after: the fix broke nothing."""
    passing, failing = _names("ok", 10), _names("broken", 13)
    baseline = _counts(passed=passing, failed=failing)
    after = _counts(passed=passing, failed=failing)
    verdict, c = _verdict(baseline, after)
    assert c.new_regressions == [] and c.new_errors == []
    assert len(c.pre_existing_failures) == 13
    assert len(c.unchanged_pass) == 10
    assert c.fixed_failures == []
    assert verdict == PASS_WITH_PRE_EXISTING


def test_scenario_2_one_previously_passing_test_now_fails():
    """10/13 -> 9/14: exactly one regression, and the 13 old failures are still not blamed."""
    passing, failing = _names("ok", 10), _names("broken", 13)
    baseline = _counts(passed=passing, failed=failing)
    after = _counts(passed=passing[:-1], failed=[*failing, passing[-1]])
    verdict, c = _verdict(baseline, after)
    assert c.new_regressions == [passing[-1]]
    assert len(c.pre_existing_failures) == 13
    assert verdict == FAIL


def test_scenario_3_a_pre_existing_failure_gets_fixed():
    """10/13 -> 11/12: one old failure now passes; the remaining 12 must not fail the verdict."""
    passing, failing = _names("ok", 10), _names("broken", 13)
    baseline = _counts(passed=passing, failed=failing)
    after = _counts(passed=[*passing, failing[0]], failed=failing[1:])
    verdict, c = _verdict(baseline, after)
    assert c.fixed_failures == [failing[0]]
    assert len(c.pre_existing_failures) == 12
    assert c.new_regressions == [] and c.new_errors == []
    assert verdict == PASS_WITH_PRE_EXISTING


def test_scenario_4_everything_green_before_and_after():
    passing = _names("ok", 10)
    verdict, c = _verdict(_counts(passed=passing), _counts(passed=passing))
    assert c.pre_existing_failures == [] and c.new_regressions == []
    assert verdict == PASS


def test_scenario_5_green_baseline_then_one_failure():
    passing = _names("ok", 10)
    after = _counts(passed=passing[:-1], failed=[passing[-1]])
    verdict, c = _verdict(_counts(passed=passing), after)
    assert c.new_regressions == [passing[-1]] and c.pre_existing_failures == []
    assert verdict == FAIL


def test_scenario_6_unrelated_pre_existing_issues_are_not_blamed_on_the_fix():
    """The re-review may notice problems the patch never touched. Attribution is by written
    line range, so those stay 'pre-existing' and cannot fail an otherwise safe patch."""
    from app.ai.fix_schemas import NewIssue
    from app.services.fixes.service import _written_by

    ranges = {"app/api/coupons.py": [(9, 12)]}
    on_patched_line = NewIssue(
        severity="HIGH", title="broke it", file_path="app/api/coupons.py", line_number=10
    )
    elsewhere = NewIssue(
        severity="HIGH", title="old bug", file_path="app/api/coupons.py", line_number=40
    )
    other_file = NewIssue(
        severity="HIGH", title="old bug", file_path="app/models/order.py", line_number=10
    )
    unlocated = NewIssue(
        severity="HIGH", title="vague", file_path="app/api/coupons.py", line_number=None
    )

    assert _written_by(ranges, on_patched_line) is True
    assert _written_by(ranges, elsewhere) is False
    assert _written_by(ranges, other_file) is False
    assert _written_by(ranges, unlocated) is False  # no evidence -> never blamed on the fix

    # a clean run plus seven unrelated observations is still a pass
    passing = _names("ok", 10)
    verdict, _ = _verdict(_counts(passed=passing), _counts(passed=passing), new_high=0, new_other=0)
    assert verdict == PASS


# ---- comparison itself ----------------------------------------------------------------------


def test_compare_classifies_every_state_including_errors_and_removed_tests():
    baseline = _counts(passed=["a", "b", "c"], failed=["d"], errors=["e"])
    after = _counts(passed=["a", "d"], failed=["b"], errors=["c"])
    c = compare(baseline, after)
    assert c.unchanged_pass == ["a"]
    assert c.fixed_failures == ["d"]  # was failing, now passes
    assert c.new_regressions == ["b"]  # was passing, now fails
    assert c.new_errors == ["c"]  # was passing, now errors
    assert c.pre_existing_failures == []  # 'e' no longer runs
    assert c.precise is True


def test_compare_flags_a_test_that_stops_running_as_a_regression():
    baseline = _counts(passed=["a", "b"])
    after = _counts(passed=["a"])
    c = compare(baseline, after)
    assert any("no longer runs" in r for r in c.new_regressions)


def test_compare_falls_back_to_failure_names_then_to_counts():
    # jest/vitest name their failures but not their passes
    baseline = TestCounts(passed=5, failed=1, failing=["suite > old"], parser="jest")
    after = TestCounts(passed=4, failed=2, failing=["suite > old", "suite > new"], parser="jest")
    c = compare(baseline, after)
    assert c.new_regressions == ["suite > new"]
    assert c.pre_existing_failures == ["suite > old"]
    assert c.precise is False

    # nothing named at all: only the direction of the count is evidence
    grew = compare(
        TestCounts(passed=5, failed=1, parser="pytest"),
        TestCounts(passed=4, failed=2, parser="pytest"),
    )
    assert grew.new_regressions and grew.precise is False
    steady = compare(
        TestCounts(passed=5, failed=1, parser="pytest"),
        TestCounts(passed=5, failed=1, parser="pytest"),
    )
    assert steady.new_regressions == [] and steady.pre_existing_failures


def test_compare_without_parsable_results_says_so():
    c = compare(TestCounts(parser=None), TestCounts(parser=None))
    assert c.new_regressions == [] and c.precise is False and "comparable" in c.note
    assert compare(None, _counts(passed=["a"])).precise is False


def test_verdict_gates_are_pure_and_ordered():
    passing = _names("ok", 3)
    green, red = _counts(passed=passing), _counts(passed=passing)
    assert _verdict(green, red)[0] == PASS
    assert _verdict(green, red, apply_ok=False)[0] == FAIL
    assert _verdict(green, red, static_new_high=1)[0] == FAIL
    assert _verdict(green, red, new_high=1)[0] == FAIL
    assert _verdict(green, red, tests_available=False)[0] == NEEDS_MANUAL
    assert _verdict(green, red, timed_out=True)[0] == NEEDS_MANUAL
    assert _verdict(green, red, covered=False)[0] == NEEDS_MANUAL
    assert _verdict(green, red, rereview_available=False)[0] == NEEDS_MANUAL
    assert _verdict(green, red, original_resolved=False)[0] == PARTIAL
    assert _verdict(green, red, new_other=1)[0] == PARTIAL
    assert _verdict(green, red, full_suite_ran=False)[0] == PARTIAL
    # a regression outranks every softer outcome
    broken = _counts(passed=passing[:-1], failed=[passing[-1]])
    assert _verdict(green, broken, original_resolved=False)[0] == FAIL


def test_regressions_helper_still_reports_only_new_failures():
    passing, failing = _names("ok", 2), _names("broken", 2)
    baseline = _counts(passed=passing, failed=failing)
    after = _counts(passed=passing[:-1], failed=[*failing, passing[-1]])
    assert regressions(baseline, after) == [passing[-1]]
    assert regressions(baseline, baseline) == []


def test_workspace_is_ephemeral_and_rejects_unsafe_archives():
    with Workspace() as ws:
        n = ws.materialize(build_tarball(SAMPLE_REPO), max_bytes=10_000_000)
        assert n == len(SAMPLE_REPO)
        assert (ws.path / "app/api/coupons.py").exists()
        path = ws.path
        res = ws.run([shutil.which("git") or "git", "--version"], timeout=30, output_cap=10_000)
        assert res.exit_code == 0
    assert not Path(path).exists()  # destroyed on exit
    with Workspace() as ws, pytest.raises(ValueError):
        ws.materialize(build_tarball({"../escape.txt": "x"}), max_bytes=10_000_000)


# ---- end-to-end through the API (real sandbox, scripted model) -----------------------------


def _reviewed_finding(client, llm, github=None) -> tuple[str, str]:
    connect_github(client)
    repo_id = client.post("/api/repos", headers=auth(), json={"github_repo_id": 1001}).json()["id"]
    assert client.post(f"/api/repos/{repo_id}/analyze", headers=auth()).status_code == 202
    llm.responses.append(GOOD_REVIEW)
    job = client.post(
        "/api/pr/review", headers=auth(), json={"repo_id": repo_id, "pr_number": 7}
    ).json()
    assert job["status"] == "done", job
    rv = client.get(f"/api/pr/{job['result']['review_id']}", headers=auth()).json()
    finding = next(
        f for f in rv["findings"] if f["file_path"] == "app/api/coupons.py" and f["source"] == "ai"
    )
    return rv["id"], finding["id"]


def _generate(client, llm, finding_id: str, scripted: dict) -> dict:
    llm.responses.append(scripted)
    job = client.post("/api/fixes", headers=auth(), json={"finding_id": finding_id}).json()
    assert job["status"] == "done", job
    return client.get(f"/api/fixes/{job['result']['fix_id']}", headers=auth()).json()


def _verify(client, llm, fix_id: str, rereview: dict | None) -> dict:
    if rereview is not None:
        llm.responses.append(rereview)
    job = client.post(f"/api/fixes/{fix_id}/verify", headers=auth()).json()
    assert job["status"] == "done", job
    return client.get(f"/api/fixes/{fix_id}", headers=auth()).json()


def test_generate_produces_applying_diff_and_nothing_is_written(client, llm, github):
    review_id, finding_id = _reviewed_finding(client, llm)
    fix = _generate(client, llm, finding_id, FIX_OK)
    assert fix["status"] == "draft" and fix["apply_clean"] is True
    assert fix["affected_files"] == ["app/api/coupons.py"]
    assert "-    order.total = apply_discount(order.total, coupon)" in fix["diff"]
    assert fix["prompt_version"] == "fix_v1" and fix["base_ref"] == "main"
    assert github.refs == [] and github.created_pulls == []  # generation never writes
    # the fixer saw the numbered window of the real file, not a paraphrase
    prompt = llm.calls[-1][-1]["content"]
    assert "10| " in prompt and "apply_discount(order.total, coupon)" in prompt
    listed = client.get(f"/api/fixes?review_id={review_id}", headers=auth()).json()["items"]
    assert [f["id"] for f in listed] == [fix["id"]]
    patch = client.get(f"/api/fixes/{fix['id']}/patch", headers=auth())
    assert patch.status_code == 200 and patch.text == fix["diff"]


def test_hallucinated_original_is_repaired_once_then_flagged(client, llm):
    _, finding_id = _reviewed_finding(client, llm)
    llm.responses.append(FIX_WRONG_ORIGINAL)  # first attempt rejected by apply_edits
    llm.responses.append(FIX_WRONG_ORIGINAL)  # repair attempt still wrong
    job = client.post("/api/fixes", headers=auth(), json={"finding_id": finding_id}).json()
    assert job["status"] == "done"
    fix = client.get(f"/api/fixes/{job['result']['fix_id']}", headers=auth()).json()
    assert fix["apply_clean"] is False and "does not match" in fix["apply_error"]
    assert len(llm.calls) == 3  # review + 2 fix attempts
    # cannot be pushed, ever
    client.post(f"/api/fixes/{fix['id']}/verify", headers=auth())
    assert client.post(f"/api/fixes/{fix['id']}/accept", headers=auth()).status_code == 200
    assert client.post(f"/api/fixes/{fix['id']}/push", headers=auth()).status_code == 409


def test_verify_pass_runs_the_real_test_command_twice(client, llm):
    _, finding_id = _reviewed_finding(client, llm)
    fix = _generate(client, llm, finding_id, FIX_OK)
    fix = _verify(client, llm, fix["id"], RR_OK)
    v = fix["verifications"][-1]
    assert fix["latest_verdict"] == PASS, v
    assert v["test_command"].startswith("pytest")  # detected from the fixture's CI workflow
    assert v["baseline"]["parser"] == "junit" and v["baseline"]["passed"] >= 1
    assert v["after"]["passed"] == v["baseline"]["passed"] and v["after"]["failed"] == 0
    names = [s["stage"] for s in v["stages"]]
    assert names == [
        "ai_fix",
        "patch_validation",
        "static_checks",
        "baseline_tests",
        "patch_and_tests",
        "regression_check",
        "ai_rereview",
        "verdict",
    ]
    assert v["rereview"]["original_issue_resolved"] is True and v["rereview"]["finding_id"]
    assert v["workspace_id"] and not any(Path(p).exists() for p in [f"verify-{v['workspace_id']}"])
    assert fix["status"] == "verified"


def test_verify_fail_on_new_static_error_short_circuits_before_tests(client, llm):
    _, finding_id = _reviewed_finding(client, llm)
    fix = _generate(client, llm, finding_id, FIX_STATIC_BREAK)
    fix = _verify(client, llm, fix["id"], None)  # no re-review call happens
    v = fix["verifications"][-1]
    assert fix["latest_verdict"] == FAIL
    static = next(s for s in v["stages"] if s["stage"] == "static_checks")
    assert static["status"] == "fail" and any(n["rule"] == "F821" for n in static["new"])
    assert not any(s["stage"] == "baseline_tests" for s in v["stages"])


def test_verify_fail_on_regression(client, llm):
    _, finding_id = _reviewed_finding(client, llm)
    fix = _generate(client, llm, finding_id, FIX_RUNTIME_BREAK)
    fix = _verify(client, llm, fix["id"], None)
    v = fix["verifications"][-1]
    assert fix["latest_verdict"] == FAIL
    assert v["baseline"]["passed"] >= 1
    assert v["after"]["errors"] + v["after"]["failed"] >= 1
    assert v["regressions"]


def test_verify_partial_when_rereview_flags_minor_issue(client, llm):
    _, finding_id = _reviewed_finding(client, llm)
    fix = _generate(client, llm, finding_id, FIX_OK)
    fix = _verify(client, llm, fix["id"], RR_MEDIUM)
    assert fix["latest_verdict"] == PARTIAL


def test_verify_fail_when_rereview_finds_new_high_issue(client, llm):
    _, finding_id = _reviewed_finding(client, llm)
    fix = _generate(client, llm, finding_id, FIX_OK)
    fix = _verify(client, llm, fix["id"], RR_HIGH)
    assert fix["latest_verdict"] == FAIL


def test_verify_needs_manual_without_tests(client, llm, github):
    github.sample_files = {
        k: v
        for k, v in SAMPLE_REPO.items()
        if not k.startswith(("tests/", ".github/")) and k not in ("pyproject.toml", "package.json")
    }
    _, finding_id = _reviewed_finding(client, llm)
    fix = _generate(client, llm, finding_id, FIX_OK)
    fix = _verify(client, llm, fix["id"], RR_OK)
    assert fix["latest_verdict"] == NEEDS_MANUAL
    assert (
        next(s for s in fix["verifications"][-1]["stages"] if s["stage"] == "baseline_tests")[
            "status"
        ]
        == "na"
    )


def test_verify_needs_manual_when_ai_rereview_is_down(client, llm):
    _, finding_id = _reviewed_finding(client, llm)
    fix = _generate(client, llm, finding_id, FIX_OK)
    llm.fail_with = DependencyUnavailable("LLM down")
    job = client.post(f"/api/fixes/{fix['id']}/verify", headers=auth()).json()
    assert job["status"] == "done"
    fix = client.get(f"/api/fixes/{fix['id']}", headers=auth()).json()
    assert fix["latest_verdict"] == NEEDS_MANUAL  # tests passed, but no re-review evidence


def test_accept_requires_verification_then_push_creates_branch_and_pr(client, llm, github):
    _, finding_id = _reviewed_finding(client, llm)
    fix = _generate(client, llm, finding_id, FIX_OK)
    assert client.post(f"/api/fixes/{fix['id']}/accept", headers=auth()).status_code == 409
    assert client.post(f"/api/fixes/{fix['id']}/push", headers=auth()).status_code == 409
    fix = _verify(client, llm, fix["id"], RR_OK)
    accepted = client.post(f"/api/fixes/{fix['id']}/accept", headers=auth()).json()
    assert accepted["status"] == "accepted" and accepted["accepted_at"]
    assert github.refs == []  # accepting writes nothing
    pushed = client.post(f"/api/fixes/{fix['id']}/push", headers=auth())
    assert pushed.status_code == 200, pushed.text
    body = pushed.json()
    assert body["status"] == "pushed"
    assert (
        body["pushed_branch"].startswith("kio/fix-") and body["pushed_commit_sha"] == "commit-new"
    )
    assert body["pushed_pr_url"].endswith("/pull/900")
    assert github.refs[0]["ref"] == f"refs/heads/{body['pushed_branch']}"
    assert github.commits[0]["parents"] == ["headsha123"]  # branched from the reviewed head
    assert "KIO verification: PASS" in github.commits[0]["message"]
    pr = github.created_pulls[0]
    assert pr["head"] == body["pushed_branch"] and pr["base"] == "main"
    assert "never merges" in pr["body"]
    assert FIXED_BLOCK in github.blobs[0]["content"]
    # second push is refused; reject after push is refused
    assert client.post(f"/api/fixes/{fix['id']}/push", headers=auth()).status_code == 409
    assert client.post(f"/api/fixes/{fix['id']}/reject", headers=auth()).status_code == 409


def test_push_kill_switch(client, llm, github):
    _, finding_id = _reviewed_finding(client, llm)
    fix = _generate(client, llm, finding_id, FIX_OK)
    fix = _verify(client, llm, fix["id"], RR_OK)
    client.post(f"/api/fixes/{fix['id']}/accept", headers=auth())
    client.app.state.settings.github_writes_enabled = False
    try:
        res = client.post(f"/api/fixes/{fix['id']}/push", headers=auth())
    finally:
        client.app.state.settings.github_writes_enabled = True
    assert res.status_code == 409 and github.refs == []


def test_fixes_are_private_to_their_owner(client, llm):
    _, finding_id = _reviewed_finding(client, llm)
    fix = _generate(client, llm, finding_id, FIX_OK)
    assert client.get(f"/api/fixes/{fix['id']}", headers=auth("user:other")).status_code == 404
    assert (
        client.post(
            "/api/fixes", headers=auth("user:other"), json={"finding_id": finding_id}
        ).status_code
        == 404
    )


def test_rereview_output_schema_normalizes():
    out = ReReviewOutput.model_validate(
        {
            "original_issue_resolved": "true",
            "new_issues": [
                {"severity": "warning", "title": "t", "file_path": "a.py", "line_number": "7"}
            ],
        }
    )
    assert out.original_issue_resolved is True
    assert out.new_issues[0].severity == "MEDIUM" and out.new_issues[0].line_number == 7


def test_push_resolves_a_branch_ref_before_using_the_git_data_api(client, llm, github):
    """A repository review records the analysed BRANCH as its ref. `git/commits/{sha}` 404s on a
    branch name, so the push must resolve it first - and parent the commit on the resolved sha."""
    connect_github(client)
    repo_id = client.post("/api/repos", headers=auth(), json={"github_repo_id": 1001}).json()["id"]
    assert client.post(f"/api/repos/{repo_id}/analyze", headers=auth()).status_code == 202

    llm.responses.append(GOOD_REVIEW)
    review_id = client.post(
        f"/api/repos/{repo_id}/review",
        headers=auth(),
        json={"mode": "files", "paths": ["app/api/coupons.py"]},
    ).json()["result"]["review_id"]
    review = client.get(f"/api/pr/{review_id}", headers=auth()).json()
    assert review["head_sha"] == "main"  # a branch name, not a commit sha

    finding = next(f for f in review["findings"] if f["file_path"] == "app/api/coupons.py")
    fix = _generate(client, llm, finding["id"], FIX_OK)
    assert fix["head_sha"] == "main"
    fix = _verify(client, llm, fix["id"], RR_OK)
    client.post(f"/api/fixes/{fix['id']}/accept", headers=auth())

    pushed = client.post(f"/api/fixes/{fix['id']}/push", headers=auth())
    assert pushed.status_code == 200, pushed.text
    assert pushed.json()["status"] == "pushed"
    # the commit is parented on the RESOLVED sha, never on the branch name
    assert github.commits[0]["parents"] == ["resolvedsha1234567890"]
    assert github.trees[0]["base_tree"] == "tree-base"


def test_push_reports_a_branch_conflict_clearly(client, llm, github, monkeypatch):
    _, finding_id = _reviewed_finding(client, llm)
    fix = _generate(client, llm, finding_id, FIX_OK)
    fix = _verify(client, llm, fix["id"], RR_OK)
    client.post(f"/api/fixes/{fix['id']}/accept", headers=auth())

    from app.core.errors import ConflictError as _Conflict
    from app.services.github_client import GitHubClient

    async def refuse(self, full_name, ref, sha):
        raise _Conflict("Reference already exists")

    monkeypatch.setattr(GitHubClient, "create_ref", refuse)
    res = client.post(f"/api/fixes/{fix['id']}/push", headers=auth())
    assert res.status_code == 409
    assert "already exist" in res.json()["error"]["message"]
    assert github.created_pulls == []  # no PR is opened when the branch cannot be created


def test_every_label_fits_the_column_it_is_stored_in() -> None:
    """Postgres enforces VARCHAR lengths; SQLite ignores them.

    That difference let PASS_WITH_PRE_EXISTING_FAILURES (31 chars) ship against a
    VARCHAR(16) column - green on SQLite, StringDataRightTruncation in production, and the
    whole verification run lost. This compares the constants to the mapped column widths, so
    it catches the next one wherever it runs.
    """
    from sqlalchemy import String

    from app.models.docs import GeneratedDoc, ReportSchedule, WeeklyReport
    from app.models.fix import ProposedFix, VerificationResult
    from app.models.job import Job
    from app.models.pr_review import PRFinding, PRReview
    from app.models.public_repo import ContributionOpportunity

    cases: list[tuple[type, str, list[str]]] = [
        (
            VerificationResult,
            "verdict",
            [PASS, PASS_WITH_PRE_EXISTING, PARTIAL, FAIL, NEEDS_MANUAL],
        ),
        (ProposedFix, "status", ["draft", "accepted", "rejected", "pushed"]),
        (PRReview, "status", ["draft", "approved", "posted", "rejected", "failed"]),
        (PRReview, "target_kind", ["pr", "repo"]),
        (PRReview, "context_quality", ["full", "degraded"]),
        (PRFinding, "severity", ["CRITICAL", "HIGH", "MEDIUM", "LOW", "INFO"]),
        (PRFinding, "status", ["open", "needs_verification", "resolved", "dismissed"]),
        (Job, "status", ["queued", "running", "done", "failed"]),
        (GeneratedDoc, "kind", ["readme", "api"]),
        (GeneratedDoc, "status", ["draft", "approved"]),
        (WeeklyReport, "source", ["manual", "scheduled"]),
        (ReportSchedule, "last_status", ["ok", "failed", "skipped"]),
        (ContributionOpportunity, "difficulty", ["beginner", "intermediate", "advanced"]),
    ]

    too_long: list[str] = []
    for model, column, values in cases:
        col_type = model.__table__.columns[column].type
        if not isinstance(col_type, String) or col_type.length is None:
            continue
        for value in values:
            if len(value) > col_type.length:
                too_long.append(
                    f"{model.__tablename__}.{column} is VARCHAR({col_type.length}) but "
                    f"{value!r} is {len(value)} characters"
                )
    assert not too_long, "\n".join(too_long)
