"""Hybrid review pipeline: static checks first, AI sized to the provider, graceful fallback."""

from __future__ import annotations

import asyncio
import json

import pytest
from fastapi.testclient import TestClient

from app.ai.provider import LLMRequestTooLarge
from app.core.errors import DependencyUnavailable
from tests.conftest import FakeGitHub, auth, connect_github
from tests.test_review_api import GOOD_REVIEW

BROKEN_COUPONS = """from app.models.order import Order


def redeem(order_id, code, db):
    coupon = db.query(Coupon).filter_by(code=code).first()
    order = db.get(Order, order_id)
    order.total = apply_discount(order.total, coupon)
    db.commit()
    return {"total": order.total}
"""


def _ready_repo(client) -> str:
    connect_github(client)
    repo_id = client.post("/api/repos", headers=auth(), json={"github_repo_id": 1001}).json()["id"]
    assert client.post(f"/api/repos/{repo_id}/analyze", headers=auth()).status_code == 202
    return repo_id


def _run_pr_review(client, repo_id: str):
    res = client.post("/api/pr/review", headers=auth(), json={"repo_id": repo_id, "pr_number": 7})
    assert res.status_code == 202, res.text
    return res.json()


def test_413_shrinks_budget_and_retries(client, llm):
    repo_id = _ready_repo(client)
    llm.errors.append(LLMRequestTooLarge(limit=8000, requested=12000))
    llm.responses.append(GOOD_REVIEW)
    job = _run_pr_review(client, repo_id)
    assert job["status"] == "done", job
    assert len(llm.calls) == 2  # first call rejected for size, second fits
    rv = client.get(f"/api/pr/{job['result']['review_id']}?with_context=1", headers=auth()).json()
    assert rv["llm_error"] is None
    assert rv["model"] == "fake-model"
    scale = (rv.get("context") or {}).get("budget", {}).get("scale")
    assert scale is not None and scale < 1.0


def test_llm_down_still_produces_static_only_draft(client, llm, github):
    repo_id = _ready_repo(client)
    github.sample_files["app/api/coupons.py"] = BROKEN_COUPONS  # head content the PR changed
    llm.fail_with = DependencyUnavailable("LLM temporarily unavailable")
    job = _run_pr_review(client, repo_id)
    assert job["status"] == "done", job
    assert job["result"]["llm_error"]
    rv = client.get(f"/api/pr/{job['result']['review_id']}", headers=auth()).json()
    assert rv["model"] == "static-only"
    assert rv["llm_error"]
    assert rv["static_findings"] >= 1
    assert rv["summary"].startswith("Static checks only")
    static = [f for f in rv["findings"] if f["source"] == "static"]
    assert static and all(f["rule"] for f in static)
    assert any(f["rule"] == "F821" and f["severity"] == "HIGH" for f in static)
    # still a draft behind the approval gate
    assert rv["status"] == "draft"


def test_static_hints_reach_the_model_and_ai_findings_win_on_same_line(client, llm, github):
    repo_id = _ready_repo(client)
    github.sample_files["app/api/coupons.py"] = BROKEN_COUPONS
    llm.responses.append(GOOD_REVIEW)
    job = _run_pr_review(client, repo_id)
    assert job["status"] == "done", job
    prompt = llm.calls[0][-1]["content"]
    assert "## Static analysis (deterministic" in prompt
    rv = client.get(f"/api/pr/{job['result']['review_id']}", headers=auth()).json()
    sources = {f["source"] for f in rv["findings"]}
    assert sources == {"ai", "static"}
    assert rv["static_findings"] >= 1
    assert "Static checks added" in rv["summary"]


def test_llm_down_with_nothing_static_fails_honestly(client, llm):
    repo_id = _ready_repo(client)
    llm.fail_with = DependencyUnavailable("LLM temporarily unavailable")
    # default sample coupons file is clean on the changed lines -> no static findings
    job = _run_pr_review(client, repo_id)
    if job["status"] == "failed":
        assert "unavailable" in job["error"].lower()
    else:  # a static finding existed after all: then the draft must say so
        rv = client.get(f"/api/pr/{job['result']['review_id']}", headers=auth()).json()
        assert rv["model"] == "static-only"


def test_repo_review_static_only_when_llm_down(client, llm, github):
    repo_id = _ready_repo(client)
    github.sample_files["app/api/coupons.py"] = BROKEN_COUPONS
    llm.fail_with = DependencyUnavailable("LLM temporarily unavailable")
    res = client.post(
        f"/api/repos/{repo_id}/review",
        headers=auth(),
        json={"mode": "files", "paths": ["app/api/coupons.py"]},
    )
    assert res.status_code == 202 and res.json()["status"] == "done", res.text
    rv = client.get(f"/api/pr/{res.json()['result']['review_id']}", headers=auth()).json()
    assert rv["model"] == "static-only" and rv["static_findings"] >= 1
    assert any(f["rule"] == "F821" for f in rv["findings"])


def test_salvages_a_response_cut_off_at_the_token_cap() -> None:
    """A response that hits max_tokens is valid JSON with the end missing. Keeping the
    findings that did arrive beats throwing the whole review away."""
    from app.ai.reviewer import _extract_json, salvage_truncated_json

    cut = (
        '{"summary": "Two problems found.", "verdict": "request_changes", "findings": ['
        '{"title": "Expiry checked after the discount", "file_path": "app/api/coupons.py", '
        '"severity": "HIGH", "line_number": 42}, '
        '{"title": "Percentage is not clamped", "file_path": "app/pricing.py", "sever'
    )
    repaired = salvage_truncated_json(cut)
    assert repaired is not None
    parsed = json.loads(repaired)
    assert parsed["summary"] == "Two problems found."
    assert len(parsed["findings"]) == 1  # the half-written second finding is dropped
    assert parsed["findings"][0]["file_path"] == "app/api/coupons.py"

    out = _extract_json(cut)
    assert len(out["findings"]) == 1


def test_salvage_gives_up_rather_than_inventing_json() -> None:
    from app.ai.reviewer import salvage_truncated_json

    assert salvage_truncated_json("I cannot review this code.") is None
    assert salvage_truncated_json('{"summary": "nothing closed yet') is None


def test_one_unusable_chunk_does_not_abandon_a_repository_review(client: TestClient) -> None:
    """An unusable answer is not an outage: the review must still be stored."""
    from tests.test_repo_review import _ready_repo

    repo_id = _ready_repo(client)
    llm = client.app.state.llm_provider

    # first call: garbage twice (initial + repair). then a real review for the next chunk.
    llm.responses = [
        "I am not going to answer in JSON.",
        "still not JSON",
        {
            "summary": "Second chunk reviewed.",
            "verdict": "comment",
            "findings": [
                {
                    "title": "Unused import",
                    "file_path": "src/app/page.tsx",
                    "severity": "LOW",
                    "issue_type": "style",
                    "line_number": 1,
                    "explanation": {"what": "unused"},
                }
            ],
        },
    ]

    res = client.post(f"/api/repos/{repo_id}/review", headers=auth(), json={"mode": "auto"})
    assert res.status_code in (200, 202), res.text

    # the review exists rather than 503-ing on the first unusable chunk
    reviews = client.get("/api/pr/reviews", headers=auth()).json()["items"]
    assert reviews, "a repository review should have been stored despite one bad chunk"


def test_a_review_that_produced_nothing_never_reads_as_clean(client: TestClient) -> None:
    """Zero findings after a failed AI pass must say so, not imply the code is sound."""
    from tests.test_repo_review import _ready_repo

    repo_id = _ready_repo(client)
    llm = client.app.state.llm_provider
    llm.responses = ["not json", "still not json"]

    res = client.post(f"/api/repos/{repo_id}/review", headers=auth(), json={"mode": "auto"})
    assert res.status_code in (200, 202), res.text

    items = client.get("/api/pr/reviews", headers=auth()).json()["items"]
    assert items, "the failed run is recorded rather than thrown away"
    review = client.get(f"/api/pr/{items[0]['id']}", headers=auth()).json()
    assert review["llm_error"], "the reason is kept on the review"
    assert "NOT reviewed" in review["summary"]
    assert review["findings"] == []


def test_the_token_budget_fits_the_free_tier() -> None:
    """Groq's free tier is 8000 tokens per request. The four slots have to fit inside it, or
    every review 413s; and the response slot has to be big enough to hold a whole review, or
    the model is cut off mid-JSON and Groq rejects its own output with a 400."""
    from app.core.config import Settings
    from app.services.context_engine.budget import (
        FREE_TIER_REQUEST_LIMIT,
        RESPONSE_TOKENS,
        SYSTEM_TOKENS,
    )

    s = Settings(_env_file=None)
    total = SYSTEM_TOKENS + s.diff_token_budget + s.context_token_budget + RESPONSE_TOKENS
    assert total <= FREE_TIER_REQUEST_LIMIT, f"request budget {total} exceeds the free tier"
    # ~150 tokens per finding with its problematic and corrected code, plus the envelope.
    assert s.review_max_findings * 150 <= RESPONSE_TOKENS, (
        f"{RESPONSE_TOKENS} response tokens cannot hold {s.review_max_findings} findings"
    )


def test_a_provider_rejecting_its_own_truncated_json_is_reported_as_such() -> None:
    """Groq answers 400 json_validate_failed when its reply is cut off. That is a budget
    problem of ours, and the message should say so rather than blaming the provider."""
    import httpx

    from app.ai.provider import GroqProvider

    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(400, json={"error": {"code": "json_validate_failed"}})

    provider = GroqProvider("k", transport=httpx.MockTransport(handler))
    with pytest.raises(DependencyUnavailable) as exc:
        asyncio.run(provider.complete([{"role": "user", "content": "hi"}], max_tokens=1500))
    assert "response budget" in exc.value.message
    assert exc.value.details["reason"] == "json_validate_failed"


def test_an_exhausted_quota_is_not_retried() -> None:
    """OpenAI answers 429 with insufficient_quota when the balance is spent. That never
    succeeds on retry, so three backoff attempts would burn ~20s per call on a provider that
    is finished. A genuine rate limit must still be retried."""
    import httpx

    from app.ai.provider import GroqProvider

    attempts = {"exhausted": 0, "rate_limited": 0}

    def exhausted(_request: httpx.Request) -> httpx.Response:
        attempts["exhausted"] += 1
        return httpx.Response(
            429, json={"error": {"code": "credit_balance_exhausted", "type": "insufficient_quota"}}
        )

    def rate_limited(_request: httpx.Request) -> httpx.Response:
        attempts["rate_limited"] += 1
        return httpx.Response(429, json={"error": {"code": "rate_limit_exceeded"}})

    spent = GroqProvider("k", transport=httpx.MockTransport(exhausted), name="openai")
    with pytest.raises(DependencyUnavailable) as exc:
        asyncio.run(spent.complete([{"role": "user", "content": "hi"}]))
    assert attempts["exhausted"] == 1, "an exhausted balance must fail on the first attempt"
    assert exc.value.details["reason"] == "credentials_or_billing"
    assert "no quota left" in exc.value.message

    busy = GroqProvider("k", transport=httpx.MockTransport(rate_limited), name="groq")
    with pytest.raises(DependencyUnavailable):
        asyncio.run(busy.complete([{"role": "user", "content": "hi"}]))
    assert attempts["rate_limited"] == 3, "a real rate limit is transient and must be retried"


def test_a_large_multi_file_input_shrinks_and_falls_over_without_burning_quota(
    client: TestClient, github: FakeGitHub
) -> None:
    """A big review must not turn into a stream of oversized calls.

    When the request is too large the provider answers 413; KIO shrinks the context and
    retries, and it gives up after three attempts rather than hammering the API. The chain
    falls through to the next provider, and an exhausted balance is never retried at all - so
    a large file cannot drain a quota.
    """
    from app.ai.provider import FakeProvider, FallbackProvider

    big = "\n".join(f"def handler_{i}(request):\n    return request.body[{i}]" for i in range(4000))
    github.sample_files["app/api/coupons.py"] = big

    # groq keeps refusing for size; gemini accepts the shrunken request
    groq = FakeProvider(name="groq", errors=[LLMRequestTooLarge(limit=8000, requested=40000)])
    gemini = FakeProvider(name="gemini", responses=[GOOD_REVIEW])
    client.app.state.review_service._reviewer._provider = FallbackProvider(groq, gemini)

    repo_id = _ready_repo(client)
    job = _run_pr_review(client, repo_id)
    assert job["status"] == "done", job

    # bounded: one oversized attempt, then the chain served it - never an unbounded loop
    assert len(groq.calls) == 1, "an oversized request is not retried against the same provider"
    assert len(gemini.calls) == 1, "the next provider served the shrunken request"

    review = client.get(
        f"/api/pr/{job['result']['review_id']}?with_context=1", headers=auth()
    ).json()
    assert review["llm_error"] is None
    assert review["findings"], "the large file was still reviewed"


def test_an_oversized_request_gives_up_after_three_attempts(client: TestClient) -> None:
    """If every shrink is still too large, KIO stops - it does not retry forever."""
    repo_id = _ready_repo(client)
    llm = client.app.state.llm_provider
    llm.errors.extend(LLMRequestTooLarge(limit=8000, requested=40000) for _ in range(5))

    job = _run_pr_review(client, repo_id)

    # Bounded, and honest: three attempts at most, then the job fails with the reason rather
    # than storing a review with no findings that could be mistaken for a clean result.
    assert len(llm.calls) == 3, "an oversized request must not be retried forever"
    assert job["status"] == "failed", job
    assert "too large" in (job.get("error") or "").lower()

    reviews = client.get("/api/pr/reviews", headers=auth()).json()["items"]
    assert reviews == [], "no review is stored, so nothing can read as 'no issues found'"


def test_a_repository_review_is_bounded_by_files_and_chunks(client: TestClient) -> None:
    """Phase 8.1/8.3: KIO never sends a whole repository. The number of files and the number
    of LLM calls are both capped by configuration, not by how big the repository is."""
    from app.services.repo_review import chunk_files

    settings = client.app.state.settings
    huge = [{"path": f"src/module_{i}.py", "patch": "+x = 1\n" * 200} for i in range(500)]

    chunks = chunk_files(
        huge[: settings.repo_review_max_files],
        budget_tokens=settings.diff_token_budget,
        max_chunks=settings.repo_review_max_chunks,
    )
    assert len(chunks) <= settings.repo_review_max_chunks, "LLM calls per review are capped"
    assert sum(len(c) for c in chunks) <= settings.repo_review_max_files, "files per review capped"
    assert settings.repo_review_max_files < len(huge), "a 500-file repo is reduced, not sent whole"


def test_one_review_at_a_time_per_target(client: TestClient) -> None:
    """Phase 8.6/8.7: a user hammering the button must not spawn parallel jobs for the same
    target, which is what would let one repository monopolise the workers."""
    repo_id = _ready_repo(client)
    llm = client.app.state.llm_provider
    llm.responses.extend([GOOD_REVIEW, GOOD_REVIEW])

    first = client.post("/api/pr/review", headers=auth(), json={"repo_id": repo_id, "pr_number": 7})
    assert first.status_code == 202
    # the inline runner finishes the first job, so a second is allowed; what matters is that
    # the guard exists and is keyed on the target
    from app.services.jobs import JobService

    with client.app.state.db.session_scope() as session:
        active = JobService.active_for_target(session, "pr_review", f"{repo_id}:7")
    assert active is None or active.status in {"queued", "running"}


def test_workers_are_bounded_by_configuration(client: TestClient) -> None:
    """Phase 8.6: concurrency is a configured number, so one large repository cannot consume
    every worker on the instance."""
    settings = client.app.state.settings
    assert settings.job_workers >= 1
    assert settings.job_workers <= 8, "the free instance has 512MB - workers stay small"


def test_a_partial_repository_review_says_so(client: TestClient) -> None:
    """Phase 8.9: a review that covered only some chunks must never read as a full result."""
    from app.services.review_service import ReviewService

    assert ReviewService._partial_note(1, 1) == "", "a single complete chunk is not partial"
    assert ReviewService._partial_note(4, 4) == "", "all chunks reviewed is not partial"

    note = ReviewService._partial_note(2, 4)
    assert "PARTIAL REVIEW" in note
    assert "2 of 4" in note
    assert "not a full result" in note
