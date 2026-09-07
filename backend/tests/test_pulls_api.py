"""PR inbox / detail / connect-by-name (FR-C1 picker widened to the whole GitHub account)."""

from __future__ import annotations

from tests.conftest import auth, connect_github, error_code


def _connect_repo(client, github_repo_id: int = 1001) -> str:
    res = client.post("/api/repos", headers=auth(), json={"github_repo_id": github_repo_id})
    assert res.status_code == 201, res.text
    return res.json()["id"]


def test_inbox_merges_connected_and_github_wide(client, github):
    connect_github(client)
    repo_id = _connect_repo(client)
    res = client.get("/api/pulls", headers=auth())
    assert res.status_code == 200, res.text
    body = res.json()
    assert body["connected_repos"] == 1
    assert body["github_search_error"] is None
    by_key = {(i["repo_full_name"], i["number"]): i for i in body["items"]}
    # connected repo PRs come from /pulls and carry the repo id
    assert by_key[("octocat/hello-world", 7)]["connected"] is True
    assert by_key[("octocat/hello-world", 7)]["repo_id"] == repo_id
    assert by_key[("octocat/hello-world", 7)]["source"] == "connected"
    # PR from a repo that is NOT connected shows up via search, flagged for connect
    other = by_key[("octocat/spoon-knife", 3)]
    assert other["connected"] is False and other["repo_id"] is None
    assert other["source"] == "github"
    # de-duplicated: #7 appears once even though search also returns it
    assert sum(1 for k in by_key if k == ("octocat/hello-world", 7)) == 1
    # open-only by default: merged #5 is absent
    assert ("octocat/hello-world", 5) not in by_key


def test_inbox_state_all_includes_merged(client):
    connect_github(client)
    _connect_repo(client)
    res = client.get("/api/pulls?state=all&scope=connected", headers=auth())
    assert res.status_code == 200
    items = {i["number"]: i for i in res.json()["items"]}
    assert items[5]["state"] == "closed" and items[5]["merged"] is True
    assert items[7]["state"] == "open" and items[7]["merged"] is False


def test_inbox_survives_search_failure(client, github):
    connect_github(client)
    _connect_repo(client)
    github.search_fail = True
    res = client.get("/api/pulls", headers=auth())
    assert res.status_code == 200
    body = res.json()
    assert body["github_search_error"]
    assert any(i["number"] == 7 for i in body["items"])  # connected PRs still listed


def test_inbox_requires_github_connection(client):
    res = client.get("/api/pulls", headers=auth())
    assert res.status_code == 409
    assert error_code(res) == "github_not_connected"


def test_connect_by_name_then_pr_detail(client):
    connect_github(client)
    res = client.post(
        "/api/pulls/connect", headers=auth(), json={"full_name": "octocat/spoon-knife"}
    )
    assert res.status_code == 201, res.text
    repo_id = res.json()["id"]
    assert res.json()["full_name"] == "octocat/spoon-knife"
    # idempotent
    again = client.post(
        "/api/pulls/connect", headers=auth(), json={"full_name": "octocat/spoon-knife"}
    )
    assert again.status_code == 201 and again.json()["id"] == repo_id

    det = client.get(f"/api/pulls/{repo_id}/7", headers=auth())
    assert det.status_code == 200, det.text
    d = det.json()
    assert d["repo_full_name"] == "octocat/spoon-knife"
    assert d["number"] == 7 and d["base_ref"] == "main"
    assert d["additions"] == 2 and d["deletions"] == 1
    paths = [f["path"] for f in d["files"]]
    assert "app/api/coupons.py" in paths
    assert d["latest_review_id"] is None


def test_connect_by_name_validation(client):
    connect_github(client)
    res = client.post("/api/pulls/connect", headers=auth(), json={"full_name": "not-a-repo"})
    assert res.status_code == 422


def test_pr_detail_unknown_pr_is_404(client):
    connect_github(client)
    repo_id = _connect_repo(client)
    res = client.get(f"/api/pulls/{repo_id}/404", headers=auth())
    assert res.status_code == 404


def test_pr_detail_is_private_to_owner(client):
    connect_github(client)
    repo_id = _connect_repo(client)
    res = client.get(f"/api/pulls/{repo_id}/7", headers=auth("user:other"))
    assert res.status_code == 404
