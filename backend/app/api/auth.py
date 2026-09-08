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


#: Hosts only the machine itself can reach. A callback on one of these is unreachable from
#: any other device, which is the situation this guard exists for.
_LOOPBACK = frozenset({"localhost", "127.0.0.1", "::1", "0.0.0.0"})  # noqa: S104 - matched, not bound


def _reject_unreachable_callback(request: Request, settings: Settings) -> None:
    """Refuse only a connection the browser genuinely cannot complete.

    GitHub sends the browser to the OAuth app's registered callback. That works from any
    origin - a frontend on Vercel and a backend on Render are *always* different hosts, and
    that is the normal production shape. The one case that cannot work is a callback pointing
    at loopback: a phone, or any other device, cannot reach the developer's own machine.

    So the test is reachability, not host equality. An earlier version compared the two hosts
    and refused whenever they differed, which blocked every split deployment.
    """
    origin = (request.headers.get("origin") or "").rstrip("/")
    if not origin:
        return  # not a browser call we can judge; let it proceed
    browsing = urlsplit(origin).hostname
    callback = urlsplit(settings.github_redirect_uri)
    if not browsing or not callback.hostname:
        return
    if callback.hostname not in _LOOPBACK:
        return  # a routable callback works from anywhere
    if browsing in _LOOPBACK:
        return  # same machine: the loopback callback is reachable

    where = f"{callback.scheme}://{callback.netloc}".replace(":8000", ":3000")
    raise ConflictError(
        "This device cannot finish a GitHub connection: KIO is configured to complete it at "
        f"'{callback.hostname}', which only the machine running KIO can reach, but you are "
        f"using KIO on '{browsing}'. Connect GitHub once at {where} - the connection is "
        "stored against your KIO account, so this device is then connected too.",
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
