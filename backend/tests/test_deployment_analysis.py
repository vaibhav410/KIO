"""AI Deployment Failure Analysis (ADR-0015 extension).

Evidence-based by construction: every test here checks that KIO reports only what Vercel
actually returned, never a guess - including the one path a hallucination could slip in
unnoticed, a source location the model invents rather than reads from the evidence.
"""

from __future__ import annotations

from datetime import datetime
from typing import Any

import httpx
import pytest
from fastapi.testclient import TestClient

from app.ai.deployment_schemas import DeploymentAnalysisOutput
from app.ai.provider import FakeProvider
from app.ai.writer import AIWriter
from app.services.connectors.vercel import VercelConnector
from app.services.deployment_analysis import (
    DeploymentAnalysisService,
    _build_evidence,
    _has_useful_evidence,
    failure_signature,
)
from tests.conftest import auth, error_code

TOKEN = "vercel-token-0123456789"
PROJECT_ID = "prj_deploy_test"


def _dep(
    uid: str,
    state: str,
    *,
    target: str = "production",
    created: int = 1_800_000_000_000,
    ready: int | None = 1_800_000_060_000,
    error_code_: str | None = None,
    error_message: str | None = None,
    error_step: str | None = None,
    error_link: str | None = None,
    framework: str | None = "nextjs",
    ref: str = "main",
    sha: str = "abc123def4567890abc123def4567890abc123d",
) -> dict[str, Any]:
    return {
        "uid": uid,
        "name": "myapp",
        "url": f"{uid}.vercel.app",
        "state": state,
        "readyState": state,
        "target": target,
        "created": created,
        "ready": ready,
        "inspectorUrl": f"https://vercel.com/x/{uid}",
        "errorCode": error_code_,
        "errorMessage": error_message,
        "errorStep": error_step,
        "errorLink": error_link,
        "projectSettings": {"framework": framework},
        "meta": {"githubCommitRef": ref, "githubCommitSha": sha, "githubCommitMessage": "fix: x"},
    }


class FakeVercelAPI:
    """Answers the real endpoints VercelConnector calls, in Vercel's documented shapes."""

    def __init__(self) -> None:
        self.calls: list[tuple[str, dict[str, str]]] = []
        self.deployments: list[dict[str, Any]] = []
        self.events: dict[str, list[dict[str, Any]]] = {}
        self.status = 200

    def handler(self, request: httpx.Request) -> httpx.Response:
        path = request.url.path
        self.calls.append((path, dict(request.url.params)))
        if self.status != 200:
            return httpx.Response(self.status, json={"error": {"code": "forbidden"}})
        if path == "/v9/projects":
            return httpx.Response(
                200, json={"projects": [{"id": PROJECT_ID, "name": "myapp", "framework": "nextjs"}]}
            )
        if path == "/v7/deployments":
            return httpx.Response(200, json={"deployments": self.deployments})
        if path.startswith("/v13/deployments/"):
            dep_id = path.rsplit("/", 1)[-1]
            found = next((d for d in self.deployments if d["uid"] == dep_id), None)
            if found is None:
                return httpx.Response(404, json={"error": {"code": "not_found"}})
            return httpx.Response(200, json=found)
        if path.startswith("/v3/deployments/") and path.endswith("/events"):
            dep_id = path.split("/")[3]
            return httpx.Response(200, json=self.events.get(dep_id, []))
        return httpx.Response(404, json={})


def _event(kind: str, text: str) -> dict[str, Any]:
    return {
        "type": kind,
        "created": 1,
        "payload": {"text": text, "date": 1, "deploymentId": "d", "id": "e", "serial": "1"},
    }


@pytest.fixture
def vercel_api() -> FakeVercelAPI:
    return FakeVercelAPI()


@pytest.fixture
def connector(vercel_api: FakeVercelAPI) -> VercelConnector:
    return VercelConnector(transport=httpx.MockTransport(vercel_api.handler))


def _use_fake_vercel(client: TestClient, connector: VercelConnector) -> None:
    client.app.state.connection_service.register("vercel", connector)


def _connect(client: TestClient, project: str = "myapp") -> None:
    res = client.put(
        "/api/connections/vercel", json={"token": TOKEN, "project": project}, headers=auth()
    )
    assert res.status_code == 200, res.text


# --------------------------------------------------------------------------- evidence
def test_evidence_contains_only_fields_vercel_actually_returned() -> None:
    from app.services.connectors.base import Deployment

    d = Deployment(
        id="dpl_1",
        project="myapp",
        state="ERROR",
        environment="production",
        created_at=datetime(2026, 1, 1),
        ready_at=None,
        url=None,
        inspector_url=None,
        commit_sha="abc",
        commit_ref="main",
        commit_message="fix: x",
        error_code="BUILD_FAILED",
        error_message="npm run build exited with 1",
        error_step="buildStep",
        framework="nextjs",
    )
    ev = _build_evidence(d, ["Running npm install", "Error: something broke"])
    assert "BUILD_FAILED" in ev
    assert "npm run build exited with 1" in ev
    assert "buildStep" in ev
    assert "Running npm install" in ev
    # nothing invented: no deployment id, no url, no token-shaped text
    assert "dpl_1" not in ev


def test_a_bare_status_has_no_useful_evidence() -> None:
    from app.services.connectors.base import Deployment

    d = Deployment(
        id="dpl_1",
        project="myapp",
        state="CANCELED",
        environment="preview",
        created_at=datetime(2026, 1, 1),
        ready_at=None,
        url=None,
        inspector_url=None,
        commit_sha=None,
        commit_ref=None,
        commit_message=None,
    )
    assert _has_useful_evidence(d, []) is False


def test_secrets_in_build_logs_are_redacted() -> None:
    from app.services.connectors.base import Deployment

    d = Deployment(
        id="dpl_1",
        project="myapp",
        state="ERROR",
        environment="production",
        created_at=datetime(2026, 1, 1),
        ready_at=None,
        url=None,
        inspector_url=None,
        commit_sha=None,
        commit_ref=None,
        commit_message=None,
        error_code="BUILD_FAILED",
    )
    leaky = [
        "Authorization: Bearer ghp_abcdefghijklmnopqrstuvwxyz0123456789",
        "client_secret=s3cr3tvalue123",
    ]
    ev = _build_evidence(d, leaky)
    assert "ghp_abcdefghijklmnopqrstuvwxyz0123456789" not in ev
    assert "s3cr3tvalue123" not in ev
    assert "[REDACTED]" in ev


def test_signature_changes_when_the_error_changes() -> None:
    from app.services.connectors.base import Deployment

    base = dict(
        id="dpl_1",
        project="myapp",
        state="ERROR",
        environment="production",
        created_at=datetime(2026, 1, 1),
        ready_at=None,
        url=None,
        inspector_url=None,
        commit_sha=None,
        commit_ref=None,
        commit_message=None,
    )
    a = Deployment(**base, error_code="A")
    b = Deployment(**base, error_code="B")
    assert failure_signature(a, []) != failure_signature(b, [])
    assert failure_signature(a, []) == failure_signature(a, [])


# --------------------------------------------------------------------------- schema validation
def test_unknown_category_from_the_model_is_normalised() -> None:
    out = DeploymentAnalysisOutput.model_validate({"category": "made-up-nonsense"})
    assert out.category == "Unknown"


def test_case_insensitive_category_matches_the_canonical_name() -> None:
    out = DeploymentAnalysisOutput.model_validate({"category": "typescript"})
    assert out.category == "TypeScript"


def test_an_unrecognised_confidence_defaults_to_low() -> None:
    out = DeploymentAnalysisOutput.model_validate({"confidence": "extremely sure"})
    assert out.confidence == "low"


# --------------------------------------------------------------------------- service: analyze()
@pytest.mark.asyncio
async def test_insufficient_evidence_never_calls_the_model(
    database, client: TestClient, vercel_api, connector
) -> None:
    """A CANCELED deployment with no error detail must be diagnosed deterministically."""
    vercel_api.deployments = [_dep("dpl_cancel", "CANCELED", error_code_=None, error_message=None)]
    _use_fake_vercel(client, connector)
    _connect(client)

    llm = FakeProvider()
    svc = DeploymentAnalysisService(client.app.state.connection_service, AIWriter(llm))
    with database.session_scope() as db:
        from app.models import User

        user = db.query(User).filter(User.clerk_user_id == "user_alice").one()
        row = await svc.analyze(db, user, "dpl_cancel")
    assert row.status == "insufficient_evidence"
    assert llm.calls == []  # no LLM call for evidence-free failures


@pytest.mark.asyncio
async def test_a_real_error_produces_a_done_analysis(
    database, client: TestClient, vercel_api, connector
) -> None:
    vercel_api.deployments = [
        _dep(
            "dpl_err",
            "ERROR",
            error_code_="BUILD_FAILED",
            error_message="npm run build exited 1",
            error_step="buildStep",
        )
    ]
    vercel_api.events["dpl_err"] = [_event("stderr", "Error: something broke")]
    _use_fake_vercel(client, connector)
    _connect(client)

    llm = FakeProvider(
        responses=[
            {
                "category": "Build",
                "summary": "The build script failed.",
                "likely_cause": "npm run build exited non-zero.",
                "confidence": "high",
                "evidence": ["npm run build exited 1"],
                "source_location": None,
                "suggested_action": "Check the build script locally.",
                "related_files": [],
            }
        ]
    )
    svc = DeploymentAnalysisService(client.app.state.connection_service, AIWriter(llm))
    with database.session_scope() as db:
        from app.models import User

        user = db.query(User).filter(User.clerk_user_id == "user_alice").one()
        row = await svc.analyze(db, user, "dpl_err")
    assert row.status == "done"
    assert row.category == "Build"
    assert row.confidence == "high"
    assert len(llm.calls) == 1


@pytest.mark.asyncio
async def test_analysis_is_cached_and_the_model_is_not_called_twice(
    database, client: TestClient, vercel_api, connector
) -> None:
    vercel_api.deployments = [
        _dep("dpl_err", "ERROR", error_code_="BUILD_FAILED", error_message="boom")
    ]
    _use_fake_vercel(client, connector)
    _connect(client)
    llm = FakeProvider(responses=[{"category": "Build", "confidence": "low"}])
    svc = DeploymentAnalysisService(client.app.state.connection_service, AIWriter(llm))
    with database.session_scope() as db:
        from app.models import User

        user = db.query(User).filter(User.clerk_user_id == "user_alice").one()
        first = await svc.analyze(db, user, "dpl_err")
        second = await svc.analyze(db, user, "dpl_err")
    assert first.id == second.id
    assert len(llm.calls) == 1  # the second call was served from cache


@pytest.mark.asyncio
async def test_a_new_failure_signature_triggers_a_fresh_analysis(
    database, client: TestClient, vercel_api, connector
) -> None:
    """The same deployment id, re-diagnosed after its error changes, must not reuse the old
    cached row - a retried build failing differently deserves a fresh look."""
    vercel_api.deployments = [
        _dep("dpl_err", "ERROR", error_code_="ERROR_A", error_message="first problem")
    ]
    _use_fake_vercel(client, connector)
    _connect(client)
    llm = FakeProvider(
        responses=[
            {"category": "Build", "confidence": "low", "summary": "first"},
            {"category": "Dependency", "confidence": "medium", "summary": "second"},
        ]
    )
    svc = DeploymentAnalysisService(client.app.state.connection_service, AIWriter(llm))
    with database.session_scope() as db:
        from app.models import User

        user = db.query(User).filter(User.clerk_user_id == "user_alice").one()
        first = await svc.analyze(db, user, "dpl_err")
        vercel_api.deployments[0]["errorCode"] = "ERROR_B"
        vercel_api.deployments[0]["errorMessage"] = "second, different problem"
        second = await svc.analyze(db, user, "dpl_err")
    assert first.id != second.id
    assert first.summary == "first" and second.summary == "second"
    assert len(llm.calls) == 2


@pytest.mark.asyncio
async def test_a_hallucinated_source_location_is_dropped(
    database, client: TestClient, vercel_api, connector
) -> None:
    """The model claims a file/line that never appears in the evidence it was given. KIO
    must not display it as if it were confirmed."""
    vercel_api.deployments = [
        _dep(
            "dpl_err",
            "ERROR",
            error_code_="BUILD_FAILED",
            error_message="generic failure, no file named",
        )
    ]
    _use_fake_vercel(client, connector)
    _connect(client)
    llm = FakeProvider(
        responses=[
            {
                "category": "TypeScript",
                "confidence": "high",
                "summary": "x",
                "source_location": {
                    "file": "src/totally/invented/file.ts",
                    "line": 999,
                    "column": 1,
                },
            }
        ]
    )
    svc = DeploymentAnalysisService(client.app.state.connection_service, AIWriter(llm))
    with database.session_scope() as db:
        from app.models import User

        user = db.query(User).filter(User.clerk_user_id == "user_alice").one()
        row = await svc.analyze(db, user, "dpl_err")
    assert row.source_file is None  # dropped, not shown


@pytest.mark.asyncio
async def test_a_genuine_source_location_survives_verification(
    database, client: TestClient, vercel_api, connector
) -> None:
    """The counterpart to the hallucination test: a file the model names that DOES appear in
    the evidence (e.g. quoted from the build log) must not be thrown away."""
    vercel_api.deployments = [_dep("dpl_err", "ERROR", error_code_="TS_ERROR")]
    vercel_api.events["dpl_err"] = [
        _event("stderr", "src/auth/middleware.ts:42:13 Property userId missing")
    ]
    _use_fake_vercel(client, connector)
    _connect(client)
    llm = FakeProvider(
        responses=[
            {
                "category": "TypeScript",
                "confidence": "high",
                "summary": "x",
                "source_location": {"file": "src/auth/middleware.ts", "line": 42, "column": 13},
            }
        ]
    )
    svc = DeploymentAnalysisService(client.app.state.connection_service, AIWriter(llm))
    with database.session_scope() as db:
        from app.models import User

        user = db.query(User).filter(User.clerk_user_id == "user_alice").one()
        row = await svc.analyze(db, user, "dpl_err")
    assert row.source_file == "src/auth/middleware.ts"
    assert row.source_line == 42


@pytest.mark.asyncio
async def test_a_python_entrypoint_detection_failure_produces_a_done_analysis(
    database, client: TestClient, vercel_api, connector
) -> None:
    """Regression for a real-world failure a user hit: Vercel's Python builder reports no
    entrypoint was found, with the candidates it did see, as plain build-log text rather
    than a structured errorCode/errorMessage. KIO must still build usable evidence from the
    log tail alone and analyze it - this must never come back as 'insufficient evidence'
    when Vercel plainly showed a diagnosable error."""
    log_text = (
        "Error: No FastAPI entrypoint found in default locations, but found potential "
        "entrypoints:\nai-service/api/index.py\nai-service/app/main.py\n"
        "ai-service/tests/test_endpoints.py"
    )
    vercel_api.deployments = [
        _dep("dpl_entry", "ERROR", error_code_=None, error_message=None, framework="other")
    ]
    vercel_api.events["dpl_entry"] = [_event("stderr", log_text)]
    _use_fake_vercel(client, connector)
    _connect(client)

    llm = FakeProvider(
        responses=[
            {
                "category": "Vercel Configuration",
                "summary": "Vercel's Python builder could not find a FastAPI entrypoint in "
                "the expected default locations.",
                "likely_cause": "No app object was found at api/index.py, app/main.py or "
                "similar default paths; the log lists other files as candidates instead.",
                "confidence": "medium",
                "evidence": [
                    "No FastAPI entrypoint found in default locations, but found "
                    "potential entrypoints: ai-service/api/index.py, "
                    "ai-service/app/main.py, ai-service/tests/test_endpoints.py"
                ],
                "source_location": {
                    "file": "ai-service/api/index.py",
                    "line": None,
                    "column": None,
                },
                "suggested_action": "Point Vercel's entrypoint at ai-service/api/index.py "
                "(or move/rename it into one of the builder's default locations).",
                "related_files": ["ai-service/app/main.py"],
            }
        ]
    )
    svc = DeploymentAnalysisService(client.app.state.connection_service, AIWriter(llm))
    with database.session_scope() as db:
        from app.models import User

        user = db.query(User).filter(User.clerk_user_id == "user_alice").one()
        row = await svc.analyze(db, user, "dpl_entry")

    assert row.status == "done"  # not insufficient_evidence: the log tail was usable evidence
    assert row.category == "Vercel Configuration"
    assert row.source_file == "ai-service/api/index.py"  # verbatim in the evidence sent - kept
    assert len(llm.calls) == 1
    sent_evidence = llm.calls[0][-1]["content"]
    assert "No FastAPI entrypoint found" in sent_evidence
    assert "ai-service/app/main.py" in sent_evidence


@pytest.mark.asyncio
async def test_an_llm_failure_is_stored_but_never_raised(
    database, client: TestClient, vercel_api, connector
) -> None:
    """AI failure must not break the deployment page: the deployment stays visible, and the
    analysis itself just records what went wrong."""
    vercel_api.deployments = [
        _dep("dpl_err", "ERROR", error_code_="BUILD_FAILED", error_message="boom")
    ]
    _use_fake_vercel(client, connector)
    _connect(client)
    llm = FakeProvider()  # no scripted responses -> raises DependencyUnavailable twice
    svc = DeploymentAnalysisService(client.app.state.connection_service, AIWriter(llm))
    with database.session_scope() as db:
        from app.models import User

        user = db.query(User).filter(User.clerk_user_id == "user_alice").one()
        row = await svc.analyze(db, user, "dpl_err")
    assert row.status == "failed"
    assert row.llm_error


@pytest.mark.asyncio
async def test_a_successful_deployment_cannot_be_analyzed(
    database, client: TestClient, vercel_api, connector
) -> None:
    vercel_api.deployments = [_dep("dpl_ok", "READY")]
    _use_fake_vercel(client, connector)
    _connect(client)
    from app.core.errors import ConflictError

    svc = DeploymentAnalysisService(client.app.state.connection_service, AIWriter(FakeProvider()))
    with database.session_scope() as db:
        from app.models import User

        user = db.query(User).filter(User.clerk_user_id == "user_alice").one()
        with pytest.raises(ConflictError):
            await svc.analyze(db, user, "dpl_ok")


# --------------------------------------------------------------------------- API
def test_deployments_api_requires_vercel_to_be_connected(client: TestClient) -> None:
    """Same convention as every other connector route: "not connected" is the caller's to
    fix (422 validation_failed), distinct from "connected but Vercel says no" (409/503)."""
    res = client.get("/api/deployments", headers=auth())
    assert res.status_code == 422
    assert error_code(res) == "validation_failed"


def test_deployments_list_filters_by_status_environment_and_search(
    client: TestClient, vercel_api, connector
) -> None:
    vercel_api.deployments = [
        _dep("d1", "READY", target="production", ref="main"),
        _dep("d2", "ERROR", target="preview", ref="feature/login"),
        _dep("d3", "READY", target="preview", ref="feature/signup"),
    ]
    _use_fake_vercel(client, connector)
    _connect(client)

    all_deps = client.get("/api/deployments", headers=auth()).json()["items"]
    assert len(all_deps) == 3

    only_errors = client.get("/api/deployments?status=ERROR", headers=auth()).json()["items"]
    assert [d["id"] for d in only_errors] == ["d2"]

    only_prod = client.get("/api/deployments?environment=production", headers=auth()).json()[
        "items"
    ]
    assert [d["id"] for d in only_prod] == ["d1"]

    searched = client.get("/api/deployments?search=login", headers=auth()).json()["items"]
    assert [d["id"] for d in searched] == ["d2"]


def test_deployment_detail_includes_error_fields(client: TestClient, vercel_api, connector) -> None:
    vercel_api.deployments = [
        _dep(
            "d1",
            "ERROR",
            error_code_="BUILD_FAILED",
            error_message="oops",
            error_step="buildStep",
            error_link="https://vercel.com/docs/x",
        )
    ]
    _use_fake_vercel(client, connector)
    _connect(client)
    res = client.get("/api/deployments/d1", headers=auth())
    assert res.status_code == 200, res.text
    body = res.json()
    assert body["error_code"] == "BUILD_FAILED"
    assert body["error_step"] == "buildStep"
    assert body["error_link"] == "https://vercel.com/docs/x"
    assert TOKEN not in res.text  # no credential ever reaches the response


def test_deployment_detail_maps_readystate_when_state_is_absent(
    client: TestClient, vercel_api, connector
) -> None:
    """Regression: Vercel's real GET /v13/deployments/{id} response has no top-level "state"
    key at all (confirmed against Vercel's own published schema) - only "readyState" and a
    separate "status" field KIO does not use. The `_dep()` test helper sets both "state" and
    "readyState" to the same value, which would hide a broken fallback; this test uses the
    real-world shape directly to prove `_to_deployment` still derives the right state from
    readyState alone, and that GET /api/deployments/{id} reports it as "state" in the body."""
    vercel_api.deployments = [
        {
            "uid": "dpl_5nZDgbD1Q2wuLhSzNDM4j7g7W4q7",
            "name": "formforge-ai",
            "url": "formforge-ai.vercel.app",
            "readyState": "ERROR",
            "status": "ERROR",
            "target": "production",
            "created": 1_800_000_000_000,
            "ready": None,
            "inspectorUrl": "https://vercel.com/x/dpl_5nZDgbD1Q2wuLhSzNDM4j7g7W4q7",
            "errorCode": None,
            "errorMessage": None,
            "projectSettings": {"framework": "other"},
            "meta": {},
        }
    ]
    _use_fake_vercel(client, connector)
    _connect(client)
    res = client.get("/api/deployments/dpl_5nZDgbD1Q2wuLhSzNDM4j7g7W4q7", headers=auth())
    assert res.status_code == 200, res.text
    assert res.json()["state"] == "ERROR"


def test_analysis_endpoint_end_to_end(
    client: TestClient, vercel_api, connector, llm: FakeProvider
) -> None:
    vercel_api.deployments = [_dep("d1", "ERROR", error_code_="BUILD_FAILED", error_message="boom")]
    _use_fake_vercel(client, connector)
    _connect(client)
    # `llm` is the same FakeProvider the app's shared AIWriter/DeploymentAnalysisService was
    # built with (see conftest.client), so scripting it here reaches the real request path.
    llm.responses.append(
        {
            "category": "Build",
            "summary": "x",
            "confidence": "medium",
            "evidence": ["boom"],
            "suggested_action": "retry",
        }
    )
    res = client.get("/api/deployments/d1/analysis", headers=auth())
    assert res.status_code == 200, res.text
    body = res.json()
    assert body["status"] == "done"
    assert body["category"] == "Build"
    assert body["confidence"] == "medium"


def test_analysis_of_a_successful_deployment_is_a_conflict(
    client: TestClient, vercel_api, connector
) -> None:
    vercel_api.deployments = [_dep("d1", "READY")]
    _use_fake_vercel(client, connector)
    _connect(client)
    res = client.get("/api/deployments/d1/analysis", headers=auth())
    assert res.status_code == 409


def test_a_missing_deployment_is_a_404(client: TestClient, vercel_api, connector) -> None:
    _use_fake_vercel(client, connector)
    _connect(client)
    res = client.get("/api/deployments/does-not-exist", headers=auth())
    assert res.status_code == 404


def test_a_revoked_vercel_connection_asks_for_reconnect_on_deployments(
    client: TestClient, vercel_api, connector
) -> None:
    _use_fake_vercel(client, connector)
    _connect(client)
    vercel_api.status = 403
    res = client.get("/api/deployments", headers=auth())
    assert res.status_code == 409
    assert error_code(res) == "reconnect_required"


def test_one_user_cannot_see_anothers_deployments(
    client: TestClient, vercel_api, connector
) -> None:
    _use_fake_vercel(client, connector)
    _connect(client)
    res = client.get("/api/deployments", headers=auth("user_mallory"))
    assert res.status_code == 422  # mallory never connected Vercel
