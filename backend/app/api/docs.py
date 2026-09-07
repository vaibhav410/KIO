"""Documentation endpoints (FR-E1, FR-E3). Generation is always user-triggered."""

from __future__ import annotations

import uuid
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, Query, Request, Response, status

from app.api.deps import CurrentUser, DbDep
from app.schemas.analysis import JobOut
from app.schemas.docs import DocListOut, DocOut, GenerateDocsRequest
from app.services.docs.service import DocsService
from app.services.export.render import export, renderer_name, slugify
from app.services.jobs import JobService

router = APIRouter(prefix="/api/docs", tags=["docs"])


def get_docs_service(request: Request) -> DocsService:
    svc: DocsService = request.app.state.docs_service
    return svc


DocsDep = Annotated[DocsService, Depends(get_docs_service)]


@router.post("/generate", response_model=JobOut, status_code=status.HTTP_202_ACCEPTED)
async def generate(
    body: GenerateDocsRequest, request: Request, user: CurrentUser, db: DbDep, docs: DocsDep
) -> JobOut:
    """FR-E1: build a README or API reference from the stored analysis. Draft until approved."""
    target = f"{body.repo_id}:{body.kind}"
    active = JobService.active_for_target(db, "docs_generate", target)
    if active is not None:
        return JobOut.from_model(active)
    job = JobService.create(
        db, user=user, kind="docs_generate", target_type="repo", target_id=target, message="queued"
    )
    uid, rid, jid, kind = user.id, body.repo_id, job.id, body.kind
    await request.app.state.job_runner.submit(
        job.id,
        lambda session: docs.run_generate(session, repo_id=rid, user_id=uid, kind=kind, job_id=jid),
    )
    db.refresh(job)
    return JobOut.from_model(job)


@router.get("", response_model=DocListOut)
def list_docs(
    user: CurrentUser,
    db: DbDep,
    docs: DocsDep,
    repo_id: Annotated[uuid.UUID | None, Query()] = None,
) -> DocListOut:
    return DocListOut(items=[DocOut.from_model(d) for d in docs.list_for_user(db, user, repo_id)])


@router.get("/{doc_id}", response_model=DocOut)
def get_doc(doc_id: uuid.UUID, user: CurrentUser, db: DbDep, docs: DocsDep) -> DocOut:
    return DocOut.from_model(docs.get(db, user, doc_id), with_facts=True)


@router.post("/{doc_id}/approve", response_model=DocOut)
def approve_doc(doc_id: uuid.UUID, user: CurrentUser, db: DbDep, docs: DocsDep) -> DocOut:
    """The human gate: until this is called the document stays labelled AI-generated draft."""
    return DocOut.from_model(docs.approve(db, user, docs.get(db, user, doc_id)))


@router.delete("/{doc_id}", status_code=status.HTTP_204_NO_CONTENT)
def delete_doc(doc_id: uuid.UUID, user: CurrentUser, db: DbDep, docs: DocsDep) -> Response:
    docs.delete(db, user, docs.get(db, user, doc_id))
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.get("/{doc_id}/export")
def export_doc(
    doc_id: uuid.UUID,
    user: CurrentUser,
    db: DbDep,
    docs: DocsDep,
    format: Annotated[Literal["md", "html", "pdf"], Query()] = "pdf",
) -> Response:
    """FR-E3: Markdown, printable HTML, or PDF."""
    doc = docs.get(db, user, doc_id)
    payload, media_type, ext = export(doc.content_md, doc.title, format)
    name = f"kio-{doc.kind}-{slugify(doc.title)}.{ext}"
    return Response(
        content=payload,
        media_type=media_type,
        headers={
            "Content-Disposition": f'attachment; filename="{name}"',
            "X-KIO-Pdf-Engine": renderer_name(),
        },
    )
