"""Inline-review data contract: exact ranges, real code snippets, corrected code, all findings."""

from __future__ import annotations

from app.ai.reviewer import AIReviewer
from app.ai.schemas import Finding, ReviewOutput
from app.services.static_checks import fixed_snippet, run_static_checks
from tests.conftest import SAMPLE_REPO, auth, connect_github
from tests.test_review_api import GOOD_REVIEW

BASE = {
    "issue_type": "logic_error",
    "title": "t",
    "file_path": "a.py",
    "explanation": {"what": "w"},
}


def test_schema_accepts_full_severity_scale_and_normalizes_ranges():
    f = Finding(**BASE, severity="critical", line_number=10, end_line=8)
    assert f.severity == "CRITICAL" and f.end_line == 10  # end before start -> single line
    f = Finding(**BASE, severity="warning", line_number="12", end_line="14")
    assert f.severity == "MEDIUM" and (f.line_number, f.end_line) == (12, 14)
    f = Finding(**BASE, severity="note", line_number=None, end_line=9)
    assert f.severity == "INFO" and f.end_line is None
    f = Finding(**BASE, severity="weird", line_number=3)
    assert f.severity == "MEDIUM"  # unknown label never breaks validation


def test_schema_strips_markdown_fences_from_fixed_code():
    f = Finding(**BASE, severity="HIGH", line_number=1, fixed_code="```python\nx = 1\n```")
    assert f.fixed_code == "x = 1"
    assert Finding(**BASE, severity="HIGH", line_number=1, fixed_code="").fixed_code == ""
    assert Finding(**BASE, severity="HIGH", line_number=1).fixed_code is None


def test_review_output_keeps_every_finding_up_to_cap():
    many = [{**BASE, "severity": "LOW", "line_number": i} for i in range(1, 31)]
    out = ReviewOutput(summary="s", findings=many)
    assert len(out.findings) == 30
    # over the cap the extras are truncated, never rejected: a chatty model still yields a review
    flood = ReviewOutput(summary="s", findings=[{**BASE, "severity": "LOW"}] * 60)
    assert len(flood.findings) == 40 and flood.dropped_invalid == 0


def test_filter_clamps_range_to_hunk_and_keeps_all_findings(llm):
    reviewer = AIReviewer(llm, max_findings=12)
    ctx = {
        "changed": [{"path": "a.py", "hunks": [{"new_start": 10, "new_end": 20}]}],
        "candidates": [],
    }
    findings = [
        Finding(
            **{**BASE, "title": "range past hunk"}, severity="HIGH", line_number=12, end_line=25
        ),
        Finding(**{**BASE, "title": "inside"}, severity="LOW", line_number=15, end_line=16),
        Finding(**{**BASE, "title": "outside"}, severity="MEDIUM", line_number=40, end_line=41),
    ]
    kept, dropped = reviewer._filter(findings, ctx)
    assert len(kept) == 3 and dropped == []
    by_title = {f.title: f for f in kept}
    assert (by_title["range past hunk"].line_number, by_title["range past hunk"].end_line) == (
        12,
        12,
    )
    assert (by_title["inside"].line_number, by_title["inside"].end_line) == (15, 16)
    assert by_title["outside"].line_number is None and by_title["outside"].end_line is None
    assert by_title["outside"].needs_verification is True
    assert [f.severity for f in kept] == ["HIGH", "MEDIUM", "LOW"]  # full order preserved


def test_static_findings_carry_end_line_and_corrected_code():
    text = "import os\nimport sys\n\ndef f(a=[]):\n    return sys.argv\n"
    found = run_static_checks({"m.py": text})
    unused = next(f for f in found if f.rule == "F401")
    assert unused.line_number == 1 and unused.end_line == 1
    assert unused.fixed_code == ""  # the fix is: delete the line
    mutable = next(f for f in found if f.rule == "B006")
    assert mutable.end_line == 4  # ruff reports the exact span


def test_fixed_snippet_applies_edits_inside_the_range():
    text = "a = 1\nb = 2\nc = 3\n"
    edits = [
        {
            "location": {"row": 2, "column": 1},
            "end_location": {"row": 2, "column": 6},
            "content": "b = 20",
        }
    ]
    assert fixed_snippet(text, edits, 2, 2) == "b = 20"
    deletion = [
        {
            "location": {"row": 2, "column": 1},
            "end_location": {"row": 3, "column": 1},
            "content": "",
        }
    ]
    assert fixed_snippet(text, deletion, 2, 2) == ""
    assert fixed_snippet(text, [], 1, 1) is None


def _ready_repo(client) -> str:
    connect_github(client)
    repo_id = client.post("/api/repos", headers=auth(), json={"github_repo_id": 1001}).json()["id"]
    assert client.post(f"/api/repos/{repo_id}/analyze", headers=auth()).status_code == 202
    return repo_id


def test_api_findings_expose_ranges_snippets_and_fixes(client, llm):
    repo_id = _ready_repo(client)
    scripted = {
        **GOOD_REVIEW,
        "findings": [
            {
                **GOOD_REVIEW["findings"][0],
                "line_number": 9,
                "end_line": 10,
                "fixed_code": "    coupon = Coupon()\n    if coupon.expired():\n        raise ValueError(code)",  # noqa: E501
            },
            GOOD_REVIEW["findings"][1],
        ],
    }
    llm.responses.append(scripted)
    job = client.post(
        "/api/pr/review", headers=auth(), json={"repo_id": repo_id, "pr_number": 7}
    ).json()
    assert job["status"] == "done", job
    rv = client.get(f"/api/pr/{job['result']['review_id']}", headers=auth()).json()
    assert "CRITICAL" in rv["counts"] and "INFO" in rv["counts"]
    ai = next(
        f for f in rv["findings"] if f["source"] == "ai" and f["file_path"] == "app/api/coupons.py"
    )
    assert ai["start_line"] == ai["line_number"]
    if ai["line_number"] is not None:  # inside the diff hunk -> exact code from the repo
        assert ai["end_line"] >= ai["line_number"]
        expected = "\n".join(
            SAMPLE_REPO["app/api/coupons.py"].split("\n")[ai["line_number"] - 1 : ai["end_line"]]
        )
        assert ai["problematic_code"] == expected
        assert ai["fixed_code"].startswith("    coupon = Coupon()")
    else:
        assert ai["needs_verification"] is True
    # every finding the engine returned is exposed, none collapsed
    assert len(rv["findings"]) >= 2


# ---- tolerance: one malformed finding must never sink a whole review ------------------------


def test_review_output_drops_only_the_malformed_findings():
    good = {**BASE, "severity": "HIGH", "line_number": 3}
    out = ReviewOutput.model_validate(
        {
            "summary": "s",
            "findings": [
                good,
                {"severity": "HIGH"},  # no title / file_path / explanation
                {**BASE, "severity": "LOW", "explanation": "just a sentence"},
                {**BASE, "severity": "LOW", "evidence": "a.py"},
                "not even an object",
            ],
        }
    )
    titles = [f.title for f in out.findings]
    assert len(out.findings) == 3 and out.dropped_invalid == 2
    assert titles.count("t") == 3
    assert out.findings[1].explanation.what == "just a sentence"
    assert out.findings[2].evidence == ["a.py"]


def test_review_output_accepts_the_shapes_models_actually_return():
    # a bare list of findings
    assert len(ReviewOutput.model_validate([{**BASE, "severity": "LOW"}]).findings) == 1
    # "issues" instead of "findings"
    assert len(ReviewOutput.model_validate({"issues": [{**BASE, "severity": "LOW"}]}).findings) == 1
    # a single finding object rather than a list
    assert len(ReviewOutput.model_validate({"findings": {**BASE, "severity": "LOW"}}).findings) == 1
    # explanation fields that are null, and a non-string summary
    out = ReviewOutput.model_validate(
        {
            "summary": 42,
            "findings": [{**BASE, "severity": "LOW", "explanation": {"what": None, "why": "w"}}],
        }
    )
    assert out.summary == "42" and out.findings[0].explanation.why == "w"
    # nothing usable at all still validates, with zero findings
    assert ReviewOutput.model_validate({"summary": "none"}).findings == []


def test_extract_json_accepts_a_top_level_list():
    from app.ai.reviewer import _extract_json

    assert _extract_json('[{"a": 1}]') == {"findings": [{"a": 1}]}
    assert _extract_json('```json\n{"summary": "x"}\n```') == {"summary": "x"}


def test_reviewer_reports_schema_drops_as_dropped_findings(llm):
    reviewer = AIReviewer(llm, max_findings=12)
    ctx = {
        "changed": [{"path": "a.py", "hunks": [{"new_start": 1, "new_end": 9}]}],
        "candidates": [],
    }
    out = ReviewOutput.model_validate(
        {
            "summary": "s",
            "findings": [{**BASE, "severity": "HIGH", "line_number": 3}, {"severity": "HIGH"}],
        }
    )
    kept, _dropped = reviewer._filter(out.findings, ctx)
    assert len(kept) == 1 and out.dropped_invalid == 1


# ---- review_v2: verdict, testing assessment, positive observations --------------------------


def test_review_output_carries_verdict_testing_and_positives():
    out = ReviewOutput.model_validate(
        {
            "summary": "s",
            "verdict": "changes requested",
            "testing": "No test covers the expired-coupon path.",
            "positives": ["Expiry check moved before the discount", ""],
            "findings": [{**BASE, "severity": "CRITICAL", "line_number": 3}],
        }
    )
    assert out.verdict == "CHANGES_REQUESTED"
    assert out.testing.startswith("No test covers")
    assert out.positives == ["Expiry check moved before the discount"]
    assert out.findings[0].severity == "CRITICAL"


def test_verdict_aliases_and_unknown_values():
    def verdict(v):
        return ReviewOutput.model_validate({"verdict": v}).verdict

    assert verdict("APPROVE") == "APPROVE"
    assert verdict("approved") == "APPROVE"
    assert verdict("LGTM") == "APPROVE"
    assert verdict("APPROVE WITH MINOR CHANGES") == "APPROVE_WITH_MINOR_CHANGES"
    assert verdict("Changes Requested") == "CHANGES_REQUESTED"
    assert verdict("HIGH RISK") == "HIGH_RISK"
    assert verdict("do_not_merge") == "HIGH_RISK"
    assert verdict("something else") == ""  # unknown never breaks validation
    assert verdict(None) == ""


def test_worst_verdict_across_repo_review_chunks():
    from app.services.review_service import _worst_verdict

    assert _worst_verdict(["APPROVE", "CHANGES_REQUESTED"]) == "CHANGES_REQUESTED"
    assert _worst_verdict(["APPROVE", "APPROVE_WITH_MINOR_CHANGES"]) == "APPROVE_WITH_MINOR_CHANGES"
    assert _worst_verdict(["CHANGES_REQUESTED", "HIGH_RISK"]) == "HIGH_RISK"
    assert _worst_verdict(["APPROVE", "APPROVE"]) == "APPROVE"
    assert _worst_verdict([]) == ""
    assert _worst_verdict(["", "nonsense"]) == ""
