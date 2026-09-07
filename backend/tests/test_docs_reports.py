"""Phase 5 - documentation (FR-E1), weekly reports (FR-E2), export (FR-E3), schedule (FR-E4)."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

import pytest

from app.core.errors import DependencyUnavailable
from app.services.export.render import (
    Fpdf2Renderer,
    export,
    markdown_to_html,
    markdown_to_html_body,
    select_renderer,
)
from app.services.reports.service import compute_next_run
from app.services.reports.weekly import week_window
from app.services.scheduler import ReportScheduler
from tests.conftest import auth, connect_github
from tests.test_review_api import GOOD_REVIEW

DOCS_OUTPUT = {
    "overview": "A small Python service that redeems coupons against orders.",
    "architecture": "Routes live in app/api, pricing rules in app/services, data classes in app/models.",
    "getting_started": "Install with pip and run the detected pytest command.",
    "modules": [
        {"path": "app/api/coupons.py", "purpose": "Exposes the coupon redemption endpoint."},
        {"path": "app/services/pricing.py", "purpose": "Applies a discount to an order total."},
        {"path": "totally/made/up.py", "purpose": "This module does not exist."},
    ],
    "notes": ["Behaviour that is not visible in the structure was not asserted."],
}
NARRATIVE = {
    "summary": "One review produced two findings; no fixes were pushed.",
    "highlights": ["2 findings recorded"],
    "risks": ["1 finding still needs verification"],
    "next_steps": ["Triage the open findings"],
}


def _analyzed_repo(client) -> str:
    connect_github(client)
    repo_id = client.post("/api/repos", headers=auth(), json={"github_repo_id": 1001}).json()["id"]
    assert client.post(f"/api/repos/{repo_id}/analyze", headers=auth()).status_code == 202
    assert client.get(f"/api/repos/{repo_id}", headers=auth()).json()["analysis_status"] == "done"
    return repo_id


def _generate_doc(
    client, llm, repo_id: str, kind: str = "readme", scripted: dict | None = None
) -> dict:
    if scripted is not None:
        llm.responses.append(scripted)
    job = client.post(
        "/api/docs/generate", headers=auth(), json={"repo_id": repo_id, "kind": kind}
    ).json()
    assert job["status"] == "done", job
    return client.get(f"/api/docs/{job['result']['doc_id']}", headers=auth()).json()


def _generate_report(client, llm, repo_id: str | None = None, scripted: dict | None = None) -> dict:
    if scripted is not None:
        llm.responses.append(scripted)
    body = {"repo_id": repo_id} if repo_id else {}
    job = client.post("/api/reports/weekly", headers=auth(), json=body).json()
    assert job["status"] == "done", job
    return client.get(f"/api/reports/{job['result']['report_id']}", headers=auth()).json()


# ---- FR-E1: documentation -------------------------------------------------------------------


def test_readme_cites_real_modules_routes_and_commands(client, llm):
    repo_id = _analyzed_repo(client)
    doc = _generate_doc(client, llm, repo_id, "readme", DOCS_OUTPUT)
    md = doc["content_md"]
    assert doc["status"] == "draft" and doc["kind"] == "readme"
    assert doc["prompt_version"] == "docs_v1"
    # real facts from the analysis, not invented
    assert "app/api/coupons.py" in md and "app/services/pricing.py" in md
    assert "POST" in md and "/coupons/redeem" in md
    assert "pytest" in md  # the detected test command
    assert "AI-generated; review before publishing" in md
    # the AI's prose is used
    assert "redeems coupons against orders" in md
    # the module it invented is dropped, never rendered
    assert "totally/made/up.py" not in md
    assert all(m["path"] != "totally/made/up.py" for m in doc["sections"]["modules"])
    # facts are stored for auditability
    assert doc["facts"]["test_command"].startswith("pytest")
    assert any(r["path"] == "/coupons/redeem" for r in doc["facts"]["routes"])


def test_api_reference_lists_signatures(client, llm):
    repo_id = _analyzed_repo(client)
    doc = _generate_doc(client, llm, repo_id, "api", DOCS_OUTPUT)
    assert doc["kind"] == "api" and "API reference" in doc["title"]
    assert "## Public definitions" in doc["content_md"]
    assert "redeem" in doc["content_md"] and "apply_discount" in doc["content_md"]


def test_docs_survive_the_model_being_down(client, llm):
    repo_id = _analyzed_repo(client)
    llm.fail_with = DependencyUnavailable("LLM temporarily unavailable")
    doc = _generate_doc(client, llm, repo_id, "readme")
    assert doc["model"] == "facts-only" and doc["llm_error"]
    assert "app/api/coupons.py" in doc["content_md"]  # facts are unaffected
    assert "AI prose was unavailable" in doc["content_md"]


def test_docs_require_analysis_first(client, llm):
    connect_github(client)
    repo_id = client.post("/api/repos", headers=auth(), json={"github_repo_id": 1001}).json()["id"]
    job = client.post("/api/docs/generate", headers=auth(), json={"repo_id": repo_id}).json()
    assert job["status"] == "failed" and "analysis" in job["error"]


def test_doc_approval_is_the_human_gate(client, llm):
    repo_id = _analyzed_repo(client)
    doc = _generate_doc(client, llm, repo_id, "readme", DOCS_OUTPUT)
    approved = client.post(f"/api/docs/{doc['id']}/approve", headers=auth())
    assert approved.status_code == 200
    assert approved.json()["status"] == "approved" and approved.json()["approved_at"]
    assert client.post(f"/api/docs/{doc['id']}/approve", headers=auth()).status_code == 409
    listed = client.get(f"/api/docs?repo_id={repo_id}", headers=auth()).json()["items"]
    assert [d["id"] for d in listed] == [doc["id"]]
    assert client.delete(f"/api/docs/{doc['id']}", headers=auth()).status_code == 204
    assert client.get(f"/api/docs/{doc['id']}", headers=auth()).status_code == 404


def test_docs_are_private_to_their_owner(client, llm):
    repo_id = _analyzed_repo(client)
    doc = _generate_doc(client, llm, repo_id, "readme", DOCS_OUTPUT)
    assert client.get(f"/api/docs/{doc['id']}", headers=auth("user:other")).status_code == 404
    assert client.get("/api/docs", headers=auth("user:other")).json()["items"] == []


# ---- FR-E2: weekly reports -------------------------------------------------------------------


def test_report_counts_real_activity_from_kio_and_github(client, llm):
    repo_id = _analyzed_repo(client)
    llm.responses.append(GOOD_REVIEW)
    review_job = client.post(
        "/api/pr/review", headers=auth(), json={"repo_id": repo_id, "pr_number": 7}
    ).json()
    assert review_job["status"] == "done"

    report = _generate_report(client, llm, scripted=NARRATIVE)
    k = report["metrics"]["kio"]
    assert k["reviews"]["created"] == 1 and k["reviews"]["pr_reviews"] == 1
    assert k["findings"]["total"] >= 2
    assert k["findings"]["by_severity"]["HIGH"] >= 1
    assert k["repositories"]["connected"] == 1 and k["repositories"]["analyzed"] == 1
    assert k["jobs"]["total"] >= 2 and k["jobs"]["success_rate"] == 1.0
    # GitHub numbers come from the API, counted in the window
    g = report["metrics"]["github"]
    assert g["counted_repos"] == 1 and g["repos"][0]["repo"] == "octocat/hello-world"
    assert g["totals"]["open_now"] >= 1
    assert report["github_error"] is None and report["llm_error"] is None
    # the narrative is used, and the counted numbers are rendered
    assert report["summary"].startswith("One review produced")
    assert "| Reviews created | 1 |" in report["content_md"]
    assert "Triage the open findings" in report["content_md"]
    assert report["source"] == "manual"


def test_report_degrades_when_github_is_unavailable(client, llm, github):
    _analyzed_repo(client)
    github.rate_limited = True
    report = _generate_report(client, llm, scripted=NARRATIVE)
    assert report["github_error"]
    assert "GitHub data was unavailable" in report["content_md"]
    assert report["metrics"]["kio"]["repositories"]["connected"] == 1  # KIO numbers intact


def test_report_without_the_narrative_writer_is_still_counted(client, llm):
    _analyzed_repo(client)
    llm.fail_with = DependencyUnavailable("LLM temporarily unavailable")
    report = _generate_report(client, llm)
    assert report["model"] == "counts-only" and report["llm_error"]
    assert "review(s) produced" in report["summary"]
    assert "every number above is counted, not generated" in report["content_md"]


def test_reports_list_and_privacy(client, llm):
    _analyzed_repo(client)
    report = _generate_report(client, llm, scripted=NARRATIVE)
    listed = client.get("/api/reports/weekly", headers=auth()).json()["items"]
    assert [r["id"] for r in listed] == [report["id"]]
    assert client.get("/api/reports/weekly", headers=auth("user:other")).json()["items"] == []
    assert client.get(f"/api/reports/{report['id']}", headers=auth("user:other")).status_code == 404


def test_week_window_is_seven_days():
    end = datetime(2026, 9, 5, 12, 0, tzinfo=UTC)
    start, finish = week_window(end)
    assert finish == end and (finish - start) == timedelta(days=7)


# ---- FR-E3: export ----------------------------------------------------------------------------


def test_markdown_renderer_handles_the_subset_kio_writes():
    html = markdown_to_html_body(
        "# Title\n\nSome `code` and **bold**.\n\n- one\n- two\n\n| A | B |\n|---|---|\n| 1 | 2 |\n\n"
        "```bash\npytest -q\n```\n\n> a note\n\n---\n"
    )
    assert (
        "<h1>Title</h1>" in html and "<code>code</code>" in html and "<strong>bold</strong>" in html
    )
    assert "<ul>" in html and html.count("<li>") == 2
    assert "<table>" in html and "<th>A</th>" in html and "<td>2</td>" in html
    assert "<pre><code>pytest -q</code></pre>" in html
    assert "<blockquote>a note</blockquote>" in html and "<hr />" in html
    assert "<script>" not in markdown_to_html_body("<script>alert(1)</script>")  # escaped


def test_pdf_renderer_produces_a_real_pdf():
    md = "# Report\n\n| Metric | Value |\n|---|---|\n| Findings | 2 |\n\n- bullet with an em dash — here\n\n```bash\npytest -q\n```\n"
    payload, media, ext = export(md, "KIO test", "pdf")
    assert media == "application/pdf" and ext == "pdf"
    assert payload.startswith(b"%PDF-") and payload.rstrip().endswith(b"%%EOF")
    assert len(payload) > 900
    # the fallback renderer must never crash on characters outside latin-1
    assert Fpdf2Renderer().render("# ✓ done · café → next", "t").startswith(b"%PDF-")
    assert select_renderer() is not None


def test_export_endpoints_offer_md_html_and_pdf(client, llm):
    repo_id = _analyzed_repo(client)
    doc = _generate_doc(client, llm, repo_id, "readme", DOCS_OUTPUT)
    report = _generate_report(client, llm, scripted=NARRATIVE)
    for url in (f"/api/docs/{doc['id']}/export", f"/api/reports/{report['id']}/export"):
        md = client.get(f"{url}?format=md", headers=auth())
        assert md.status_code == 200 and md.headers["content-type"].startswith("text/markdown")
        assert "attachment;" in md.headers["content-disposition"]
        html = client.get(f"{url}?format=html", headers=auth())
        assert html.status_code == 200 and "<table>" in html.text
        pdf = client.get(f"{url}?format=pdf", headers=auth())
        assert pdf.status_code == 200 and pdf.content.startswith(b"%PDF-")
        assert pdf.headers["x-kio-pdf-engine"] in ("weasyprint", "fpdf2")
    assert (
        client.get(f"/api/docs/{doc['id']}/export?format=docx", headers=auth()).status_code == 422
    )


def test_html_export_is_self_contained():
    html = markdown_to_html("# Hi\n\nbody\n", "Title")
    assert (
        html.startswith("<!doctype html>") and "<style>" in html and "<title>Title</title>" in html
    )
    assert "http://" not in html and "https://" not in html  # no external assets


# ---- FR-E4: schedules -------------------------------------------------------------------------


def test_compute_next_run_is_the_next_occurrence_strictly_after_now():
    # Saturday 2026-09-05 12:00 UTC (weekday 5)
    now = datetime(2026, 9, 5, 12, 0, tzinfo=UTC)
    monday_7 = compute_next_run(now, day_of_week=0, hour_utc=7)
    assert monday_7 == datetime(2026, 9, 7, 7, 0, tzinfo=UTC) and monday_7.weekday() == 0
    # same weekday, later today
    assert compute_next_run(now, 5, 18) == datetime(2026, 9, 5, 18, 0, tzinfo=UTC)
    # same weekday, already passed today -> next week
    assert compute_next_run(now, 5, 9) == datetime(2026, 9, 12, 9, 0, tzinfo=UTC)
    # exactly now counts as passed
    assert compute_next_run(now, 5, 12, 0) == datetime(2026, 9, 12, 12, 0, tzinfo=UTC)
    # naive input is treated as UTC
    assert compute_next_run(datetime(2026, 9, 5, 12, 0), 0, 7) == monday_7


def test_schedule_crud_and_limits(client):
    connect_github(client)
    created = client.post(
        "/api/reports/schedules", headers=auth(), json={"day_of_week": 0, "hour_utc": 7}
    )
    assert created.status_code == 201, created.text
    s = created.json()
    assert s["enabled"] is True and s["day_of_week"] == 0 and s["hour_utc"] == 7
    assert datetime.fromisoformat(s["next_run_at"]).weekday() == 0
    assert datetime.fromisoformat(s["next_run_at"]) > datetime.now(UTC)

    listed = client.get("/api/reports/schedules", headers=auth()).json()
    assert [x["id"] for x in listed["items"]] == [s["id"]]
    assert listed["scheduler"] == "disabled"  # tests drive tick() directly

    updated = client.patch(
        f"/api/reports/schedules/{s['id']}", headers=auth(), json={"hour_utc": 9, "enabled": False}
    ).json()
    assert updated["hour_utc"] == 9 and updated["enabled"] is False

    for _ in range(4):
        client.post(
            "/api/reports/schedules", headers=auth(), json={"day_of_week": 1, "hour_utc": 8}
        )
    over = client.post(
        "/api/reports/schedules", headers=auth(), json={"day_of_week": 2, "hour_utc": 8}
    )
    assert over.status_code == 409

    assert client.delete(f"/api/reports/schedules/{s['id']}", headers=auth()).status_code == 204
    assert (
        client.patch(
            f"/api/reports/schedules/{s['id']}", headers=auth(), json={"hour_utc": 10}
        ).status_code
        == 404
    )


def test_schedules_are_private(client):
    connect_github(client)
    s = client.post(
        "/api/reports/schedules", headers=auth(), json={"day_of_week": 0, "hour_utc": 7}
    ).json()
    assert client.get("/api/reports/schedules", headers=auth("user:other")).json()["items"] == []
    assert (
        client.delete(f"/api/reports/schedules/{s['id']}", headers=auth("user:other")).status_code
        == 404
    )


def _scheduler(client, redis_factory=None) -> ReportScheduler:
    state = client.app.state
    return ReportScheduler(
        database=state.db,
        reports=state.report_service,
        runner=state.job_runner,
        redis_url="redis://fake" if redis_factory else None,
        redis_factory=redis_factory,
    )


class _FakeRedis:
    """Minimal SET NX EX behaviour, so lock contention is exercised without a real server."""

    def __init__(self, taken: bool = False) -> None:
        self.taken = taken
        self.keys: list[str] = []

    def set(self, key, value, nx=False, ex=None):
        self.keys.append(key)
        return not self.taken


def test_tick_fires_a_due_schedule_exactly_once(client, llm):
    _analyzed_repo(client)
    state = client.app.state
    scheduler = _scheduler(client)
    now = datetime(2026, 9, 7, 7, 0, tzinfo=UTC)  # a Monday
    with state.db.session_scope() as session:
        from app.models import User

        user = session.query(User).first()
        schedule = state.report_service.create_schedule(
            session, user, repo_id=None, day_of_week=0, hour_utc=7, now=now - timedelta(days=7)
        )
        sid = schedule.id

    # not due yet
    with state.db.session_scope() as session:
        assert scheduler.tick(session, now - timedelta(minutes=1)) == []

    llm.responses.append(NARRATIVE)
    with state.db.session_scope() as session:
        assert scheduler.tick(session, now) == [sid]
    # a second tick at the same moment must not double-fire
    with state.db.session_scope() as session:
        assert scheduler.tick(session, now) == []

    reports = client.get("/api/reports/weekly", headers=auth()).json()["items"]
    assert len(reports) == 1 and reports[0]["source"] == "scheduled"
    assert reports[0]["schedule_id"] == str(sid)

    listed = client.get("/api/reports/schedules", headers=auth()).json()["items"][0]
    assert (
        listed["last_status"] == "done" and listed["runs_total"] == 1 and listed["runs_failed"] == 0
    )
    assert datetime.fromisoformat(listed["next_run_at"]) == now + timedelta(days=7)


def test_tick_respects_a_redis_lock_held_elsewhere(client, llm):
    _analyzed_repo(client)
    state = client.app.state
    now = datetime(2026, 9, 7, 7, 0, tzinfo=UTC)
    with state.db.session_scope() as session:
        from app.models import User

        user = session.query(User).first()
        state.report_service.create_schedule(
            session, user, repo_id=None, day_of_week=0, hour_utc=7, now=now - timedelta(days=7)
        )

    held = _FakeRedis(taken=True)
    with state.db.session_scope() as session:
        assert _scheduler(client, lambda _url: held).tick(session, now) == []
    assert held.keys and held.keys[0].startswith("kio:sched:")
    assert client.get("/api/reports/weekly", headers=auth()).json()["items"] == []

    free = _FakeRedis(taken=False)
    llm.responses.append(NARRATIVE)
    with state.db.session_scope() as session:
        assert len(_scheduler(client, lambda _url: free).tick(session, now)) == 1
    assert len(client.get("/api/reports/weekly", headers=auth()).json()["items"]) == 1


def test_tick_skips_a_stale_slot_but_keeps_the_cadence(client, llm):
    _analyzed_repo(client)
    state = client.app.state
    scheduler = _scheduler(client)
    slot = datetime(2026, 9, 7, 7, 0, tzinfo=UTC)
    with state.db.session_scope() as session:
        from app.models import User

        user = session.query(User).first()
        state.report_service.create_schedule(
            session, user, repo_id=None, day_of_week=0, hour_utc=7, now=slot - timedelta(days=7)
        )
    # the worker was down for two days: the missed slot is not back-filled
    with state.db.session_scope() as session:
        assert scheduler.tick(session, slot + timedelta(days=2)) == []
    assert client.get("/api/reports/weekly", headers=auth()).json()["items"] == []
    listed = client.get("/api/reports/schedules", headers=auth()).json()["items"][0]
    assert datetime.fromisoformat(listed["next_run_at"]) > slot  # cadence moved on, no back-fill


def test_disabled_schedules_never_fire(client):
    _analyzed_repo(client)
    state = client.app.state
    now = datetime(2026, 9, 7, 7, 0, tzinfo=UTC)
    with state.db.session_scope() as session:
        from app.models import User

        user = session.query(User).first()
        schedule = state.report_service.create_schedule(
            session, user, repo_id=None, day_of_week=0, hour_utc=7, now=now - timedelta(days=7)
        )
        state.report_service.update_schedule(
            session, user, schedule, enabled=False, now=now - timedelta(days=7)
        )
    with state.db.session_scope() as session:
        assert _scheduler(client).tick(session, now) == []


@pytest.mark.parametrize("field,value", [("day_of_week", 7), ("hour_utc", 24), ("minute_utc", 60)])
def test_schedule_input_is_validated(client, field, value):
    connect_github(client)
    payload = {"day_of_week": 0, "hour_utc": 7, field: value}
    assert client.post("/api/reports/schedules", headers=auth(), json=payload).status_code == 422


def test_health_reports_the_pdf_engine_and_scheduler(client):
    checks = client.get("/healthz").json()["checks"]
    assert checks["pdf"] in ("weasyprint", "fpdf2")
    assert checks["scheduler"] == "disabled"  # scheduler_enabled=False in tests


def test_pdf_engine_selection_rejects_an_engine_that_cannot_render(monkeypatch):
    """WeasyPrint imports on hosts whose native libraries are only partly present. Selection
    proves the engine by rendering, and a render-time failure still returns a PDF (ADR-0008)."""
    from app.services.export import render as render_mod

    class Broken:
        name = "broken"

        def render(self, markdown: str, title: str) -> bytes:
            raise OSError("cannot load library 'libgobject-2.0-0'")

    assert render_mod._works(Broken()) is False
    assert render_mod._works(render_mod.Fpdf2Renderer()) is True

    monkeypatch.setattr(render_mod, "select_renderer", lambda: Broken())
    payload, media, ext = render_mod.export("# t\n\nbody\n", "t", "pdf")
    assert payload.startswith(b"%PDF-") and media == "application/pdf" and ext == "pdf"


def test_pdf_export_reports_503_when_no_engine_can_render(monkeypatch):
    from app.services.export import render as render_mod

    monkeypatch.setattr(render_mod, "select_renderer", lambda: None)
    with pytest.raises(DependencyUnavailable):
        render_mod.export("# t", "t", "pdf")
