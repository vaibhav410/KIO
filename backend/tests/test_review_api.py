"""Review lifecycle API (FR-C1..C3): draft -> approve -> explicit post; the approval gate."""

from __future__ import annotations

from fastapi.testclient import TestClient

from app.ai.provider import FakeProvider
from tests.conftest import FakeGitHub, auth, connect_github, error_code

GOOD_REVIEW = {
    "summary": "Applies the discount before checking expiry.",
    "findings": [
        {
            "severity": "HIGH",
            "issue_type": "missing_validation",
            "title": "Discount applied before expiry check",
            "file_path": "app/api/coupons.py",
            "line_number": 9,
            "explanation": {
                "what": "discount first",
                "where": "redeem",
                "why": "expired coupon still applies",
                "impact": "revenue leak",
            },
            "evidence": ["app/models/order.py", "tests/test_coupons.py"],
            "needs_verification": False,
            "suggested_fix": "Check coupon.expired() before applying the discount.",
        },
        {
            "severity": "LOW",
            "issue_type": "missing_test",
            "title": "No test for expired coupons",
            "file_path": "tests/test_coupons.py",
            "line_number": None,
            "explanation": {
                "what": "no expiry case",
                "where": "tests",
                "why": "regression risk",
                "impact": "silent breakage",
            },
            "evidence": ["tests/test_coupons.py"],
            "needs_verification": True,
            "suggested_fix": "Add a test with an expired coupon.",
        },
    ],
}


def _ready_repo(client: TestClient) -> str:
    connect_github(client)
    repo_id = str(
        client.post("/api/repos", headers=auth(), json={"github_repo_id": 1001}).json()["id"]
    )
    assert client.post(f"/api/repos/{repo_id}/analyze", headers=auth()).status_code == 202
    return repo_id


def test_review_requires_analysis(client: TestClient) -> None:
    connect_github(client)
    repo_id = str(
        client.post("/api/repos", headers=auth(), json={"github_repo_id": 1001}).json()["id"]
    )
    job = client.post(
        "/api/pr/review", headers=auth(), json={"repo_id": repo_id, "pr_number": 7}
    ).json()
    assert job["status"] == "failed" and "analysis" in job["error"].lower()


def test_review_job_creates_draft_with_findings(
    client: TestClient, llm: FakeProvider, github: FakeGitHub
) -> None:
    repo_id = _ready_repo(client)
    llm.responses.append(GOOD_REVIEW)
    res = client.post("/api/pr/review", headers=auth(), json={"repo_id": repo_id, "pr_number": 7})
    assert res.status_code == 202, res.text
    job = res.json()
    assert job["status"] == "done" and job["result"]["findings"] == 2
    review_id = job["result"]["review_id"]

    review = client.get(f"/api/pr/{review_id}", headers=auth()).json()
    assert review["status"] == "draft"  # FR-C2: never posted automatically
    assert review["pr_number"] == 7 and review["head_sha"] == "headsha123"
    assert review["model"] == "fake-model" and review["prompt_version"] == "review_v2"
    assert review["context_quality"] == "full"
    assert review["counts"] == {
        "CRITICAL": 0,
        "INFO": 0,
        "HIGH": 1,
        "MEDIUM": 0,
        "LOW": 1,
        "needs_verification": 1,
        "total": 2,
    }
    assert review["context"]["candidates"][0]["path"] == "tests/test_coupons.py"
    high = review["findings"][0]
    assert high["severity"] == "HIGH" and high["line_number"] == 9
    assert high["explanation"]["why"] == "expired coupon still applies"
    assert high["evidence"] == ["app/models/order.py", "tests/test_coupons.py"]
    assert review["findings"][1]["status"] == "needs_verification"
    assert github.comments == []  # nothing was written to GitHub

    # history (FR-C3)
    history = client.get("/api/pr/reviews", headers=auth(), params={"repo_id": repo_id}).json()
    assert history["stats"] == {"reviews": 1, "findings": 2, "high": 1, "posted": 0, "drafts": 1}
    assert history["items"][0]["id"] == review_id

    # picker shows the latest review status per PR
    pulls = client.get(f"/api/repos/{repo_id}/pulls", headers=auth()).json()
    by_number = {p["number"]: p for p in pulls}
    assert (
        by_number[7]["latest_review_status"] == "draft" and by_number[8]["latest_review_id"] is None
    )


def test_post_requires_explicit_approval_then_writes_one_comment(
    client: TestClient, llm: FakeProvider, github: FakeGitHub
) -> None:
    repo_id = _ready_repo(client)
    llm.responses.append(GOOD_REVIEW)
    review_id = client.post(
        "/api/pr/review", headers=auth(), json={"repo_id": repo_id, "pr_number": 7}
    ).json()["result"]["review_id"]

    blocked = client.post(f"/api/pr/{review_id}/post", headers=auth())
    assert blocked.status_code == 409 and error_code(blocked) == "conflict"
    assert github.comments == []

    approved = client.post(f"/api/pr/{review_id}/approve", headers=auth()).json()
    assert approved["status"] == "approved" and approved["approved_at"]
    assert github.comments == []  # approval alone still posts nothing

    posted = client.post(f"/api/pr/{review_id}/post", headers=auth()).json()
    assert posted["status"] == "posted" and posted["posted_comment_url"].endswith("#issuecomment-1")
    assert len(github.comments) == 1
    body = github.comments[0]["body"]
    assert "## KIO review" in body and "HIGH · Discount applied before expiry check" in body
    assert "approved by a human before posting" in body

    assert client.post(f"/api/pr/{review_id}/reject", headers=auth()).status_code == 409
    assert client.post(f"/api/pr/{review_id}/approve", headers=auth()).status_code == 409


def test_reject_and_finding_status_updates(client: TestClient, llm: FakeProvider) -> None:
    repo_id = _ready_repo(client)
    llm.responses.append(GOOD_REVIEW)
    started = client.post(
        "/api/pr/review", headers=auth(), json={"repo_id": repo_id, "pr_number": 7}
    ).json()
    review = client.get(f"/api/pr/{started['result']['review_id']}", headers=auth()).json()
    finding_id = review["findings"][0]["id"]
    updated = client.patch(
        f"/api/pr/{review['id']}/findings/{finding_id}",
        headers=auth(),
        json={"status": "dismissed"},
    ).json()
    assert updated["status"] == "dismissed"
    bad = client.patch(
        f"/api/pr/{review['id']}/findings/{finding_id}", headers=auth(), json={"status": "merged"}
    )
    assert bad.status_code == 422

    rejected = client.post(f"/api/pr/{review['id']}/reject", headers=auth()).json()
    assert rejected["status"] == "rejected"
    assert client.post(f"/api/pr/{review['id']}/post", headers=auth()).status_code == 409


def test_reviews_are_private_and_llm_failure_is_recorded(
    client: TestClient, llm: FakeProvider
) -> None:
    repo_id = _ready_repo(client)
    llm.responses.append(GOOD_REVIEW)
    review_id = client.post(
        "/api/pr/review", headers=auth(), json={"repo_id": repo_id, "pr_number": 7}
    ).json()["result"]["review_id"]
    assert client.get(f"/api/pr/{review_id}", headers=auth("user_bob")).status_code == 404
    assert client.get("/api/pr/reviews", headers=auth("user_bob")).json()["stats"]["reviews"] == 0

    # provider has no more scripted responses -> job fails cleanly, no draft created
    job = client.post(
        "/api/pr/review", headers=auth(), json={"repo_id": repo_id, "pr_number": 8}
    ).json()
    assert job["status"] == "failed" and "scripted" in job["error"]
    assert client.get("/api/pr/reviews", headers=auth()).json()["stats"]["reviews"] == 1


def test_review_files_shows_pr_diff_and_content(client, llm):
    repo_id = _ready_repo(client)
    llm.responses.append(GOOD_REVIEW)
    started = client.post(
        "/api/pr/review", headers=auth(), json={"repo_id": repo_id, "pr_number": 7}
    ).json()
    review_id = started["result"]["review_id"]
    res = client.get(f"/api/pr/{review_id}/files", headers=auth())
    assert res.status_code == 200, res.text
    body = res.json()
    assert body["source"] == "pr" and body["ref"] == "headsha123"
    by_path = {f["path"]: f for f in body["items"]}
    assert by_path["app/api/coupons.py"]["patch"].startswith("@@")
    assert by_path["app/api/coupons.py"]["content"]
    assert by_path["assets/logo.png"]["binary"] is True
    assert by_path["assets/logo.png"]["content"] is None
    # privacy: another user cannot read the files of this review
    other = client.get(f"/api/pr/{review_id}/files", headers=auth("user:other"))
    assert other.status_code == 404


def test_the_kill_switch_blocks_the_review_comment_too(
    client: TestClient, llm: FakeProvider, github: FakeGitHub
) -> None:
    """CLAUDE.md invariant 1: GITHUB_WRITES_ENABLED=false turns *every* write endpoint into a
    409. The fix push honoured it; posting a review comment did not."""
    repo_id = _ready_repo(client)
    llm.responses.append(GOOD_REVIEW)
    review_id = client.post(
        "/api/pr/review", headers=auth(), json={"repo_id": repo_id, "pr_number": 7}
    ).json()["result"]["review_id"]
    assert client.post(f"/api/pr/{review_id}/approve", headers=auth()).status_code == 200

    client.app.state.settings.github_writes_enabled = False

    res = client.post(f"/api/pr/{review_id}/post", headers=auth())
    assert res.status_code == 409
    assert res.json()["error"]["details"]["code"] == "writes_disabled"
    assert not github.comments, "nothing may reach GitHub while writes are disabled"

    client.app.state.settings.github_writes_enabled = True
    ok = client.post(f"/api/pr/{review_id}/post", headers=auth())
    assert ok.status_code == 200
    assert len(github.comments) == 1
