from __future__ import annotations

from fastapi import APIRouter

from app.api.deps import CurrentUser, DbDep
from app.schemas import GitHubConnectionOut, MeResponse, UserOut

router = APIRouter(prefix="/api", tags=["me"])


@router.get("/me", response_model=MeResponse)
def me(user: CurrentUser, db: DbDep) -> MeResponse:
    connection = user.github_connection
    return MeResponse(
        user=UserOut.model_validate(user),
        github=GitHubConnectionOut.from_model(connection) if connection else None,
    )
