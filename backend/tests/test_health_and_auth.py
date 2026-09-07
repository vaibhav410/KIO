"""/healthz (NFR-13 honest degraded state) and Clerk-gated identity (FR-A1)."""

from __future__ import annotations

import pytest
from cryptography.fernet import Fernet
from fastapi.testclient import TestClient

from app.core.config import Settings
from app.db import Database
from app.main import create_app
from tests.conftest import auth, error_code


def test_healthz_ok(client: TestClient) -> None:
    res = client.get("/healthz")
    assert res.status_code == 200
    body = res.json()
    assert body["status"] == "ok"
    assert body["checks"]["database"] == "ok"
    assert body["checks"]["redis"] == "absent"
    assert body["checks"]["clerk"] == "configured"
    assert body["checks"]["github_oauth"] == "configured"
    assert "X-Request-Id" in res.headers


def test_healthz_reports_degraded_when_db_down(
    client: TestClient, database: Database, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(database, "ping", lambda: False)
    res = client.get("/healthz")
    assert res.status_code == 503
    assert res.json()["status"] == "degraded"
    assert res.json()["checks"]["database"] == "fail"


def test_me_requires_bearer(client: TestClient) -> None:
    res = client.get("/api/me")
    assert res.status_code == 401
    assert error_code(res) == "unauthorized"

    res = client.get("/api/me", headers={"Authorization": "Bearer nope"})
    assert res.status_code == 401


def test_me_upserts_user_from_clerk_claims(client: TestClient) -> None:
    first = client.get("/api/me", headers=auth("user_alice")).json()
    second = client.get("/api/me", headers=auth("user_alice")).json()
    other = client.get("/api/me", headers=auth("user_bob")).json()

    assert first["user"]["clerk_user_id"] == "user_alice"
    assert first["user"]["id"] == second["user"]["id"]
    assert first["github"] is None
    assert other["user"]["id"] != first["user"]["id"]


def test_validation_errors_use_envelope(client: TestClient) -> None:
    res = client.post("/api/repos", headers=auth(), json={"github_repo_id": -1})
    assert res.status_code == 422
    assert error_code(res) == "validation_failed"


def test_openapi_exposes_srs_surface(client: TestClient) -> None:
    paths = client.get("/openapi.json").json()["paths"]
    for expected in (
        "/healthz",
        "/api/me",
        "/api/auth/github",
        "/api/repos",
        "/api/repos/available",
    ):
        assert expected in paths


def test_allowed_origins_names_each_origin_and_never_wildcards() -> None:
    """LAN testing adds an origin; it must stay an explicit list, never '*'."""
    from app.core.config import Settings

    default = Settings(_env_file=None)
    assert default.allowed_origins == ["http://localhost:3000"]

    lan = Settings(
        _env_file=None,
        frontend_url="http://localhost:3000/",
        cors_extra_origins="http://192.168.1.2:3000/, , http://localhost:3000",
    )
    # trailing slashes normalised, blanks dropped, duplicates collapsed, order preserved
    assert lan.allowed_origins == ["http://localhost:3000", "http://192.168.1.2:3000"]
    assert "*" not in lan.allowed_origins


def test_redis_failure_is_reported_but_does_not_fail_the_platform_health_check(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A 503 tells Render to restart the service. Redis is optional here - the scheduler uses
    it for locking - so losing it must show as degraded without triggering a restart loop."""
    monkeypatch.setattr("app.api.health._check_redis", lambda _url: "fail")
    res = client.get("/healthz?fresh=1")
    assert res.status_code == 200, "an optional dependency must not fail the health check"
    body = res.json()
    assert body["status"] == "degraded"
    assert body["checks"]["redis"] == "fail"


def test_database_failure_still_fails_the_health_check(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(client.app.state.db, "ping", lambda: False)
    res = client.get("/healthz?fresh=1")
    assert res.status_code == 503
    assert res.json()["status"] == "degraded"


def test_production_refuses_to_boot_on_a_development_configuration() -> None:
    """These fail silently rather than loudly: SQLite on Render's ephemeral disk loses every
    row on restart, and a localhost frontend URL blocks the real site at CORS and sends the
    OAuth callback nowhere. Failing the deploy is cheaper than finding out in production."""
    from app.main import _verify_production_config

    prod = dict(
        app_env="production",
        clerk_issuer="https://x.clerk.accounts.dev",
        token_encryption_key=Fernet.generate_key().decode(),
        database_url="postgresql+psycopg://u:p@host/db",
        frontend_url="https://kio.vercel.app",
        github_redirect_uri="https://kio-api.onrender.com/api/auth/github/callback",
    )
    _verify_production_config(Settings(_env_file=None, **prod))  # a good config boots

    for bad, needle in (
        ({"database_url": ""}, "SQLite"),
        ({"frontend_url": "http://localhost:3000"}, "FRONTEND_URL"),
        ({"github_redirect_uri": "http://localhost:8000/cb"}, "GITHUB_REDIRECT_URI"),
    ):
        with pytest.raises(RuntimeError) as exc:
            _verify_production_config(Settings(_env_file=None, **{**prod, **bad}))
        assert needle in str(exc.value)


def test_development_is_left_alone_by_the_production_guard() -> None:
    """The guard must never fire locally, where SQLite and localhost are correct."""
    app = create_app(Settings(_env_file=None), database=Database(Settings(_env_file=None)))
    assert app is not None
