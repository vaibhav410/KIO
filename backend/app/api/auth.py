"""GitHub repository connection (FR-A2/A3). Login itself is Clerk - see core/auth.py."""

from __future__ import annotations

import logging
from urllib.parse import urlencode, urlsplit

from fastapi import APIRouter, Query, Request, status
from fastapi.responses import RedirectResponse

from app.api.deps import CurrentUser, DbDep, OAuthDep, SettingsDep
from app.core.config import Settings
from app.core.errors import ConflictError, KIOError
from app.schemas import AuthorizeUrlResponse
from app.services.github_oauth import GitHubOAuthService

log = logging.getLogger(__name__)
router = APIRouter(prefix="/api/auth", tags=["auth"])


def _return_origin(request: Request, settings: Settings) -> str | None:
    """Where to send the browser after GitHub redirects back.

    Whichever allowed origin started the flow is where it should finish - otherwise a phone
    on `http://192.168.x.x:3000` is sent to `localhost:3000`, which on a phone means the
    phone itself. Only origins already on the CORS allow-list are honoured, so this can
    never become an open redirect.
    """
    origin = request.headers.get("origin") or ""
    if not origin and request.headers.get("referer"):
        parts = urlsplit(request.headers["referer"])
        origin = f"{parts.scheme}://{parts.netloc}" if parts.scheme and parts.netloc else ""
    origin = origin.rstrip("/")
    return origin if origin and origin in settings.allowed_origins else None


def _reject_unreachable_callback(request: Request, settings: Settings) -> None:
    """Refuse a connection GitHub or the browser cannot possibly complete.

    A GitHub OAuth App has exactly one registered callback URL, and GitHub refuses any
    redirect_uri on a different host ("The redirect_uri is not associated with this
    application"). So when KIO is opened from a host the callback does not point at - a phone
    on the LAN, typically - the flow is doomed before it starts. Saying so here is far better
    than handing the user GitHub's security warning, especially because the connection is
    stored per account: doing it once from the callback's own host is all that is needed.
    """
    origin = (request.headers.get("origin") or "").rstrip("/")
    if not origin:
        return  # not a browser call we can judge; let it proceed
    browsing = urlsplit(origin).hostname
    callback = urlsplit(settings.github_redirect_uri)
    if not browsing or not callback.hostname or browsing == callback.hostname:
        return
    where = f"{callback.scheme}://{callback.netloc}".replace(":8000", ":3000")
    raise ConflictError(
        "GitHub will not finish a connection started from this address. Its OAuth app is "
        f"registered to call back to '{callback.hostname}', but you are using KIO on "
        f"'{browsing}'. Connect GitHub once at {where} - the connection is stored against "
        "your KIO account, so this device is then connected too, with nothing to do here.",
        details={
            "browsing_host": browsing,
            "callback_url": settings.github_redirect_uri,
            "connect_from": where,
        },
    )


@router.get("/github", response_model=AuthorizeUrlResponse)
def start_github_connect(
    request: Request, user: CurrentUser, oauth: OAuthDep, settings: SettingsDep
) -> AuthorizeUrlResponse:
    """Return the GitHub authorize URL bound to the current KIO user (signed state)."""
    _reject_unreachable_callback(request, settings)
    return AuthorizeUrlResponse(
        authorize_url=oauth.authorize_url(user, return_to=_return_origin(request, settings))
    )


def _callback_base(oauth: GitHubOAuthService, settings: Settings, state: str | None) -> str:
    """The origin to return the browser to: the one that started the flow, if it is still
    allowed, otherwise the configured frontend. A bad or expired state falls back rather
    than failing - the user should land on a page that explains what happened."""
    if state:
        try:
            recorded = oauth.state_codec.return_to(state)
        except KIOError:
            recorded = None
        if recorded and recorded in settings.allowed_origins:
            return recorded
    return settings.frontend_url.rstrip("/")


@router.get("/github/callback", include_in_schema=False)
async def github_callback(
    db: DbDep,
    oauth: OAuthDep,
    settings: SettingsDep,
    code: str | None = Query(default=None),
    state: str | None = Query(default=None),
    error: str | None = Query(default=None),
) -> RedirectResponse:
    """Browser redirect from GitHub. No Clerk token here - identity comes from signed state."""
    target = f"{_callback_base(oauth, settings, state)}/settings/integrations"
    if error or not code or not state:
        reason = error or "missing_code"
        return RedirectResponse(f"{target}?{urlencode({'github': 'error', 'reason': reason})}")
    try:
        await oauth.complete(db, state=state, code=code)
    except KIOError as exc:
        log.warning("github oauth callback failed: %s", exc.code)
        return RedirectResponse(f"{target}?{urlencode({'github': 'error', 'reason': exc.code})}")
    return RedirectResponse(f"{target}?github=connected")


@router.delete("/github", status_code=status.HTTP_204_NO_CONTENT)
def disconnect_github(user: CurrentUser, db: DbDep, oauth: OAuthDep) -> None:
    oauth.disconnect(db, user)
