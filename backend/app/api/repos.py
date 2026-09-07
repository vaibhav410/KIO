from __future__ import annotations

import uuid
from collections import Counter

from fastapi import APIRouter, Query, Request, status

from app.api.deps import CurrentUser, DbDep, RepoServiceDep
from app.schemas import AvailableRepoOut, AvailableReposPage, ConnectRepoRequest, RepositoryOut
from app.schemas.analysis import AnalysisSummaryOut, JobOut
from app.schemas.review import HotspotOut, HotspotsOut, PullOut, RepoReviewRequest
from app.services.jobs import JobService
from app.services.repo_review import select_hotspots

router = APIRouter(prefix="/api/repos", tags=["repos"])


@router.get("", response_model=list[RepositoryOut])
def list_connected(user: CurrentUser, db: DbDep, repos: RepoServiceDep) -> list[RepositoryOut]:
    return [RepositoryOut.model_validate(r) for r in repos.list_connected(db, user)]


@router.get("/available", response_model=AvailableReposPage)
async def list_available(
    user: CurrentUser,
    db: DbDep,
    repos: RepoServiceDep,
    page: int = Query(default=1, ge=1),
    per_page: int = Query(default=50, ge=1, le=100),
) -> AvailableReposPage:
    result = await repos.list_available(db, user, page=page, per_page=per_page)
    return AvailableReposPage(
        items=[AvailableRepoOut(**vars(item)) for item in result.items],
        page=result.page,
        per_page=result.per_page,
        has_more=result.has_more,
    )


@router.post("", response_model=RepositoryOut, status_code=status.HTTP_201_CREATED)
async def connect(
    body: ConnectRepoRequest, user: CurrentUser, db: DbDep, repos: RepoServiceDep
) -> RepositoryOut:
    repo = await repos.connect(db, user, body.github_repo_id)
    return RepositoryOut.model_validate(repo)


@router.get("/{repo_id}", response_model=RepositoryOut)
def get_repo(
    repo_id: uuid.UUID, user: CurrentUser, db: DbDep, repos: RepoServiceDep
) -> RepositoryOut:
    return RepositoryOut.model_validate(repos.get(db, user, repo_id))


@router.delete("/{repo_id}", status_code=status.HTTP_204_NO_CONTENT)
def disconnect(repo_id: uuid.UUID, user: CurrentUser, db: DbDep, repos: RepoServiceDep) -> None:
    repos.disconnect(db, user, repo_id)


@router.post("/{repo_id}/analyze", response_model=JobOut, status_code=status.HTTP_202_ACCEPTED)
async def analyze_repo(
    repo_id: uuid.UUID, request: Request, user: CurrentUser, db: DbDep, repos: RepoServiceDep
) -> JobOut:
    """Queue repository analysis (FR-B1/B2). Idempotent while a job is already active."""
    repo = repos.get(db, user, repo_id)
    active = JobService.active_for_target(db, "repo_analysis", str(repo.id))
    if active is not None:
        return JobOut.from_model(active)
    job = JobService.create(
        db,
        user=user,
        kind="repo_analysis",
        target_type="repository",
        target_id=str(repo.id),
        message="queued",
    )
    repo.analysis_status = "queued"
    db.commit()
    analysis_service = request.app.state.analysis_service
    user_id, rid, jid = user.id, repo.id, job.id
    await request.app.state.job_runner.submit(
        job.id,
        lambda session: analysis_service.run(session, repo_id=rid, user_id=user_id, job_id=jid),
    )
    db.refresh(job)
    return JobOut.from_model(job)


@router.get("/{repo_id}/analysis", response_model=AnalysisSummaryOut)
def get_analysis(
    repo_id: uuid.UUID,
    user: CurrentUser,
    db: DbDep,
    repos: RepoServiceDep,
    full: bool = Query(default=False),
) -> AnalysisSummaryOut:
    repo = repos.get(db, user, repo_id)
    a = repo.analysis_json or {}
    tree = a.get("tree", [])
    roles = Counter(str(t.get("role", "source")) for t in tree)
    top: Counter[str] = Counter()
    for t in tree:
        top[str(t.get("path", "")).split("/", 1)[0]] += 1
    return AnalysisSummaryOut(
        repo_id=repo.id,
        status=repo.analysis_status,
        error=repo.analysis_error,
        ref=repo.analysis_ref,
        generated_at=a.get("generated_at"),
        last_synced_at=repo.last_synced_at,
        stats=a.get("stats"),
        test_command=a.get("test_command"),
        test_command_source=a.get("test_command_source"),
        key_files=list(a.get("key_files", [])),
        routes=list(a.get("routes", []))[:200],
        caps=a.get("caps"),
        roles=dict(roles),
        top_dirs=[{"path": p, "files": n} for p, n in top.most_common(12)],
        mind_map=repo.mind_map_data,
        analysis=a if full and a else None,
    )


@router.get("/{repo_id}/hotspots", response_model=HotspotsOut)
def repo_hotspots(
    repo_id: uuid.UUID, request: Request, user: CurrentUser, db: DbDep, repos: RepoServiceDep
) -> HotspotsOut:
    """Files an Auto repository review would read (deterministic, from analysis_json)."""
    repo = repos.get(db, user, repo_id)
    settings = request.app.state.settings
    items = select_hotspots(repo.analysis_json or {}, limit=settings.repo_review_max_files)
    return HotspotsOut(
        items=[HotspotOut(**h) for h in items], max_files=settings.repo_review_max_files
    )


@router.post("/{repo_id}/review", response_model=JobOut, status_code=status.HTTP_202_ACCEPTED)
async def review_repo(
    repo_id: uuid.UUID,
    body: RepoReviewRequest,
    request: Request,
    user: CurrentUser,
    db: DbDep,
    repos: RepoServiceDep,
) -> JobOut:
    """Queue a repository-level review draft (no PR needed). Always a draft; never posted."""
    repo = repos.get(db, user, repo_id)
    target = f"{repo.id}:repo"
    active = JobService.active_for_target(db, "repo_review", target)
    if active is not None:
        return JobOut.from_model(active)
    job = JobService.create(
        db, user=user, kind="repo_review", target_type="repo", target_id=target, message="queued"
    )
    scope = body.model_dump()
    reviews = request.app.state.review_service
    user_id, rid, jid = user.id, repo.id, job.id
    await request.app.state.job_runner.submit(
        job.id,
        lambda session: reviews.run_repo_review(
            session, repo_id=rid, user_id=user_id, scope=scope, job_id=jid
        ),
    )
    db.refresh(job)
    return JobOut.from_model(job)


@router.get("/{repo_id}/pulls", response_model=list[PullOut])
async def list_pulls(
    repo_id: uuid.UUID, request: Request, user: CurrentUser, db: DbDep, repos: RepoServiceDep
) -> list[PullOut]:
    """Open pull requests with the latest KIO review status per PR (review picker)."""
    repo = repos.get(db, user, repo_id)
    pulls = await repos.client_for(db, user).list_pulls(repo.full_name)
    reviews = request.app.state.review_service.list_for_user(db, user, repo.id)
    latest: dict[int, tuple[uuid.UUID, str]] = {}
    for rv in reviews:  # newest first
        latest.setdefault(rv.pr_number, (rv.id, rv.status))
    out: list[PullOut] = []
    for p in pulls:
        number = int(p.get("number", 0))
        rid, rstatus = latest.get(number, (None, None))
        out.append(
            PullOut(
                number=number,
                title=str(p.get("title") or ""),
                author=(p.get("user") or {}).get("login"),
                head_sha=(p.get("head") or {}).get("sha"),
                updated_at=p.get("updated_at"),
                html_url=p.get("html_url"),
                draft=bool(p.get("draft", False)),
                changed_files=p.get("changed_files"),
                latest_review_id=rid,
                latest_review_status=rstatus,
            )
        )
    return out
