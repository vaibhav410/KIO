"""OAuth "Connect" flows for Slack and Vercel (ADR-0015).

Every provider call goes to an in-process fake that answers in the provider's documented
shapes, so these tests pin KIO's side of the contract without touching the network.
"""

from __future__ import annotations

import json
from collections.abc import Iterator
from typing import Any
from urllib.parse import parse_qs, urlsplit

import httpx
import pytest
from fastapi.testclient import TestClient

from app.ai.provider import FakeProvider
from app.core.config import Settings
from app.db import Database
from app.main import create_app
from app.models import Connection
from app.services.connector_oauth import SlackOAuth, VercelOAuth
from app.services.connectors.slack import SlackConnector
from app.services.connectors.vercel import VercelConnector
from app.services.jobs import InlineJobRunner
from tests.conftest import FakeGitHub, FakeVerifier, auth, error_code

SLACK_TOKEN = "xoxb-oauth-issued-token-111"
VERCEL_TOKEN = "vercel-oauth-issued-token-222"
SHA = "1737608fab0c1d2e3f40516273849506a7b8c9d0"


# --------------------------------------------------------------------------- fakes
class FakeSlack:
    def __init__(self) -> None:
        self.calls: list[tuple[str, str, dict[str, Any]]] = []
        self.exchange_ok = True
        self.api_error: str | None = None

    def handler(self, request: httpx.Request) -> httpx.Response:
        path = request.url.path
        if request.method == "GET":
            body: dict[str, Any] = dict(request.url.params)
        elif request.headers.get("content-type", "").startswith("application/x-www-form"):
            body = {k: v[0] for k, v in parse_qs(request.content.decode()).items()}
        else:
            body = json.loads(request.content or b"{}")
        self.calls.append((request.method, path, body))

        if path == "/api/oauth.v2.access":
            if not self.exchange_ok or body.get("code") != "good-code":
                return httpx.Response(200, json={"ok": False, "error": "invalid_code"})
            return httpx.Response(
                200,
                json={
                    "ok": True,
                    "access_token": SLACK_TOKEN,
                    "token_type": "bot",
                    "scope": "chat:write,chat:write.public,channels:read",
                    "bot_user_id": "U0BOT",
                    "app_id": "A0APP",
                    "team": {"id": "T0KIO", "name": "KIO"},
                },
            )
        if self.api_error:
            return httpx.Response(200, json={"ok": False, "error": self.api_error})
        if path == "/api/auth.test":
            return httpx.Response(200, json={"ok": True, "team": "KIO", "user": "kio"})
        if path == "/api/conversations.list":
            if not body.get("cursor"):
                return httpx.Response(
                    200,
                    json={
                        "ok": True,
                        "channels": [{"id": "C002", "name": "random", "is_member": False}],
                        "response_metadata": {"next_cursor": "page2"},
                    },
                )
            return httpx.Response(
                200,
                json={
                    "ok": True,
                    "channels": [{"id": "C001", "name": "kio-reports", "is_member": True}],
                    "response_metadata": {"next_cursor": ""},
                },
            )
        if path in ("/api/chat.postMessage", "/api/auth.revoke"):
            return httpx.Response(200, json={"ok": True})
        return httpx.Response(404, json={"ok": False, "error": "unknown_method"})


class FakeVercel:
    def __init__(self) -> None:
        self.calls: list[tuple[str, str, dict[str, str]]] = []
        self.status = 200
        # Paths the integration's scopes do not cover, answered with 403 like Vercel does.
        self.forbidden: set[str] = set()

    def handler(self, request: httpx.Request) -> httpx.Response:
        path = request.url.path
        params = dict(request.url.params)
        if request.method == "POST":
            params.update({k: v[0] for k, v in parse_qs(request.content.decode()).items()})
        self.calls.append((request.method, path, params))

        if path == "/v2/oauth/access_token":
            if params.get("code") != "good-code":
                return httpx.Response(400, json={"error": "invalid_grant"})
            return httpx.Response(
                200,
                json={
                    "token_type": "Bearer",
                    "access_token": VERCEL_TOKEN,
                    "installation_id": "icfg_KIO",
                    "user_id": "user_1",
                    "team_id": "team_1",
                },
            )
        if self.status != 200:
            return httpx.Response(self.status, json={"error": {"code": "forbidden"}})
        if path in self.forbidden:
            return httpx.Response(403, json={"error": {"code": "forbidden"}})
        if path == "/v2/teams/team_1":
            return httpx.Response(200, json={"id": "team_1", "name": "Vaibhav's team"})
        if path == "/v9/projects":
            return httpx.Response(
                200,
                json={
                    "projects": [
                        {"id": "prj_kio", "name": "kio", "framework": "nextjs"},
                        {"id": "prj_other", "name": "other", "framework": None},
                    ]
                },
            )
        if path == "/v7/deployments":
            base = 1_790_000_000_000
            deployments = [
                {
                    "uid": "dpl_prod",
                    "name": "kio",
                    "url": "kio-prod.vercel.app",
                    "state": "READY",
                    "target": "production",
                    "created": base,
                    "ready": base + 60_000,
                    "inspectorUrl": "https://vercel.com/x/dpl_prod",
                    "meta": {"githubCommitSha": SHA, "githubCommitRef": "main"},
                },
                {
                    # Vercel's filter is not trusted: a near miss must never become a claim.
                    "uid": "dpl_near",
                    "name": "kio",
                    "url": "kio-near.vercel.app",
                    "state": "READY",
                    "target": None,
                    "created": base - 1000,
                    "ready": base,
                    "inspectorUrl": "https://vercel.com/x/dpl_near",
                    "meta": {"githubCommitSha": SHA[:-1] + "f", "githubCommitRef": "feat"},
                },
            ]
            if params.get("target") == "production":
                deployments = [deployments[0]]
            if params.get("limit") == "1":
                deployments = deployments[:1]
            return httpx.Response(200, json={"deployments": deployments})
        if request.method == "DELETE" and path == "/v1/integrations/configuration/icfg_KIO":
            return httpx.Response(204)
        return httpx.Response(404, json={})


# --------------------------------------------------------------------------- app
@pytest.fixture
def oauth_settings(settings: Settings) -> Settings:
    return settings.model_copy(
        update={
            "slack_client_id": "slack-client",
            "slack_client_secret": "slack-secret-value",
            "slack_redirect_uri": "https://api.kio.test/api/connections/slack/callback",
            "vercel_client_id": "oac_client",
            "vercel_client_secret": "vercel-secret-value",
            "vercel_redirect_uri": "https://api.kio.test/api/connections/vercel/callback",
            "vercel_integration_slug": "kio-test",
        }
    )


@pytest.fixture
def slack() -> FakeSlack:
    return FakeSlack()


@pytest.fixture
def vercel() -> FakeVercel:
    return FakeVercel()


@pytest.fixture
def app_client(
    oauth_settings: Settings, database: Database, slack: FakeSlack, vercel: FakeVercel
) -> Iterator[TestClient]:
    app = create_app(
        oauth_settings,
        database=database,
        token_verifier=FakeVerifier(),
        github_transport=httpx.MockTransport(FakeGitHub().handler),
        job_runner=InlineJobRunner(database),
        llm_provider=FakeProvider(),
    )
    svc = app.state.connection_service
    s_mock = httpx.MockTransport(slack.handler)
    v_mock = httpx.MockTransport(vercel.handler)
    svc.register("slack", SlackConnector(transport=s_mock))
    svc.register("vercel", VercelConnector(transport=v_mock))
    app.state.connector_oauth = {
        "slack": SlackOAuth(oauth_settings, app.state.cipher, svc, transport=s_mock),
        "vercel": VercelOAuth(oauth_settings, app.state.cipher, svc, transport=v_mock),
    }
    with TestClient(app, raise_server_exceptions=False) as c:
        yield c


def _state(client: TestClient, provider: str, user: str = "user_alice") -> str:
    res = client.get(f"/api/connections/{provider}/authorize", headers=auth(user))
    assert res.status_code == 200, res.text
    return parse_qs(urlsplit(res.json()["authorize_url"]).query)["state"][0]


def _callback(client: TestClient, provider: str, **params: str) -> httpx.Response:
    return client.get(
        f"/api/connections/{provider}/callback", params=params, follow_redirects=False
    )


def _connect_slack(client: TestClient) -> None:
    res = _callback(client, "slack", code="good-code", state=_state(client, "slack"))
    assert res.headers["location"].endswith("slack=connected"), res.headers["location"]


def _connect_vercel(client: TestClient) -> None:
    res = _callback(
        client,
        "vercel",
        code="good-code",
        state=_state(client, "vercel"),
        configurationId="icfg_KIO",
        teamId="team_1",
        next="https://vercel.com/x",
    )
    assert res.headers["location"].endswith("vercel=connected"), res.headers["location"]


def _row(database: Database, provider: str) -> Connection:
    with database.session_scope() as db:
        row = db.query(Connection).filter(Connection.provider == provider).one()
        db.expunge(row)
        return row


# --------------------------------------------------------------------------- slack
def test_slack_authorize_url_is_built_server_side(app_client: TestClient) -> None:
    res = app_client.get("/api/connections/slack/authorize", headers=auth())
    url = urlsplit(res.json()["authorize_url"])
    q = parse_qs(url.query)
    assert f"{url.scheme}://{url.netloc}{url.path}" == "https://slack.com/oauth/v2/authorize"
    assert q["client_id"] == ["slack-client"]
    assert q["scope"] == ["chat:write,chat:write.public,channels:read"]
    assert q["redirect_uri"] == ["https://api.kio.test/api/connections/slack/callback"]
    assert q["state"][0]
    assert "slack-secret-value" not in res.text  # the client secret never leaves the server


def test_slack_callback_connects_and_stores_the_token_encrypted(
    app_client: TestClient, database: Database, slack: FakeSlack
) -> None:
    _connect_slack(app_client)
    exchange = next(c for c in slack.calls if c[1] == "/api/oauth.v2.access")
    assert exchange[0] == "POST"
    assert exchange[2]["client_secret"] == "slack-secret-value"
    assert exchange[2]["redirect_uri"] == "https://api.kio.test/api/connections/slack/callback"

    row = _row(database, "slack")
    assert row.auth_method == "oauth"
    assert row.status == "pending_selection"
    assert row.external_account_name == "KIO"
    assert SLACK_TOKEN not in row.credentials_encrypted
    # nothing is posted until a channel is picked
    assert not any(c[1] == "/api/chat.postMessage" for c in slack.calls)

    listed = app_client.get("/api/connections", headers=auth())
    assert SLACK_TOKEN not in listed.text
    conn = listed.json()["connections"][0]
    assert conn["account_name"] == "KIO" and conn["status"] == "pending_selection"
    assert listed.json()["oauth_available"] == {"slack": True, "vercel": True}


def test_a_forged_state_is_refused(app_client: TestClient, database: Database) -> None:
    res = _callback(app_client, "slack", code="good-code", state="forged.signature")
    assert "slack=error" in res.headers["location"]
    assert "reason=unauthorized" in res.headers["location"]
    with database.session_scope() as db:
        assert db.query(Connection).count() == 0


def test_a_vercel_state_cannot_be_replayed_at_the_slack_callback(
    app_client: TestClient, database: Database
) -> None:
    """States are purpose-bound: one minted for Vercel is worthless anywhere else."""
    res = _callback(app_client, "slack", code="good-code", state=_state(app_client, "vercel"))
    assert "reason=unauthorized" in res.headers["location"]
    with database.session_scope() as db:
        assert db.query(Connection).count() == 0


def test_an_expired_state_is_refused(app_client: TestClient) -> None:
    flow = app_client.app.state.connector_oauth["slack"]
    import uuid

    old = flow.state_codec.create(uuid.uuid4(), now=1)  # 1970: long expired (0 is falsy)
    res = _callback(app_client, "slack", code="good-code", state=old)
    assert "reason=unauthorized" in res.headers["location"]


def test_a_rejected_code_stores_nothing(
    app_client: TestClient, database: Database, slack: FakeSlack
) -> None:
    res = _callback(app_client, "slack", code="bad-code", state=_state(app_client, "slack"))
    assert "slack=error" in res.headers["location"]
    assert "reason=validation_failed" in res.headers["location"]
    with database.session_scope() as db:
        assert db.query(Connection).count() == 0


def test_a_cancelled_authorization_says_so(app_client: TestClient) -> None:
    res = _callback(app_client, "slack", error="access_denied", state=_state(app_client, "slack"))
    assert "reason=access_denied" in res.headers["location"]


def test_channels_are_listed_across_pages_and_picked_by_id(
    app_client: TestClient, database: Database
) -> None:
    _connect_slack(app_client)
    items = app_client.get("/api/connections/slack/resources", headers=auth()).json()["items"]
    assert [(c["id"], c["name"]) for c in items] == [("C001", "#kio-reports"), ("C002", "#random")]

    picked = app_client.put("/api/connections/slack/selection", json={"id": "C001"}, headers=auth())
    assert picked.status_code == 200, picked.text
    body = picked.json()
    assert body["status"] == "active"
    assert body["selected_id"] == "C001" and body["selected_name"] == "#kio-reports"
    assert _row(database, "slack").selected_resource_id == "C001"


def test_a_channel_the_bot_cannot_see_is_refused(app_client: TestClient) -> None:
    _connect_slack(app_client)
    res = app_client.put("/api/connections/slack/selection", json={"id": "C999"}, headers=auth())
    assert res.status_code == 422
    assert error_code(res) == "validation_failed"


def test_the_test_message_goes_to_the_picked_channel_id(
    app_client: TestClient, slack: FakeSlack
) -> None:
    _connect_slack(app_client)
    early = app_client.post("/api/connections/slack/test", headers=auth())
    assert early.status_code == 422  # nothing picked yet
    app_client.put("/api/connections/slack/selection", json={"id": "C001"}, headers=auth())
    assert app_client.post("/api/connections/slack/test", headers=auth()).status_code == 204
    post = [c for c in slack.calls if c[1] == "/api/chat.postMessage"][-1]
    assert post[2]["channel"] == "C001"


def test_a_revoked_slack_token_asks_for_a_reconnect(
    app_client: TestClient, database: Database, slack: FakeSlack
) -> None:
    _connect_slack(app_client)
    app_client.put("/api/connections/slack/selection", json={"id": "C001"}, headers=auth())
    slack.api_error = "token_revoked"
    res = app_client.post("/api/connections/slack/test", headers=auth())
    assert res.status_code == 409 and error_code(res) == "reconnect_required"
    assert _row(database, "slack").status == "reauth_required"
    again = app_client.get("/api/connections/slack/resources", headers=auth())
    assert again.status_code == 409


def test_a_weekly_report_survives_a_revoked_slack(
    app_client: TestClient, database: Database, slack: FakeSlack
) -> None:
    _connect_slack(app_client)
    app_client.put("/api/connections/slack/selection", json={"id": "C001"}, headers=auth())
    slack.api_error = "token_revoked"
    job = app_client.post("/api/reports/weekly", headers=auth(), json={})
    assert job.status_code in (200, 201, 202), job.text
    assert app_client.get("/api/reports/weekly", headers=auth()).json()["items"]
    assert _row(database, "slack").status == "reauth_required"


def test_a_weekly_report_is_delivered_through_an_oauth_connection(
    app_client: TestClient, slack: FakeSlack
) -> None:
    _connect_slack(app_client)
    app_client.put("/api/connections/slack/selection", json={"id": "C001"}, headers=auth())
    slack.calls.clear()
    app_client.post("/api/reports/weekly", headers=auth(), json={})
    posts = [c for c in slack.calls if c[1] == "/api/chat.postMessage"]
    assert posts and posts[-1][2]["channel"] == "C001"
    assert "weekly report" in posts[-1][2]["text"].lower()


def test_disconnect_revokes_the_slack_install(
    app_client: TestClient, database: Database, slack: FakeSlack
) -> None:
    _connect_slack(app_client)
    assert app_client.delete("/api/connections/slack", headers=auth()).status_code == 204
    assert any(c[1] == "/api/auth.revoke" for c in slack.calls)
    with database.session_scope() as db:
        assert db.query(Connection).count() == 0


def test_disconnect_succeeds_even_if_the_revoke_fails(
    app_client: TestClient, database: Database, slack: FakeSlack
) -> None:
    _connect_slack(app_client)
    slack.api_error = "invalid_auth"  # already dead on Slack's side
    assert app_client.delete("/api/connections/slack", headers=auth()).status_code == 204
    with database.session_scope() as db:
        assert db.query(Connection).count() == 0


def test_an_unconfigured_provider_does_not_offer_a_connect(
    settings: Settings, database: Database
) -> None:
    app = create_app(
        settings,
        database=database,
        token_verifier=FakeVerifier(),
        github_transport=httpx.MockTransport(FakeGitHub().handler),
        job_runner=InlineJobRunner(database),
        llm_provider=FakeProvider(),
    )
    with TestClient(app, raise_server_exceptions=False) as c:
        assert c.get("/api/connections", headers=auth()).json()["oauth_available"] == {
            "slack": False,
            "vercel": False,
        }
        res = c.get("/api/connections/slack/authorize", headers=auth())
        assert res.status_code == 503 and error_code(res) == "dependency_unavailable"


# --------------------------------------------------------------------------- vercel
def test_vercel_authorize_url_uses_the_external_install_flow(app_client: TestClient) -> None:
    res = app_client.get("/api/connections/vercel/authorize", headers=auth())
    url = urlsplit(res.json()["authorize_url"])
    assert (
        f"{url.scheme}://{url.netloc}{url.path}" == "https://vercel.com/integrations/kio-test/new"
    )
    assert parse_qs(url.query)["state"][0]
    assert "vercel-secret-value" not in res.text


def test_vercel_callback_connects_with_team_and_configuration(
    app_client: TestClient, database: Database, vercel: FakeVercel
) -> None:
    _connect_vercel(app_client)
    exchange = next(c for c in vercel.calls if c[1] == "/v2/oauth/access_token")
    assert exchange[0] == "POST"
    assert exchange[2]["client_secret"] == "vercel-secret-value"
    row = _row(database, "vercel")
    assert row.auth_method == "oauth" and row.status == "pending_selection"
    assert row.external_account_id == "team_1"
    assert row.external_account_name == "Vaibhav's team"
    assert VERCEL_TOKEN not in row.credentials_encrypted
    assert VERCEL_TOKEN not in app_client.get("/api/connections", headers=auth()).text


def test_vercel_rejected_code_stores_nothing(app_client: TestClient, database: Database) -> None:
    res = _callback(app_client, "vercel", code="stale", state=_state(app_client, "vercel"))
    assert "vercel=error" in res.headers["location"]
    with database.session_scope() as db:
        assert db.query(Connection).count() == 0


def test_projects_are_listed_for_the_installed_team(
    app_client: TestClient, vercel: FakeVercel
) -> None:
    _connect_vercel(app_client)
    items = app_client.get("/api/connections/vercel/resources", headers=auth()).json()["items"]
    assert [p["name"] for p in items] == ["kio", "other"]
    call = next(c for c in vercel.calls if c[1] == "/v9/projects")
    assert call[2]["teamId"] == "team_1"  # a team install must name its team


def test_project_selection_and_status(app_client: TestClient) -> None:
    _connect_vercel(app_client)
    picked = app_client.put(
        "/api/connections/vercel/selection", json={"id": "prj_kio"}, headers=auth()
    )
    assert picked.json()["selected_id"] == "prj_kio" and picked.json()["status"] == "active"
    status = app_client.get("/api/connections/vercel/status", headers=auth())
    assert status.status_code == 200, status.text
    body = status.json()
    assert body["project_name"] == "kio"
    assert body["production"]["state"] == "READY"
    assert body["production"]["url"] == "https://kio-prod.vercel.app"
    assert VERCEL_TOKEN not in status.text


def test_a_deployment_is_claimed_for_a_commit_only_on_an_exact_sha(
    app_client: TestClient,
) -> None:
    _connect_vercel(app_client)
    app_client.put("/api/connections/vercel/selection", json={"id": "prj_kio"}, headers=auth())
    hit = app_client.get(f"/api/connections/vercel/deployment?sha={SHA}", headers=auth()).json()
    assert hit["connected"] is True
    assert hit["deployment"]["commit_sha"] == SHA
    assert hit["deployment"]["environment"] == "production"
    other = "a" * 40
    miss = app_client.get(f"/api/connections/vercel/deployment?sha={other}", headers=auth()).json()
    assert miss == {"connected": True, "deployment": None}


def test_the_deployment_lookup_is_quiet_when_vercel_is_not_connected(
    app_client: TestClient,
) -> None:
    res = app_client.get(f"/api/connections/vercel/deployment?sha={SHA}", headers=auth())
    assert res.status_code == 200
    assert res.json() == {"connected": False, "deployment": None}


def test_expired_vercel_access_asks_for_a_reconnect(
    app_client: TestClient, database: Database, vercel: FakeVercel
) -> None:
    _connect_vercel(app_client)
    app_client.put("/api/connections/vercel/selection", json={"id": "prj_kio"}, headers=auth())
    vercel.status = 403
    res = app_client.get("/api/connections/vercel/status", headers=auth())
    assert res.status_code == 409 and error_code(res) == "reconnect_required"
    assert _row(database, "vercel").status == "reauth_required"


def test_disconnect_uninstalls_kio_from_vercel(
    app_client: TestClient, database: Database, vercel: FakeVercel
) -> None:
    _connect_vercel(app_client)
    assert app_client.delete("/api/connections/vercel", headers=auth()).status_code == 204
    delete = [c for c in vercel.calls if c[0] == "DELETE"]
    assert delete and delete[0][1] == "/v1/integrations/configuration/icfg_KIO"
    assert delete[0][2]["teamId"] == "team_1"
    with database.session_scope() as db:
        assert db.query(Connection).count() == 0


def test_vercel_is_read_only_against_customer_resources(
    app_client: TestClient, vercel: FakeVercel
) -> None:
    """ADR-0014/15: every call against the customer's account is a GET. The only non-GET
    calls allowed are the code exchange and removing KIO's own installation."""
    _connect_vercel(app_client)
    app_client.get("/api/connections/vercel/resources", headers=auth())
    app_client.put("/api/connections/vercel/selection", json={"id": "prj_kio"}, headers=auth())
    app_client.get("/api/connections/vercel/status", headers=auth())
    app_client.get(f"/api/connections/vercel/deployment?sha={SHA}", headers=auth())
    app_client.post("/api/reports/weekly", headers=auth(), json={})
    app_client.delete("/api/connections/vercel", headers=auth())
    writes = [(m, p) for m, p, _ in vercel.calls if m != "GET"]
    assert writes == [
        ("POST", "/v2/oauth/access_token"),
        ("DELETE", "/v1/integrations/configuration/icfg_KIO"),
    ]


def test_one_user_cannot_touch_anothers_oauth_connection(app_client: TestClient) -> None:
    _connect_slack(app_client)
    other = auth("user_mallory")
    assert app_client.get("/api/connections", headers=other).json()["connections"] == []
    assert app_client.get("/api/connections/slack/resources", headers=other).status_code == 422
    assert app_client.delete("/api/connections/slack", headers=other).status_code == 404


# --------------------------------------------------------------------------- deployment
def test_production_refuses_a_connector_redirect_on_localhost(settings: Settings) -> None:
    """Redirect URIs come from the environment; a laptop URL must never ship to production."""
    from app.main import _verify_production_config

    prod = settings.model_copy(
        update={
            "app_env": "production",
            "database_url": "postgresql+psycopg://u:p@db.example/kio",
            "frontend_url": "https://kio.example",
            "github_redirect_uri": "https://api.kio.example/api/auth/github/callback",
            "slack_redirect_uri": "http://localhost:8000/api/connections/slack/callback",
        }
    )
    with pytest.raises(RuntimeError, match="SLACK_REDIRECT_URI"):
        _verify_production_config(prod)
    # unset is fine: the Connect button is simply not offered
    _verify_production_config(prod.model_copy(update={"slack_redirect_uri": ""}))


# --------------------------------------------------------------------------- found in prod
def test_a_pasted_newline_is_stripped_from_the_redirect_uri(settings: Settings) -> None:
    """Production: SLACK_REDIRECT_URI carried a trailing newline from a paste, so Slack
    compared `.../callback\n` against the registered URL and refused every install."""
    s = Settings(
        _env_file=None,
        app_env="test",
        slack_redirect_uri="https://api.kio.test/api/connections/slack/callback\n",
        slack_client_id="  id-with-spaces \n",
        vercel_integration_slug="kio-review\n",
    )
    assert s.slack_redirect_uri == "https://api.kio.test/api/connections/slack/callback"
    assert s.slack_client_id == "id-with-spaces"
    assert s.vercel_integration_slug == "kio-review"


def test_vercel_connects_without_the_optional_teams_scope(
    app_client: TestClient, database: Database, vercel: FakeVercel
) -> None:
    """The account name is cosmetic. An integration without Teams: Read still connects."""
    vercel.forbidden = {"/v2/teams/team_1", "/v2/user"}
    _connect_vercel(app_client)
    row = _row(database, "vercel")
    assert row.status == "pending_selection"
    assert row.external_account_name == "Vercel team"


def test_vercel_without_projects_read_fails_with_the_reason(
    app_client: TestClient, database: Database, vercel: FakeVercel
) -> None:
    vercel.forbidden = {"/v9/projects"}
    res = _callback(
        app_client,
        "vercel",
        code="good-code",
        state=_state(app_client, "vercel"),
        configurationId="icfg_KIO",
        teamId="team_1",
    )
    assert "vercel=error" in res.headers["location"]
    assert "reason=validation_failed" in res.headers["location"]
    with database.session_scope() as db:
        assert db.query(Connection).count() == 0
