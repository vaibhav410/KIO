"""Analysis job API (FR-B1/B2, async contract) + /api/pr/context (FR-C5)."""

from __future__ import annotations

from fastapi.testclient import TestClient

from tests.conftest import auth, connect_github, error_code


def _connect_repo(client: TestClient, github_repo_id: int = 1001) -> str:
    connect_github(client)
    res = client.post("/api/repos", headers=auth(), json={"github_repo_id": github_repo_id})
    assert res.status_code == 201, res.text
    return str(res.json()["id"])


def test_analyze_runs_job_and_stores_analysis(client: TestClient) -> None:
    repo_id = _connect_repo(client)
    res = client.post(f"/api/repos/{repo_id}/analyze", headers=auth())
    assert res.status_code == 202, res.text
    job = res.json()
    assert job["kind"] == "repo_analysis"
    assert job["status"] == "done"  # inline runner in tests
    assert job["result"]["files"] > 10

    polled = client.get(f"/api/jobs/{job['id']}", headers=auth()).json()
    assert polled["status"] == "done" and polled["progress"] == 100

    summary = client.get(f"/api/repos/{repo_id}/analysis", headers=auth()).json()
    assert summary["status"] == "done"
    assert summary["ref"] == "main"
    assert summary["test_command"] == "pytest -q --cov=app"
    assert summary["stats"]["files"] > 10
    assert summary["roles"]["test"] >= 2
    assert summary["mind_map"]["nodes"][0]["id"] == "root"
    assert summary["analysis"] is None
    full = client.get(
        f"/api/repos/{repo_id}/analysis", headers=auth(), params={"full": "true"}
    ).json()
    assert "import_graph" in full["analysis"]

    listed = client.get("/api/repos", headers=auth()).json()
    assert listed[0]["analysis_status"] == "done"


def test_job_is_private_to_owner(client: TestClient) -> None:
    repo_id = _connect_repo(client)
    job = client.post(f"/api/repos/{repo_id}/analyze", headers=auth()).json()
    assert client.get(f"/api/jobs/{job['id']}", headers=auth("user_bob")).status_code == 404
    assert client.get(f"/api/repos/{repo_id}/analysis", headers=auth("user_bob")).status_code == 404


def test_analysis_before_run_is_empty_status(client: TestClient) -> None:
    repo_id = _connect_repo(client)
    summary = client.get(f"/api/repos/{repo_id}/analysis", headers=auth()).json()
    assert summary["status"] == "none" and summary["stats"] is None


def test_context_requires_analysis_then_returns_ranked_budgeted_context(client: TestClient) -> None:
    repo_id = _connect_repo(client)
    res = client.post("/api/pr/context", headers=auth(), json={"repo_id": repo_id, "pr_number": 7})
    assert res.status_code == 409
    assert error_code(res) == "conflict"
    assert res.json()["error"]["details"]["code"] == "analysis_required"

    client.post(f"/api/repos/{repo_id}/analyze", headers=auth())
    res = client.post("/api/pr/context", headers=auth(), json={"repo_id": repo_id, "pr_number": 7})
    assert res.status_code == 200, res.text
    ctx = res.json()
    assert ctx["pr"]["number"] == 7 and ctx["pr"]["head_sha"] == "headsha123"
    changed = {c["path"]: c for c in ctx["changed"]}
    assert [s["name"] for s in changed["app/api/coupons.py"]["symbols"]] == ["redeem"]
    assert changed["assets/logo.png"]["excluded"] is True

    cands = {c["path"]: c for c in ctx["candidates"]}
    assert cands["tests/test_coupons.py"]["reason"] == "Tests this file"
    assert cands["app/models/order.py"]["weight"] == 0.9
    items = {i["path"]: i for i in ctx["budget"]["items"]}
    assert items["tests/test_coupons.py"]["mode"] == "full"
    assert ctx["budget"]["total_request_tokens"] <= 12_500
    assert ctx["context_quality"] == "full"
    assert "## Changed code (diff)" in ctx["context_text"]
    assert "### tests/test_coupons.py" in ctx["context_text"]

    missing = client.post(
        "/api/pr/context", headers=auth(), json={"repo_id": repo_id, "pr_number": 404}
    )
    assert missing.status_code == 404


# ---- a dead job must never block the button that starts it ---------------------------------


def test_orphaned_jobs_are_failed_at_startup_and_never_returned_as_active(database):
    """A job left running by a process that died would otherwise be handed back forever by
    `active_for_target`, so the UI polls a job that can never answer."""
    from datetime import UTC, datetime, timedelta

    from app.models import Job
    from app.services.jobs import JobService

    with database.session_scope() as db:
        stuck = Job(kind="repo_review", target_id="repo-1:repo", status="running", progress=10)
        stuck.started_at = datetime.now(UTC) - timedelta(minutes=2)
        queued = Job(kind="repo_review", target_id="repo-2:repo", status="queued")
        db.add_all([stuck, queued])
        db.commit()
        stuck_id, queued_id = stuck.id, queued.id

        assert JobService.reconcile_orphans(db) == 2
        for job_id in (stuck_id, queued_id):
            refreshed = db.get(Job, job_id)
            assert refreshed.status == "failed"
            assert "restart" in (refreshed.error or "")
        # the target is free again, so the next click starts a real job
        assert JobService.active_for_target(db, "repo_review", "repo-1:repo") is None
        assert JobService.reconcile_orphans(db) == 0  # idempotent


def test_a_wedged_job_expires_instead_of_blocking_forever(database):
    from datetime import UTC, datetime, timedelta

    from app.models import Job
    from app.services.jobs import STALE_AFTER_SECONDS, JobService

    with database.session_scope() as db:
        fresh = Job(kind="pr_review", target_id="live", status="running")
        fresh.started_at = datetime.now(UTC) - timedelta(seconds=5)
        wedged = Job(kind="pr_review", target_id="wedged", status="running")
        wedged.started_at = datetime.now(UTC) - timedelta(seconds=STALE_AFTER_SECONDS + 60)
        db.add_all([fresh, wedged])
        db.commit()
        wedged_id = wedged.id

        # a genuinely running job is still returned, so requests stay idempotent
        assert JobService.active_for_target(db, "pr_review", "live") is not None
        # a wedged one is expired, so the next click starts a new job
        assert JobService.active_for_target(db, "pr_review", "wedged") is None
        assert db.get(Job, wedged_id).status == "failed"
        assert "timed out" in (db.get(Job, wedged_id).error or "")


def test_two_stale_jobs_on_one_target_do_not_crash_the_endpoint(database):
    """`scalar_one_or_none()` used to raise when a target had more than one live job."""
    from datetime import UTC, datetime, timedelta

    from app.models import Job
    from app.services.jobs import JobService

    with database.session_scope() as db:
        for _ in range(2):
            job = Job(kind="docs_generate", target_id="same", status="running")
            job.started_at = datetime.now(UTC) - timedelta(seconds=30)
            db.add(job)
        db.commit()
        assert JobService.active_for_target(db, "docs_generate", "same") is not None
