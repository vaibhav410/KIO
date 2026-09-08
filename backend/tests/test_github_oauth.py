"""GitHub repository connection via OAuth (FR-A2 encryption, signed state, audit trail)."""

from __future__ import annotations

import logging
import time

import httpx
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select

from app.core.crypto import TokenCipher
from app.core.logging import JsonFormatter
from app.db import Database
from app.models import AuditLog, GitHubConnection
from app.services.github_oauth import OAuthStateCodec
from tests.conftest import RAW_TOKEN, FakeGitHub, auth, connect_github, error_code


def test_start_returns_signed_authorize_url(client: TestClient) -> None:
    res = client.get("/api/auth/github", headers=auth())
    assert res.status_code == 200
    url = httpx.URL(res.json()["authorize_url"])
    assert str(url).startswith("https://github.test/login/oauth/authorize")
    assert url.params["client_id"] == "cid-123"
    assert url.params["scope"] == "repo read:user read:org"
    assert "." in url.params["state"]


def test_start_requires_auth(client: TestClient) -> None:
    assert client.get("/api/auth/github").status_code == 401


def test_full_connect_flow_stores_encrypted_token(
    client: TestClient, database: Database, github: FakeGitHub, caplog: pytest.LogCaptureFixture
) -> None:
    caplog.set_level(logging.DEBUG)
    connect_github(client)

    with database.engine.connect() as conn:
        row = conn.execute(select(GitHubConnection.__table__)).mappings().one()
    assert row["github_login"] == "octocat"
    assert row["github_user_id"] == 4242
    assert RAW_TOKEN not in row["token_encrypted"]  # FR-A2: ciphertext only
    cipher: TokenCipher = client.app.state.cipher
    assert cipher.decrypt(row["token_encrypted"]) == RAW_TOKEN

    # The token appears nowhere in log output, even after formatting.
    formatter = JsonFormatter()
    for record in caplog.records:
        assert RAW_TOKEN not in formatter.format(record)

    me = client.get("/api/me", headers=auth()).json()
    assert me["github"]["login"] == "octocat"
    assert set(me["github"]["scopes"]) == {"repo", "read:user"}
    assert "token" not in str(me)

    with database.engine.connect() as conn:
        actions = [r.action for r in conn.execute(select(AuditLog.__table__))]
    assert "github.connected" in actions


def test_reconnect_updates_existing_connection(client: TestClient, database: Database) -> None:
    connect_github(client)
    connect_github(client)
    with database.engine.connect() as conn:
        rows = conn.execute(select(GitHubConnection.__table__)).all()
    assert len(rows) == 1


def test_callback_rejects_tampered_or_expired_state(client: TestClient) -> None:
    start = client.get("/api/auth/github", headers=auth()).json()["authorize_url"]
    state = httpx.URL(start).params["state"]

    tampered = state[:-4] + "0000"
    res = client.get(
        "/api/auth/github/callback",
        params={"code": "good-code", "state": tampered},
        follow_redirects=False,
    )
    assert res.status_code == 307
    assert "github=error" in res.headers["location"]
    assert "reason=unauthorized" in res.headers["location"]

    codec: OAuthStateCodec = client.app.state.github_oauth.state_codec
    with pytest.raises(Exception, match="expired"):
        codec.parse(state, now=time.time() + 10_000)


def test_callback_handles_github_denial_and_bad_code(client: TestClient) -> None:
    res = client.get(
        "/api/auth/github/callback", params={"error": "access_denied"}, follow_redirects=False
    )
    assert "reason=access_denied" in res.headers["location"]

    state = httpx.URL(
        client.get("/api/auth/github", headers=auth()).json()["authorize_url"]
    ).params["state"]
    res = client.get(
        "/api/auth/github/callback",
        params={"code": "bad-code", "state": state},
        follow_redirects=False,
    )
    assert "github=error" in res.headers["location"]
    assert client.get("/api/me", headers=auth()).json()["github"] is None


def test_disconnect_removes_connection_and_audits(client: TestClient, database: Database) -> None:
    connect_github(client)
    assert client.delete("/api/auth/github", headers=auth()).status_code == 204
    assert client.get("/api/me", headers=auth()).json()["github"] is None
    with database.engine.connect() as conn:
        actions = [r.action for r in conn.execute(select(AuditLog.__table__))]
    assert actions[-1] == "github.disconnected"
    # idempotent
    assert client.delete("/api/auth/github", headers=auth()).status_code == 204


def test_connect_started_from_a_lan_origin_returns_there(client: TestClient) -> None:
    """A phone on the LAN must finish the flow on the LAN, not on localhost - otherwise the
    callback sends the phone's browser to itself and the connection appears to hang."""
    lan = "http://192.168.1.2:3000"
    client.app.state.settings.cors_extra_origins = lan
    # the operator registered the LAN callback with GitHub, so the flow can complete here
    client.app.state.settings.github_redirect_uri = (
        "http://192.168.1.2:8000/api/auth/github/callback"
    )

    start = client.get("/api/auth/github", headers={**auth(), "Origin": lan})
    state = httpx.URL(start.json()["authorize_url"]).params["state"]
    codec: OAuthStateCodec = client.app.state.github_oauth.state_codec
    assert codec.return_to(state) == lan

    res = client.get(
        "/api/auth/github/callback",
        params={"code": "good-code", "state": state},
        follow_redirects=False,
    )
    assert res.status_code in (302, 307)
    assert res.headers["location"].startswith(f"{lan}/settings/integrations")


def test_an_unknown_origin_is_ignored_so_the_callback_cannot_be_redirected_away(
    client: TestClient,
) -> None:
    start = client.get("/api/auth/github", headers={**auth(), "Origin": "http://localhost:9999"})
    state = httpx.URL(start.json()["authorize_url"]).params["state"]
    codec: OAuthStateCodec = client.app.state.github_oauth.state_codec
    assert codec.return_to(state) is None  # never recorded, so never honoured

    res = client.get(
        "/api/auth/github/callback",
        params={"code": "good-code", "state": state},
        follow_redirects=False,
    )
    assert res.headers["location"].startswith("http://localhost:3000/settings/integrations")


def test_a_failed_callback_still_lands_on_the_origin_that_started_it(client: TestClient) -> None:
    lan = "http://192.168.1.2:3000"
    client.app.state.settings.cors_extra_origins = lan
    client.app.state.settings.github_redirect_uri = (
        "http://192.168.1.2:8000/api/auth/github/callback"
    )
    start = client.get("/api/auth/github", headers={**auth(), "Origin": lan})
    state = httpx.URL(start.json()["authorize_url"]).params["state"]

    res = client.get(
        "/api/auth/github/callback",
        params={"state": state, "error": "access_denied"},
        follow_redirects=False,
    )
    assert res.headers["location"].startswith(f"{lan}/settings/integrations?github=error")
    assert "access_denied" in res.headers["location"]


def test_a_split_deployment_can_connect_github(client: TestClient) -> None:
    """The production shape: frontend on one domain, backend on another. These hosts always
    differ, and the flow works - GitHub sends the browser to the registered callback whatever
    origin it started from. An earlier guard compared the two hosts and refused, which broke
    every real deployment."""
    client.app.state.settings.github_redirect_uri = (
        "https://kio-backend-58ho.onrender.com/api/auth/github/callback"
    )
    client.app.state.settings.cors_extra_origins = "https://kio-six.vercel.app"

    res = client.get("/api/auth/github", headers={**auth(), "Origin": "https://kio-six.vercel.app"})
    assert res.status_code == 200, res.text
    assert "authorize" in res.json()["authorize_url"]


def test_connect_from_a_host_the_callback_cannot_reach_is_refused_with_guidance(
    client: TestClient,
) -> None:
    """A phone on the LAN cannot complete GitHub's callback, because an OAuth app has one
    registered callback URL. KIO should say so, not hand the user GitHub's warning page."""
    lan = "http://192.168.1.2:3000"
    client.app.state.settings.cors_extra_origins = lan

    res = client.get("/api/auth/github", headers={**auth(), "Origin": lan})
    assert res.status_code == 409
    assert error_code(res) == "conflict"
    body = res.json()["error"]
    assert "192.168.1.2" in body["message"] and "localhost" in body["message"]
    assert body["details"]["connect_from"] == "http://localhost:3000"
    assert body["details"]["callback_url"].startswith("http://localhost:8000")


def test_connect_from_the_callbacks_own_host_still_works(client: TestClient) -> None:
    res = client.get("/api/auth/github", headers={**auth(), "Origin": "http://localhost:3000"})
    assert res.status_code == 200
    assert "github.com" in res.json()["authorize_url"] or "authorize" in res.json()["authorize_url"]


def test_a_non_browser_call_without_an_origin_is_not_second_guessed(client: TestClient) -> None:
    assert client.get("/api/auth/github", headers=auth()).status_code == 200
