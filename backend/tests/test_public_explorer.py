"""Open-source explorer (FR-F1..F4): analysis, cache, mind map, contributions, export."""

from __future__ import annotations

import pytest
from fastapi.testclient import TestClient

from app.core.errors import ValidationFailed
from app.services.public_repo_service import classify_issue, parse_repo_url
from tests.conftest import FakeGitHub, error_code


@pytest.mark.parametrize(
    "value",
    [
        "https://github.com/octocat/hello-world",
        "http://github.com/octocat/hello-world/",
        "github.com/octocat/hello-world.git",
        "https://github.com/octocat/hello-world/tree/main/src",
        "https://github.com/octocat/hello-world?tab=readme",
        "octocat/hello-world",
    ],
)
def test_parse_repo_url_variants(value: str) -> None:
    assert parse_repo_url(value) == ("octocat", "hello-world")


@pytest.mark.parametrize(
    "value", ["", "not a url", "https://gitlab.com/a/b", "https://github.com/settings/profile"]
)
def test_parse_repo_url_rejects_garbage(value: str) -> None:
    with pytest.raises(ValidationFailed):
        parse_repo_url(value)


def test_analyze_builds_structure_mindmap_and_opportunities(
    client: TestClient, github: FakeGitHub
) -> None:
    res = client.post(
        "/api/public/analyze", json={"repo_url": "https://github.com/octocat/hello-world"}
    )
    assert res.status_code == 200, res.text
    body = res.json()
    assert body["cached"] is False
    assert body["repo_url"] == "https://github.com/octocat/hello-world"

    st = body["structure"]
    assert st["repo"]["stars"] == 42
    assert st["stats"]["files"] == 11
    assert st["stats"]["truncated"] is False
    assert [lang["name"] for lang in st["languages"]] == ["Python", "TypeScript", "Shell"]
    assert st["languages"][0]["percent"] == 70.0
    assert {"Node.js", "Python", "GitHub Actions"} <= set(st["frameworks"])
    assert "README.md" in st["key_files"]
    roles = {t["path"]: t["role"] for t in st["top_level"]}
    assert roles["tests"] == "tests" and roles["docs"] == "docs" and roles["backend"] == "backend"

    mm = body["mind_map"]
    ids = {n["id"] for n in mm["nodes"]}
    assert "root" in ids and "d:src" in ids and "d:src/app" in ids and "f:root" in ids
    assert all(e["source"] in ids and e["target"] in ids for e in mm["edges"])
    assert len(mm["nodes"]) <= 150

    opps = body["opportunities"]
    assert [o["number"] for o in opps] == [
        1,
        2,
        4,
        3,
    ]  # beginner, intermediate x2, advanced; PR excluded
    by_num = {o["number"]: o for o in opps}
    assert by_num[1]["difficulty"] == "beginner" and "docs" in by_num[1]["skills_tags"]
    assert by_num[3]["difficulty"] == "advanced"
    assert by_num[4]["difficulty"] == "advanced" and "security" in by_num[4]["skills_tags"]
    assert body["opportunity_summary"] == {
        "beginner": 1,
        "intermediate": 1,
        "advanced": 2,
        "total": 4,
    }
    # anonymous: no Authorization header was sent to GitHub
    assert all(h == "" for h in github.token_seen)


def test_second_call_is_served_from_cache_without_github(
    client: TestClient, github: FakeGitHub
) -> None:
    client.post("/api/public/analyze", json={"repo_url": "octocat/hello-world"})
    calls_before = len(github.calls)
    res = client.post(
        "/api/public/analyze", json={"repo_url": "https://github.com/octocat/hello-world"}
    )
    assert res.json()["cached"] is True
    assert len(github.calls) == calls_before

    forced = client.post(
        "/api/public/analyze", json={"repo_url": "octocat/hello-world", "force": True}
    )
    assert forced.json()["cached"] is False
    assert len(github.calls) > calls_before


def test_private_and_missing_repos_are_rejected(client: TestClient) -> None:
    res = client.post("/api/public/analyze", json={"repo_url": "octocat/secret"})
    assert res.status_code == 403
    assert error_code(res) == "forbidden"

    res = client.post("/api/public/analyze", json={"repo_url": "octocat/nope"})
    assert res.status_code == 404

    res = client.post("/api/public/analyze", json={"repo_url": "definitely not a repo"})
    assert res.status_code == 422
    assert error_code(res) == "validation_failed"


def test_mindmap_contributions_and_export_endpoints(client: TestClient) -> None:
    mm = client.get("/api/public/mindmap", params={"repo": "octocat/hello-world"})
    assert mm.status_code == 200
    assert mm.json()["mind_map"]["nodes"][0]["id"] == "root"

    beginners = client.get(
        "/api/public/contributions",
        params={"repo": "octocat/hello-world", "difficulty": "beginner"},
    ).json()
    assert [i["number"] for i in beginners["items"]] == [1]
    security = client.get(
        "/api/public/contributions", params={"repo": "octocat/hello-world", "skill": "security"}
    ).json()
    assert [i["number"] for i in security["items"]] == [4]
    bad = client.get(
        "/api/public/contributions",
        params={"repo": "octocat/hello-world", "difficulty": "impossible"},
    )
    assert bad.status_code == 422

    exp = client.get("/api/public/export", params={"repo": "octocat/hello-world"})
    assert exp.status_code == 200
    assert exp.headers["content-disposition"].startswith(
        'attachment; filename="kio-octocat-hello-world'
    )
    assert exp.json()["structure"]["repo"]["full_name"] == "octocat/hello-world"


def test_truncated_tree_is_flagged_not_rejected(client: TestClient, github: FakeGitHub) -> None:
    github.tree_truncated = True
    body = client.post("/api/public/analyze", json={"repo_url": "octocat/hello-world"}).json()
    assert body["structure"]["stats"]["truncated"] is True
    assert body["mind_map"]["meta"]["truncated"] is True


def test_fresh_analysis_budget_returns_429(client: TestClient) -> None:
    svc = client.app.state.public_service
    svc.budget.per_hour = 1
    assert (
        client.post(
            "/api/public/analyze", json={"repo_url": "octocat/hello-world", "force": True}
        ).status_code
        == 200
    )
    res = client.post(
        "/api/public/analyze", json={"repo_url": "octocat/hello-world", "force": True}
    )
    assert res.status_code == 429
    assert error_code(res) == "github_rate_limited"
    assert "Retry-After" in res.headers


@pytest.mark.parametrize(
    ("issue", "expected"),
    [
        (
            {"title": "Update docs", "labels": [{"name": "good first issue"}], "body": ""},
            "beginner",
        ),
        ({"title": "Fix typo in CONTRIBUTING", "labels": [], "body": "one char"}, "beginner"),
        ({"title": "Migrate storage layer to async", "labels": [], "body": ""}, "advanced"),
        (
            {"title": "Crash on start", "labels": [{"name": "bug"}], "body": "stack trace"},
            "intermediate",
        ),
        ({"title": "Perf regression", "labels": [{"name": "performance"}], "body": ""}, "advanced"),
    ],
)
def test_classify_issue_rules(issue: dict[str, object], expected: str) -> None:
    difficulty, tags, reason = classify_issue(issue, "Python")
    assert difficulty == expected
    assert "python" in tags
    assert reason
