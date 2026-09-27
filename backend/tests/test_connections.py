"""Slack connector and the connector seam it rides on (Design §8)."""

from __future__ import annotations

import json
from typing import Any

import httpx
import pytest
from fastapi.testclient import TestClient

from app.core.crypto import TokenCipher, generate_key
from app.models import Connection, User
from app.services.connections_service import ConnectionService
from app.services.connectors.base import ConnectorError, ConnectorUnavailable, Notification
from app.services.connectors.slack import SlackConnector
from tests.conftest import auth, error_code

WEBHOOK = "https://hooks.slack.com/services/T000/B000/xxxxxxxx"
BOT_TOKEN = "xoxb-test-token-0123456789"


class FakeSlack:
    """Stands in for Slack. Records every call so tests can assert what was sent."""

    def __init__(self) -> None:
        self.calls: list[tuple[str, dict[str, Any]]] = []
        self.api_error: str | None = None
        self.status: int = 200
        self.webhook_body: str = "ok"

    def handler(self, request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content or b"{}")
        path = request.url.path
        self.calls.append((path, body))
        if path.startswith("/services/"):  # incoming webhook: plain text, not JSON
            return httpx.Response(self.status, text=self.webhook_body)
        if self.status != 200:
            return httpx.Response(self.status, json={"ok": False, "error": "server"})
        if self.api_error:
            return httpx.Response(200, json={"ok": False, "error": self.api_error})
        if path.endswith("/auth.test"):
            return httpx.Response(200, json={"ok": True, "team": "KIO", "user": "kio2"})
        return httpx.Response(200, json={"ok": True, "channel": "C123", "ts": "1.0"})


@pytest.fixture
def slack() -> FakeSlack:
    return FakeSlack()


@pytest.fixture
def connector(slack: FakeSlack) -> SlackConnector:
    return SlackConnector(transport=httpx.MockTransport(slack.handler))


# --------------------------------------------------------------------------- connector
@pytest.mark.asyncio
async def test_webhook_verify_posts_once_and_labels(
    connector: SlackConnector, slack: FakeSlack
) -> None:
    label = await connector.verify({"mode": "webhook", "webhook_url": WEBHOOK})
    assert label == "Slack webhook"
    assert len(slack.calls) == 1
    assert slack.calls[0][0].startswith("/services/")


@pytest.mark.asyncio
async def test_bot_verify_checks_auth_then_posts(
    connector: SlackConnector, slack: FakeSlack
) -> None:
    label = await connector.verify(
        {"mode": "bot", "bot_token": BOT_TOKEN, "channel": "#kio-reports"}
    )
    assert label == "KIO · #kio-reports"
    assert [c[0] for c in slack.calls] == ["/api/auth.test", "/api/chat.postMessage"]
    assert slack.calls[1][1]["channel"] == "#kio-reports"


@pytest.mark.asyncio
async def test_notify_sends_blocks_and_a_plain_text_fallback(
    connector: SlackConnector, slack: FakeSlack
) -> None:
    await connector.notify(
        {"mode": "bot", "bot_token": BOT_TOKEN, "channel": "#x"},
        Notification(title="Weekly report", text="3 findings", url="https://kio.example/reports"),
    )
    body = slack.calls[-1][1]
    # The fallback matters: it is what a phone notification and a screen reader get.
    assert "Weekly report" in body["text"] and "3 findings" in body["text"]
    assert body["blocks"][0]["type"] == "header"


@pytest.mark.asyncio
async def test_a_bad_token_is_not_retried(connector: SlackConnector, slack: FakeSlack) -> None:
    """Retrying a permanently wrong credential only burns the workspace's rate limit."""
    slack.api_error = "invalid_auth"
    with pytest.raises(ConnectorError) as exc:
        await connector.verify({"mode": "bot", "bot_token": BOT_TOKEN, "channel": "#x"})
    assert not isinstance(exc.value, ConnectorUnavailable)
    assert "token" in str(exc.value).lower()
    assert len(slack.calls) == 1


@pytest.mark.asyncio
async def test_not_in_channel_tells_the_user_what_to_do(
    connector: SlackConnector, slack: FakeSlack
) -> None:
    slack.api_error = "not_in_channel"
    with pytest.raises(ConnectorError) as exc:
        await connector.notify(
            {"mode": "bot", "bot_token": BOT_TOKEN, "channel": "#x"},
            Notification(title="t", text="t"),
        )
    assert "/invite" in str(exc.value)


@pytest.mark.asyncio
async def test_slack_being_down_is_retried_then_surfaces_as_unavailable(
    connector: SlackConnector, slack: FakeSlack
) -> None:
    slack.status = 503
    with pytest.raises(ConnectorUnavailable):
        await connector.notify(
            {"mode": "webhook", "webhook_url": WEBHOOK}, Notification(title="t", text="t")
        )
    assert len(slack.calls) > 1  # it did try again


@pytest.mark.asyncio
async def test_a_webhook_config_problem_is_permanent_even_though_slack_says_500(
    connector: SlackConnector, slack: FakeSlack
) -> None:
    """Slack answers 500 with `messages_tab_disabled` for a webhook aimed at a disabled DM tab.

    Found against the real API: it is a settings problem, so retrying it three times only
    burns the workspace's rate limit and hides the real cause from the user.
    """
    slack.webhook_body = "messages_tab_disabled"
    slack.status = 500
    with pytest.raises(ConnectorError) as exc:
        await connector.verify({"mode": "webhook", "webhook_url": WEBHOOK})
    assert not isinstance(exc.value, ConnectorUnavailable)
    assert "Messages Tab" in str(exc.value)
    assert len(slack.calls) == 1


@pytest.mark.asyncio
async def test_a_url_that_is_not_a_slack_webhook_is_refused(connector: SlackConnector) -> None:
    with pytest.raises(ConnectorError):
        await connector.verify({"mode": "webhook", "webhook_url": "https://evil.example/hook"})


# --------------------------------------------------------------------------- service
@pytest.mark.asyncio
async def test_credentials_are_encrypted_at_rest(database: Any, slack: FakeSlack) -> None:
    cipher = TokenCipher(generate_key())
    svc = ConnectionService(
        cipher, connectors={"slack": SlackConnector(transport=httpx.MockTransport(slack.handler))}
    )
    with database.session_scope() as db:
        user = User(clerk_user_id="user_alice")
        db.add(user)
        db.commit()
        db.refresh(user)
        row = await svc.connect(
            db, user, "slack", {"mode": "bot", "bot_token": BOT_TOKEN, "channel": "#kio"}
        )
        stored = db.get(Connection, row.id)
        assert stored is not None
        assert BOT_TOKEN not in stored.credentials_encrypted
        assert json.loads(cipher.decrypt(stored.credentials_encrypted))["bot_token"] == BOT_TOKEN
        assert stored.target_label == "KIO · #kio"


@pytest.mark.asyncio
async def test_a_failing_slack_is_recorded_not_raised(database: Any, slack: FakeSlack) -> None:
    """A dead Slack must never take a weekly report down with it."""
    cipher = TokenCipher(generate_key())
    svc = ConnectionService(
        cipher, connectors={"slack": SlackConnector(transport=httpx.MockTransport(slack.handler))}
    )
    with database.session_scope() as db:
        user = User(clerk_user_id="user_bob")
        db.add(user)
        db.commit()
        db.refresh(user)
        await svc.connect(db, user, "slack", {"mode": "webhook", "webhook_url": WEBHOOK})
        slack.status = 500
        delivered = await svc.notify(db, user, "slack", Notification(title="t", text="t"))
        assert delivered is False
        row = svc.get(db, user, "slack")
        assert row is not None and row.last_status == "failed"
        assert row.last_error


# --------------------------------------------------------------------------- api
def _use_fake_slack(client: TestClient, slack: FakeSlack) -> None:
    """Swap the adapter, not the service: the report service already holds a reference to it."""
    client.app.state.connection_service.register(
        "slack", SlackConnector(transport=httpx.MockTransport(slack.handler))
    )


def test_connect_list_test_and_disconnect(client: TestClient, slack: FakeSlack) -> None:
    _use_fake_slack(client, slack)

    res = client.put(
        "/api/connections/slack",
        json={"mode": "bot", "bot_token": BOT_TOKEN, "channel": "#kio-reports"},
        headers=auth(),
    )
    assert res.status_code == 200, res.text
    body = res.json()
    assert body["provider"] == "slack"
    assert body["target_label"] == "KIO · #kio-reports"
    # the response must never carry a credential back to the browser
    assert BOT_TOKEN not in res.text

    listed = client.get("/api/connections", headers=auth())
    assert [c["provider"] for c in listed.json()["connections"]] == ["slack"]

    assert client.post("/api/connections/slack/test", headers=auth()).status_code == 204
    assert client.delete("/api/connections/slack", headers=auth()).status_code == 204
    assert client.get("/api/connections", headers=auth()).json()["connections"] == []


def test_a_rejected_token_is_a_422_with_the_reason(client: TestClient, slack: FakeSlack) -> None:
    _use_fake_slack(client, slack)
    slack.api_error = "invalid_auth"
    res = client.put(
        "/api/connections/slack",
        json={"mode": "bot", "bot_token": BOT_TOKEN, "channel": "#x"},
        headers=auth(),
    )
    assert res.status_code == 422, res.text
    assert error_code(res) == "validation_failed"
    # and nothing was stored
    assert client.get("/api/connections", headers=auth()).json()["connections"] == []


def test_connections_need_a_signed_in_user(client: TestClient) -> None:
    assert client.get("/api/connections").status_code == 401
    assert client.put("/api/connections/slack", json={"mode": "webhook"}).status_code == 401


def test_one_user_cannot_see_anothers_connection(client: TestClient, slack: FakeSlack) -> None:
    _use_fake_slack(client, slack)
    client.put(
        "/api/connections/slack",
        json={"mode": "webhook", "webhook_url": WEBHOOK},
        headers=auth("user_alice"),
    )
    other = client.get("/api/connections", headers=auth("user_mallory"))
    assert other.json()["connections"] == []


def test_a_generated_weekly_report_is_delivered_to_slack(
    client: TestClient, slack: FakeSlack
) -> None:
    """The point of the whole connector: the report stops dead-ending in the database."""
    _use_fake_slack(client, slack)
    client.put(
        "/api/connections/slack",
        json={"mode": "webhook", "webhook_url": WEBHOOK},
        headers=auth(),
    )
    slack.calls.clear()

    job = client.post("/api/reports/weekly", headers=auth(), json={})
    assert job.status_code in (200, 201, 202), job.text

    posted = [body for path, body in slack.calls if path.startswith("/services/")]
    assert posted, "the finished report was never sent to Slack"
    assert "weekly report" in posted[-1]["text"].lower()


def test_a_broken_slack_does_not_fail_the_report(client: TestClient, slack: FakeSlack) -> None:
    _use_fake_slack(client, slack)
    client.put(
        "/api/connections/slack",
        json={"mode": "webhook", "webhook_url": WEBHOOK},
        headers=auth(),
    )
    slack.status = 500
    slack.webhook_body = "server_error"

    job = client.post("/api/reports/weekly", headers=auth(), json={})
    assert job.status_code in (200, 201, 202), job.text
    # the report still exists, and the connection carries the failure instead
    assert client.get("/api/reports/weekly", headers=auth()).json()["items"]
    conn = client.get("/api/connections", headers=auth()).json()["connections"][0]
    assert conn["last_status"] == "failed"


# --------------------------------------------------------------------------- vercel
VERCEL_TOKEN = "vercel-token-0123456789"
PROJECT_ID = "prj_abc123"


class FakeVercel:
    """Answers the three GET endpoints the connector uses, in Vercel's own shapes."""

    def __init__(self) -> None:
        self.calls: list[tuple[str, dict[str, str]]] = []
        self.status = 200
        self.deployments: list[dict[str, Any]] = []

    def handler(self, request: httpx.Request) -> httpx.Response:
        self.calls.append((request.url.path, dict(request.url.params)))
        if self.status != 200:
            return httpx.Response(self.status, json={"error": {"message": "nope"}})
        if request.url.path == "/v9/projects":
            return httpx.Response(200, json={"projects": [{"id": PROJECT_ID, "name": "kio"}]})
        if request.url.path == "/v6/deployments":
            return httpx.Response(200, json={"deployments": self.deployments})
        return httpx.Response(404, json={})


def _deployment(
    uid: str, state: str, target: str, created: int, ready: int | None, ref: str = "main"
) -> dict[str, Any]:
    return {
        "uid": uid,
        "name": "kio",
        "url": f"{uid}.vercel.app",
        "state": state,
        "target": target,
        "created": created,
        "ready": ready,
        "inspectorUrl": f"https://vercel.com/x/{uid}",
        "meta": {
            "githubCommitRef": ref,
            "githubCommitSha": "abc",
            "githubCommitMessage": "feat: x",
        },
    }


@pytest.fixture
def vercel() -> FakeVercel:
    v = FakeVercel()
    base = 1_700_000_000_000
    v.deployments = [
        _deployment("d1", "READY", "production", base, base + 60_000),
        _deployment("d2", "ERROR", "preview", base - 3600_000, None, ref="feat/thing"),
        _deployment("d3", "READY", "preview", base - 7200_000, base - 7140_000),
    ]
    return v


@pytest.mark.asyncio
async def test_vercel_verify_resolves_the_project_to_an_id(vercel: FakeVercel) -> None:
    """Names change; ids do not. Storing the id is what survives a rename."""
    from app.services.connectors.vercel import VercelConnector

    c = VercelConnector(transport=httpx.MockTransport(vercel.handler))
    creds = {"token": VERCEL_TOKEN, "project": "kio"}
    assert await c.verify(creds) == "vercel · kio"
    assert creds["project_id"] == PROJECT_ID


@pytest.mark.asyncio
async def test_vercel_verify_names_the_projects_it_can_see(vercel: FakeVercel) -> None:
    from app.services.connectors.vercel import VercelConnector

    c = VercelConnector(transport=httpx.MockTransport(vercel.handler))
    with pytest.raises(ConnectorError) as exc:
        await c.verify({"token": VERCEL_TOKEN, "project": "typo-name"})
    assert "kio" in str(exc.value)  # the way out is in the message


@pytest.mark.asyncio
async def test_vercel_sync_normalises_deployments(vercel: FakeVercel) -> None:
    from datetime import UTC, datetime, timedelta

    from app.services.connectors.vercel import VercelConnector

    c = VercelConnector(transport=httpx.MockTransport(vercel.handler))
    until = datetime.now(UTC).replace(tzinfo=None)
    found = await c.sync(
        {"token": VERCEL_TOKEN, "project_id": PROJECT_ID, "project": "kio"},
        since=until - timedelta(days=7),
        until=until,
    )
    assert [d.state for d in found] == ["READY", "ERROR", "READY"]
    assert found[0].environment == "production"
    assert found[0].build_seconds == 60
    assert found[1].build_seconds is None  # never became ready
    assert found[1].commit_ref == "feat/thing"
    # the window is pushed to Vercel rather than filtered here
    params = vercel.calls[-1][1]
    assert "since" in params and "until" in params


@pytest.mark.asyncio
async def test_a_rejected_vercel_token_is_not_retried(vercel: FakeVercel) -> None:
    from app.services.connectors.vercel import VercelConnector

    vercel.status = 403
    c = VercelConnector(transport=httpx.MockTransport(vercel.handler))
    with pytest.raises(ConnectorError) as exc:
        await c.verify({"token": VERCEL_TOKEN, "project": "kio"})
    assert not isinstance(exc.value, ConnectorUnavailable)
    assert len(vercel.calls) == 1


def test_deployment_summary_counts_what_a_report_prints(vercel: FakeVercel) -> None:
    import asyncio
    from datetime import UTC, datetime, timedelta

    from app.services.connections_service import summarise_deployments
    from app.services.connectors.vercel import VercelConnector

    c = VercelConnector(transport=httpx.MockTransport(vercel.handler))
    until = datetime.now(UTC).replace(tzinfo=None)
    found = asyncio.run(
        c.sync(
            {"token": VERCEL_TOKEN, "project_id": PROJECT_ID, "project": "kio"},
            since=until - timedelta(days=7),
            until=until,
        )
    )
    s = summarise_deployments(found, "kio")
    assert s["total"] == 3
    assert s["production"] == 1 and s["preview"] == 2
    assert s["succeeded"] == 2 and s["failed"] == 1
    assert s["avg_build_seconds"] == 60
    assert s["failures"][0]["ref"] == "feat/thing"
    assert s["last_production"]["state"] == "READY"


def _use_fake_vercel(client: TestClient, vercel: FakeVercel) -> None:
    from app.services.connectors.vercel import VercelConnector

    client.app.state.connection_service.register(
        "vercel", VercelConnector(transport=httpx.MockTransport(vercel.handler))
    )


def test_vercel_connects_and_its_token_never_comes_back(
    client: TestClient, vercel: FakeVercel
) -> None:
    _use_fake_vercel(client, vercel)
    res = client.put(
        "/api/connections/vercel",
        json={"token": VERCEL_TOKEN, "project": "kio"},
        headers=auth(),
    )
    assert res.status_code == 200, res.text
    assert res.json()["target_label"] == "vercel · kio"
    assert VERCEL_TOKEN not in res.text


def test_the_weekly_report_gains_a_deployments_section(
    client: TestClient, vercel: FakeVercel
) -> None:
    _use_fake_vercel(client, vercel)
    client.put(
        "/api/connections/vercel",
        json={"token": VERCEL_TOKEN, "project": "kio"},
        headers=auth(),
    )
    job = client.post("/api/reports/weekly", headers=auth(), json={})
    assert job.status_code in (200, 201, 202), job.text
    report = client.get(f"/api/reports/{job.json()['result']['report_id']}", headers=auth()).json()
    assert "## Deployments" in report["content_md"]
    assert "`kio`" in report["content_md"]


def test_a_vercel_outage_does_not_fail_the_report(client: TestClient, vercel: FakeVercel) -> None:
    _use_fake_vercel(client, vercel)
    client.put(
        "/api/connections/vercel",
        json={"token": VERCEL_TOKEN, "project": "kio"},
        headers=auth(),
    )
    vercel.status = 500
    job = client.post("/api/reports/weekly", headers=auth(), json={})
    assert job.status_code in (200, 201, 202), job.text
    report = client.get(f"/api/reports/{job.json()['result']['report_id']}", headers=auth()).json()
    assert "Vercel data was unavailable" in report["content_md"]
