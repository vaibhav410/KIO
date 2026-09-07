"""FastAPI dependencies. Everything is resolved from app.state so tests can swap fakes."""

from __future__ import annotations

from collections.abc import Iterator
from typing import Annotated

from fastapi import Depends, Request
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from sqlalchemy.orm import Session

from app.core.auth import TokenVerifier
from app.core.config import Settings
from app.core.errors import UnauthorizedError
from app.models import User
from app.services import user_service
from app.services.github_oauth import GitHubOAuthService
from app.services.repo_service import RepoService

_bearer = HTTPBearer(auto_error=False)


def get_settings_dep(request: Request) -> Settings:
    settings: Settings = request.app.state.settings
    return settings


def get_db(request: Request) -> Iterator[Session]:
    yield from request.app.state.db.session()


def get_verifier(request: Request) -> TokenVerifier:
    verifier: TokenVerifier = request.app.state.token_verifier
    return verifier


def get_current_user(
    credentials: Annotated[HTTPAuthorizationCredentials | None, Depends(_bearer)],
    verifier: Annotated[TokenVerifier, Depends(get_verifier)],
    db: Annotated[Session, Depends(get_db)],
) -> User:
    if credentials is None or not credentials.credentials:
        raise UnauthorizedError("missing bearer token")
    claims = verifier.verify(credentials.credentials)
    return user_service.get_or_create_from_claims(db, claims)


def get_oauth_service(request: Request) -> GitHubOAuthService:
    service: GitHubOAuthService = request.app.state.github_oauth
    return service


def get_repo_service(request: Request) -> RepoService:
    service: RepoService = request.app.state.repo_service
    return service


SettingsDep = Annotated[Settings, Depends(get_settings_dep)]
DbDep = Annotated[Session, Depends(get_db)]
CurrentUser = Annotated[User, Depends(get_current_user)]
OAuthDep = Annotated[GitHubOAuthService, Depends(get_oauth_service)]
RepoServiceDep = Annotated[RepoService, Depends(get_repo_service)]
