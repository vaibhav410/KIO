"""Repository listing + connection (FR-A3) and GitHub client resilience."""

from __future__ import annotations

from fastapi.testclient import TestClient

from app.core.crypto import TokenCipher, generate_key
from app.core.resilience import BreakerState, breakers
from tests.conftest import FakeGitHub, auth, connect_github, error_code


def test_available_requires_github_connection(client: TestClient) -> None:
    res = client.get("/api/repos/available", headers=auth())
    assert res.status_code == 409
    assert error_code(res) == "github_not_connected"


def test_available_lists_repos_with_connected_flags(client: TestClient, github: FakeGitHub) -> None:
    connect_github(client)
    res = client.get("/api/repos/available", headers=auth())
    assert res.status_code == 200
    body = res.json()
    assert [r["full_name"] for r in body["items"]] == ["octocat/hello-world", "octocat/spoon-knife"]
    assert all(r["connected"] is False for r in body["items"])
    assert body["has_more"] is False

    # Token was sent as Bearer to GitHub, but only from the backend.
    assert all(h == f"Bearer {'gho_' + 'x' * 36}" for h in github.token_seen)


def test_connect_list_get_disconnect_roundtrip(client: TestClient) -> None:
    connect_github(client)
    created = client.post("/api/repos", headers=auth(), json={"github_repo_id": 1002})
    assert created.status_code == 201, created.text
    repo = created.json()
    assert repo["full_name"] == "octocat/spoon-knife"
    assert repo["private"] is True
    assert repo["analysis_status"] == "none"

    again = client.post("/api/repos", headers=auth(), json={"github_repo_id": 1002})
    assert again.status_code == 201
    assert again.json()["id"] == repo["id"]  # idempotent

    listed = client.get("/api/repos", headers=auth()).json()
    assert [r["id"] for r in listed] == [repo["id"]]

    available = client.get("/api/repos/available", headers=auth()).json()["items"]
    assert {r["full_name"]: r["connected"] for r in available} == {
        "octocat/hello-world": False,
        "octocat/spoon-knife": True,
    }

    assert client.get(f"/api/repos/{repo['id']}", headers=auth()).status_code == 200
    assert client.delete(f"/api/repos/{repo['id']}", headers=auth()).status_code == 204
    assert client.get("/api/repos", headers=auth()).json() == []
    assert client.get(f"/api/repos/{repo['id']}", headers=auth()).status_code == 404


def test_repos_are_scoped_per_user(client: TestClient) -> None:
    connect_github(client, "user_alice")
    repo = client.post(
        "/api/repos", headers=auth("user_alice"), json={"github_repo_id": 1001}
    ).json()
    assert client.get("/api/repos", headers=auth("user_bob")).json() == []
    assert client.get(f"/api/repos/{repo['id']}", headers=auth("user_bob")).status_code == 404
    assert client.delete(f"/api/repos/{repo['id']}", headers=auth("user_bob")).status_code == 404


def test_connect_unknown_repo_is_404(client: TestClient) -> None:
    connect_github(client)
    res = client.post("/api/repos", headers=auth(), json={"github_repo_id": 999999})
    assert res.status_code == 404
    assert error_code(res) == "not_found"


def test_etag_cache_serves_304_without_refetch(client: TestClient, github: FakeGitHub) -> None:
    connect_github(client)
    first = client.get("/api/repos/available", headers=auth()).json()
    second = client.get("/api/repos/available", headers=auth()).json()
    assert first["items"] == second["items"]
    assert github.calls.count("GET /user/repos") == 2  # second call answered with 304 from cache


def test_rate_limit_surfaces_429(client: TestClient, github: FakeGitHub) -> None:
    connect_github(client)
    github.rate_limited = True
    res = client.get("/api/repos/available", headers=auth())
    assert res.status_code == 429
    assert error_code(res) == "github_rate_limited"
    assert res.json()["error"]["details"]["reset_at"]


def test_revoked_token_maps_to_not_connected(client: TestClient, github: FakeGitHub) -> None:
    connect_github(client)
    github.fail_with = 401
    res = client.get("/api/repos/available", headers=auth())
    assert res.status_code == 409
    assert error_code(res) == "github_not_connected"


def test_github_outage_retries_then_degrades_and_opens_breaker(
    client: TestClient, github: FakeGitHub
) -> None:
    connect_github(client)
    github.fail_with = 502
    breaker = breakers.get("github")
    breaker.failure_threshold = 3
    calls_before = len(github.calls)

    res = client.get("/api/repos/available", headers=auth())
    assert res.status_code == 503
    assert error_code(res) == "dependency_unavailable"
    assert len(github.calls) - calls_before == 3  # retried up to policy attempts
    assert breaker.state is BreakerState.OPEN

    # While open, we fail fast without touching GitHub at all.
    res = client.get("/api/repos/available", headers=auth())
    assert res.status_code == 503
    assert "Retry-After" in res.headers
    assert len(github.calls) - calls_before == 3


def test_rotated_encryption_key_asks_to_reconnect(client: TestClient) -> None:
    connect_github(client)
    # Simulate a key rotation: the service now holds a cipher that cannot read stored rows.
    client.app.state.repo_service._cipher = TokenCipher(generate_key())
    res = client.get("/api/repos/available", headers=auth())
    assert res.status_code == 409
    assert error_code(res) == "github_not_connected"
    assert res.json()["error"]["details"]["reason"] == "encryption_key_changed"
