"""Verdict Engine (AI Engine Spec §4.3): pure deterministic rules. No LLM, no I/O."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from app.services.fixes.sandbox import TestCounts

PASS = "PASS"  # noqa: S105 - verdict label
PASS_WITH_PRE_EXISTING = "PASS_WITH_PRE_EXISTING_FAILURES"  # noqa: S105 - verdict label
PARTIAL = "PARTIAL"
FAIL = "FAIL"
NEEDS_MANUAL = "NEEDS_MANUAL"


@dataclass
class Stage:
    stage: str
    status: str  # pass | fail | skip | na
    detail: str = ""
    data: dict[str, Any] = field(default_factory=dict)

    def to_json(self) -> dict[str, Any]:
        return {"stage": self.stage, "status": self.status, "detail": self.detail, **self.data}


UNCHANGED_PASS = "UNCHANGED_PASS"  # noqa: S105 - classification label
FIXED_FAILURE = "FIXED_FAILURE"
PRE_EXISTING_FAILURE = "PRE_EXISTING_FAILURE"
NEW_REGRESSION = "NEW_REGRESSION"
NEW_ERROR = "NEW_ERROR"


@dataclass
class TestComparison:
    """Baseline versus after, decided by comparing test identities - never by comparing counts.

    A test that was already failing before the patch is a PRE_EXISTING_FAILURE, not a regression.
    Only a test that passed at baseline and fails afterwards is attributed to the fix.
    """

    unchanged_pass: list[str] = field(default_factory=list)
    fixed_failures: list[str] = field(default_factory=list)
    pre_existing_failures: list[str] = field(default_factory=list)
    new_regressions: list[str] = field(default_factory=list)
    new_errors: list[str] = field(default_factory=list)
    precise: bool = False  # False when the runner did not name its tests
    note: str = ""

    @property
    def introduced(self) -> int:
        return len(self.new_regressions) + len(self.new_errors)

    def to_json(self) -> dict[str, Any]:
        return {
            "unchanged_pass": len(self.unchanged_pass),
            "fixed_failures": self.fixed_failures[:50],
            "pre_existing_failures": self.pre_existing_failures[:50],
            "new_regressions": self.new_regressions[:50],
            "new_errors": self.new_errors[:50],
            "counts": {
                "unchanged_pass": len(self.unchanged_pass),
                "fixed_failures": len(self.fixed_failures),
                "pre_existing_failures": len(self.pre_existing_failures),
                "new_regressions": len(self.new_regressions),
                "new_errors": len(self.new_errors),
            },
            "precise": self.precise,
            "note": self.note,
        }


_BAD = ("failed", "error")


def compare(baseline: TestCounts | None, after: TestCounts | None) -> TestComparison:
    """Classify every test into one of the five states. Deterministic: no model involved."""
    if baseline is None or after is None or not baseline.parsable or not after.parsable:
        return TestComparison(note="tests did not produce comparable results")

    if baseline.complete and after.complete:
        out = TestComparison(precise=True)
        for name, now in sorted(after.results.items()):
            was = baseline.results.get(name)
            if now in _BAD:
                if was in _BAD:
                    out.pre_existing_failures.append(name)
                elif was == "passed":
                    (out.new_errors if now == "error" else out.new_regressions).append(name)
                else:
                    # new or previously skipped test that fails now: attribute it to the patch
                    (out.new_errors if now == "error" else out.new_regressions).append(name)
            elif now == "passed" and was in _BAD:
                out.fixed_failures.append(name)
            elif now == "passed":
                out.unchanged_pass.append(name)
        # a test that existed and passed at baseline but is gone afterwards was removed by the patch
        for name, was in sorted(baseline.results.items()):
            if was == "passed" and name not in after.results:
                out.new_regressions.append(f"{name} (no longer runs)")
        return out

    # No full map: named failures are still exact evidence of what is new.
    if baseline.failing or after.failing:
        failed_before = set(baseline.failing)
        failed_after = set(after.failing)
        return TestComparison(
            pre_existing_failures=sorted(failed_before & failed_after),
            fixed_failures=sorted(failed_before - failed_after),
            new_regressions=sorted(failed_after - failed_before),
            precise=False,
            note="failure names compared; passing tests were not named by the runner",
        )

    # Counts only: the most we can say is whether failures grew.
    grew = (after.failed + after.errors) - (baseline.failed + baseline.errors)
    comparison = TestComparison(
        precise=False, note="only counts were available from the test runner"
    )
    if grew > 0:
        comparison.new_regressions = [f"{grew} more failing test(s) than baseline"]
    elif baseline.failed + baseline.errors:
        comparison.pre_existing_failures = [
            f"{baseline.failed + baseline.errors} failing test(s) already failing at baseline"
        ]
    return comparison


def regressions(baseline: TestCounts | None, after: TestCounts | None) -> list[str]:
    """Backwards-compatible helper: just the failures this patch introduced."""
    result = compare(baseline, after)
    return result.new_regressions + result.new_errors


def decide(
    *,
    apply_ok: bool,
    static_new_high: int,
    tests_available: bool,
    baseline: TestCounts | None,
    after: TestCounts | None,
    timed_out: bool,
    comparison: TestComparison,
    covered: bool,
    full_suite_ran: bool,
    rereview_available: bool,
    original_resolved: bool,
    new_high: int,
    new_other: int,
) -> str:
    """AI Engine Spec 4.3, with the baseline rule made explicit: only failures the patch
    introduced can fail a fix. Pre-existing failures are reported, never blamed."""
    # FAIL: hard evidence that the patch is wrong
    if not apply_ok:
        return FAIL
    if static_new_high:
        return FAIL
    if comparison.new_regressions or comparison.new_errors:
        return FAIL
    if new_high:
        return FAIL
    # NEEDS_MANUAL: no trustworthy evidence either way
    if not tests_available:
        return NEEDS_MANUAL
    if timed_out or baseline is None or after is None:
        return NEEDS_MANUAL
    if not baseline.parsable or not after.parsable:
        return NEEDS_MANUAL
    if after.executed == 0 or not covered:
        return NEEDS_MANUAL
    if not rereview_available:
        return NEEDS_MANUAL
    # PARTIAL: the patch looks sound but the picture is incomplete
    if not original_resolved:
        return PARTIAL
    if new_other:
        return PARTIAL
    if not full_suite_ran:
        return PARTIAL
    # Everything the patch touched is green; say plainly what was already red.
    if comparison.pre_existing_failures:
        return PASS_WITH_PRE_EXISTING
    return PASS
