from __future__ import annotations

import logging
import threading
import time

from fastapi import APIRouter, Request, Response

from app import __version__
from app.core.resilience import breakers
from app.schemas import HealthResponse
from app.services.export.render import renderer_name

log = logging.getLogger(__name__)
router = APIRouter(tags=["health"])

# Dependency pings (Neon + Upstash) cost ~1-2s of round trips from a laptop. The UI probes
# /healthz on every page load, so cache the *dependency* checks briefly; everything else
# (version, breakers) is always live. 10s is short enough that a recovery shows promptly.
CHECK_TTL_SECONDS = 10.0
_lock = threading.Lock()


def _check_redis(url: str | None) -> str:
    if not url:
        return "absent"
    try:
        import redis

        client = redis.Redis.from_url(url, socket_connect_timeout=2, socket_timeout=2)
        client.ping()
        return "ok"
    except Exception as exc:
        log.warning("redis ping failed: %s", type(exc).__name__)
        return "fail"


def _dependency_checks(request: Request, *, force: bool) -> dict[str, str]:
    state = request.app.state
    settings = state.settings
    now = time.monotonic()
    with _lock:
        cached: tuple[float, dict[str, str]] | None = getattr(state, "health_cache", None)
        if not force and cached is not None and now - cached[0] < CHECK_TTL_SECONDS:
            return dict(cached[1])
    checks = {
        "database": "ok" if request.app.state.db.ping() else "fail",
        "redis": _check_redis(settings.redis_url),
    }
    with _lock:
        # never cache a failure for long: a recovering dependency should be re-probed quickly
        ttl_ok = checks["database"] == "ok" and checks["redis"] != "fail"
        state.health_cache = (now if ttl_ok else now - CHECK_TTL_SECONDS + 2.0, checks)
    return dict(checks)


def _llm_status(request: Request) -> str:
    """The chain, annotated with the providers whose breaker is currently open.

    "groq(open)->openrouter" tells an operator at a glance that Groq is failing and requests
    are being served by OpenRouter - the difference between "the AI is down" and "the AI is
    fine, one provider is not".
    """
    provider = getattr(request.app.state, "llm_provider", None)
    if provider is None:
        return "unconfigured"
    chain = getattr(provider, "providers", None) or [provider]
    snapshot = breakers.snapshot()
    keys = {
        "groq": "llm",
        "gemini": "llm_gemini",
        "openrouter": "llm_openrouter",
        "aimlapi": "llm_aimlapi",
        "openai": "llm_openai",
    }
    parts = []
    for p in chain:
        state = snapshot.get(keys.get(p.name, ""), "")
        parts.append(f"{p.name}({state})" if state and state != "closed" else p.name)
    return "->".join(parts)


def _scheduler_status(request: Request) -> str:
    scheduler = getattr(request.app.state, "scheduler", None)
    return scheduler.status if scheduler is not None else "disabled"


@router.get("/healthz", response_model=HealthResponse)
def healthz(request: Request, response: Response, fresh: bool = False) -> HealthResponse:
    """Liveness + dependency status. `?fresh=1` bypasses the short cache (used by CI/keep-warm)."""
    settings = request.app.state.settings
    checks = {
        **_dependency_checks(request, force=fresh),
        "clerk": "configured" if settings.clerk_issuer else "unconfigured",
        "github_oauth": "configured"
        if request.app.state.github_oauth.configured
        else "unconfigured",
        "llm": _llm_status(request),
        "pdf": renderer_name(),
        "scheduler": _scheduler_status(request),
    }
    # Redis is optional (the scheduler uses it for locking); the database is not. A 503 here
    # is what a platform health check reads as "restart this service", so only a dependency
    # KIO genuinely cannot work without may return one. A Redis failure is still reported.
    degraded = checks["database"] == "fail" or checks["redis"] == "fail"
    if checks["database"] == "fail":
        response.status_code = 503
    return HealthResponse(
        status="degraded" if degraded else "ok",
        version=__version__,
        env=settings.app_env,
        checks=checks,
        breakers=breakers.snapshot(),
    )
