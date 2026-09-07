"""Repository-level reviews (no PR): hotspots, chunking, auto/changes/files modes, gate."""

from __future__ import annotations

from fastapi.testclient import TestClient

from app.services.repo_review import chunk_files, select_hotspots, synthetic_file
from tests.conftest import auth, connect_github, error_code
from tests.test_review_api import GOOD_REVIEW


def _ready_repo(client: TestClient) -> str:
    connect_github(client)
    res = client.post("/api/repos", headers=auth(), json={"github_repo_id": 1001})
    repo_id = res.json()["id"]
    assert client.post(f"/api/repos/{repo_id}/analyze", headers=auth()).status_code == 202
    assert client.get(f"/api/repos/{repo_id}", headers=auth()).json()["analysis_status"] == "done"
    return repo_id


# ---- pure helpers -------------------------------------------------------------------------


def test_select_hotspots_ranks_routes_models_and_dependents():
    analysis = {
        "tree": [
            {"path": "app/api/coupons.py", "role": "source", "size": 900},
            {"path": "app/models/order.py", "role": "source", "size": 400},
            {"path": "app/services/pricing.py", "role": "source", "size": 300},
            {"path": "app/__init__.py", "role": "source", "size": 10},
            {"path": "tests/test_coupons.py", "role": "test", "size": 500},
            {"path": "dist/bundle.min.js", "role": "source", "size": 90000},
        ],
        "reverse_imports": {"app/services/pricing.py": ["app/api/coupons.py", "x", "y"]},
        "routes": [{"handler": "app/api/coupons.py:redeem"}],
    }
    picks = select_hotspots(analysis, limit=3)
    paths = [h["path"] for h in picks]
    assert paths[0] == "app/services/pricing.py"  # 3 dependents x2 + service = 7
    assert "app/api/coupons.py" in paths  # route handler
    assert "app/__init__.py" not in paths and "tests/test_coupons.py" not in paths
    assert "dist/bundle.min.js" not in paths  # excluded generated path
    assert all(h["reason"] for h in picks)


def test_synthetic_file_and_chunking_respect_budget():
    files = [synthetic_file(f"m{i}.py", "x = 1\n" * 200) for i in range(6)]
    hunk = files[0]["patch"].splitlines()[0]
    assert hunk == "@@ -0,0 +1,200 @@"
    chunks = chunk_files(files, budget_tokens=800, max_chunks=10)
    assert len(chunks) > 1
    assert sum(len(c) for c in chunks) == 6
    # an oversized single file is trimmed rather than dropped
    big = [synthetic_file("big.py", "y = 2\n" * 5000)]
    trimmed = chunk_files(big, budget_tokens=300, max_chunks=10)
    assert trimmed[0][0].get("trimmed") is True
    body = trimmed[0][0]["patch"].splitlines()
    assert "NOT a syntax error" in body[-1]  # explicit marker, never a mid-line cut
    assert all(line == "+y = 2" for line in body[1:-1])  # whole lines only
    assert body[0] == f"@@ -0,0 +1,{len(body) - 1} @@"  # header matches what is sent
    assert chunk_files(files, budget_tokens=800, max_chunks=1) == chunks[:1]


# ---- API ----------------------------------------------------------------------------------


def test_hotspots_endpoint(client):
    repo_id = _ready_repo(client)
    res = client.get(f"/api/repos/{repo_id}/hotspots", headers=auth())
    assert res.status_code == 200, res.text
    body = res.json()
    assert body["max_files"] >= 1
    paths = [h["path"] for h in body["items"]]
    assert "app/api/coupons.py" in paths


def test_auto_repo_review_creates_draft_without_pr(client, llm, github):
    repo_id = _ready_repo(client)
    llm.responses.append(GOOD_REVIEW)
    res = client.post(f"/api/repos/{repo_id}/review", headers=auth(), json={"mode": "auto"})
    assert res.status_code == 202, res.text
    job = res.json()
    assert job["status"] == "done", job
    review_id = job["result"]["review_id"]

    rv = client.get(f"/api/pr/{review_id}", headers=auth()).json()
    assert rv["target_kind"] == "repo" and rv["pr_number"] is None
    assert rv["scope"]["mode"] == "auto" and rv["scope"]["paths"]
    assert rv["pr_title"].startswith("Repository hotspots")
    assert rv["status"] == "draft"
    assert len(rv["findings"]) == 2
    # the model saw whole files rendered as added hunks, never executed anything
    prompt = llm.calls[0][-1]["content"]
    assert "@@ -0,0 +1," in prompt
    assert github.comments == []  # draft never writes to GitHub


def test_repo_review_post_is_refused_even_after_approval(client, llm, github):
    repo_id = _ready_repo(client)
    llm.responses.append(GOOD_REVIEW)
    review_id = client.post(
        f"/api/repos/{repo_id}/review", headers=auth(), json={"mode": "auto"}
    ).json()["result"]["review_id"]
    assert client.post(f"/api/pr/{review_id}/approve", headers=auth()).status_code == 200
    res = client.post(f"/api/pr/{review_id}/post", headers=auth())
    assert res.status_code == 409
    assert error_code(res) == "conflict"
    assert github.comments == []


def test_changes_mode_uses_compare_of_recent_commits(client, llm, github):
    repo_id = _ready_repo(client)
    llm.responses.append(GOOD_REVIEW)
    res = client.post(
        f"/api/repos/{repo_id}/review", headers=auth(), json={"mode": "changes", "commits": 3}
    )
    assert res.status_code == 202 and res.json()["status"] == "done", res.text
    rv = client.get(f"/api/pr/{res.json()['result']['review_id']}", headers=auth()).json()
    assert rv["scope"]["mode"] == "changes"
    assert rv["pr_title"].startswith("Last 3 commits on")
    assert rv["head_sha"] == "c3"
    assert rv["scope"]["base_sha"] == "c0" and rv["scope"]["head_sha"] == "c3"
    files = client.get(f"/api/pr/{rv['id']}/files", headers=auth()).json()
    assert files["source"] == "compare" and files["ref"] == "c3"
    assert files["items"][0]["path"] == "app/api/coupons.py"
    assert files["items"][0]["patch"] and files["items"][0]["content"]
    assert any("/compare/c0...c3" in c for c in github.calls)


def test_files_mode_reviews_chosen_paths_and_reports_skipped(client, llm):
    repo_id = _ready_repo(client)
    llm.responses.append(GOOD_REVIEW)
    res = client.post(
        f"/api/repos/{repo_id}/review",
        headers=auth(),
        json={"mode": "files", "paths": ["app/api/coupons.py", "does/not/exist.py"]},
    )
    assert res.status_code == 202 and res.json()["status"] == "done", res.text
    rv = client.get(f"/api/pr/{res.json()['result']['review_id']}", headers=auth()).json()
    assert rv["scope"]["paths"] == ["app/api/coupons.py"]
    assert rv["scope"]["skipped"] == ["does/not/exist.py"]
    files = client.get(f"/api/pr/{rv['id']}/files", headers=auth()).json()
    assert files["source"] == "files"
    assert files["items"][0]["content"] and files["items"][0]["patch"] is None
    assert files["items"][0]["html_url"].endswith("/app/api/coupons.py")


def test_repo_review_requires_analysis(client, llm):
    connect_github(client)
    repo_id = client.post("/api/repos", headers=auth(), json={"github_repo_id": 1001}).json()["id"]
    res = client.post(f"/api/repos/{repo_id}/review", headers=auth(), json={"mode": "auto"})
    assert res.status_code == 202
    assert res.json()["status"] == "failed"
    assert "analysis" in res.json()["error"]


def test_repo_review_appears_in_history_and_stats(client, llm):
    repo_id = _ready_repo(client)
    llm.responses.append(GOOD_REVIEW)
    client.post(f"/api/repos/{repo_id}/review", headers=auth(), json={"mode": "auto"})
    body = client.get("/api/pr/reviews", headers=auth()).json()
    assert body["stats"]["reviews"] == 1
    assert body["items"][0]["target_kind"] == "repo"
