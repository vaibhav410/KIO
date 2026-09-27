"""FastAPI application factory. Routers = I/O only; services hold the logic."""

from __future__ import annotations

import logging
import uuid
from collections.abc import AsyncIterator, Awaitable, Callable
from contextlib import asynccontextmanager

import httpx
from fastapi import FastAPI, Request, Response
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse

from app import __version__
from app.ai import AIReviewer, GroqProvider, LLMProvider, OllamaProvider
from app.ai.fixer import AIFixer
from app.ai.provider import FallbackProvider
from app.ai.writer import AIWriter
from app.api import (
    auth,
    connections,
    contributions,
    deployments,
    docs,
    fixes,
    health,
    jobs,
    me,
    pr,
    public,
    pulls,
    reports,
    repos,
)
from app.core.auth import ClerkTokenVerifier, TokenVerifier, UnconfiguredVerifier
from app.core.config import Settings, get_settings
from app.core.crypto import TokenCipher, generate_key
from app.core.errors import KIOError
from app.core.logging import configure_logging
from app.core.resilience import breakers
from app.db import Database
from app.services.connections_service import ConnectionService
from app.services.connector_oauth import SlackOAuth, VercelOAuth
from app.services.context_engine.service import ContextEngineService
from app.services.contributions import GuidanceService
from app.services.deployment_analysis import DeploymentAnalysisService
from app.services.docs.service import DocsService
from app.services.fixes.service import FixService
from app.services.github_client import GitHubClientFactory
from app.services.github_oauth import GitHubOAuthService
from app.services.jobs import JobRunner, JobService, ThreadJobRunner
from app.services.public_repo_service import PublicRepoService
from app.services.pull_service import PullService
from app.services.repo_analyzer import RepositoryAnalysisService
from app.services.repo_service import RepoService
from app.services.reports.service import ReportService
from app.services.review_service import ReviewService
from app.services.scheduler import ReportScheduler

log = logging.getLogger(__name__)


def _build_cipher(settings: Settings) -> TokenCipher:
    if settings.token_encryption_key:
        return TokenCipher(settings.token_encryption_key)
    if settings.is_production:
        raise RuntimeError("TOKEN_ENCRYPTION_KEY is required in production")
    log.warning("TOKEN_ENCRYPTION_KEY unset - using an ephemeral key (dev only)")
    return TokenCipher(generate_key())


def _build_verifier(settings: Settings) -> TokenVerifier:
    if not settings.clerk_issuer:
        if settings.is_production:
            raise RuntimeError("CLERK_ISSUER is required in production")
        log.warning("CLERK_ISSUER unset - authenticated routes will return 503")
        return UnconfiguredVerifier()
    return ClerkTokenVerifier(
        issuer=settings.clerk_issuer,
        jwks_url=settings.clerk_jwks_url,
        authorized_parties=tuple(settings.allowed_origins),
    )


def _openai_compatible(
    settings: Settings, *, key: str, base_url: str, model: str, name: str, breaker_key: str
) -> LLMProvider:
    extra = (
        {"HTTP-Referer": settings.frontend_url, "X-Title": "KIO"} if name == "openrouter" else {}
    )
    return GroqProvider(
        key,
        base_url=base_url,
        default_model=model,
        timeout=settings.llm_timeout_seconds,
        breaker=breakers.get(
            breaker_key,
            failure_threshold=settings.llm_breaker_failure_threshold,
            recovery_timeout=settings.llm_breaker_recovery_seconds,
        ),
        name=name,
        extra_headers=extra,
    )


def _build_llm(settings: Settings) -> LLMProvider:
    """Build the provider chain in the configured order.

    Which providers exist is decided by which keys are set; the order they are tried in comes
    from `LLM_PROVIDER_ORDER`. That means a failing provider can be demoted or dropped from
    the hosting dashboard - an env change and a restart - with no code deploy.
    """
    ollama = OllamaProvider(
        base_url=settings.ollama_base_url, default_model=settings.ollama_review_model
    )
    if settings.llm_provider == "ollama":
        return ollama

    available: dict[str, LLMProvider] = {}
    if settings.groq_api_key:
        available["groq"] = _openai_compatible(
            settings,
            key=settings.groq_api_key,
            base_url=settings.groq_base_url,
            model=settings.groq_review_model,
            name="groq",
            breaker_key="llm",
        )
    if settings.openrouter_api_key:
        available["openrouter"] = _openai_compatible(
            settings,
            key=settings.openrouter_api_key,
            base_url=settings.openrouter_base_url,
            model=settings.openrouter_model,
            name="openrouter",
            breaker_key="llm_openrouter",
        )
    if settings.gemini_api_key:
        available["gemini"] = _openai_compatible(
            settings,
            key=settings.gemini_api_key,
            base_url=settings.gemini_base_url,
            model=settings.gemini_model,
            name="gemini",
            breaker_key="llm_gemini",
        )
    if settings.aimlapi_api_key:
        available["aimlapi"] = _openai_compatible(
            settings,
            key=settings.aimlapi_api_key,
            base_url=settings.aimlapi_base_url,
            model=settings.aimlapi_model,
            name="aimlapi",
            breaker_key="llm_aimlapi",
        )
    if settings.openai_api_key:
        available["openai"] = _openai_compatible(
            settings,
            key=settings.openai_api_key,
            base_url=settings.openai_base_url,
            model=settings.openai_model,
            name="openai",
            breaker_key="llm_openai",
        )
    if settings.llm_fallback_to_ollama:
        available["ollama"] = ollama

    chain = [available[name] for name in settings.llm_order if name in available]
    if not chain:
        log.warning("no LLM provider is configured - using Ollama at %s", settings.ollama_base_url)
        return ollama
    if len(chain) == 1:
        log.info("LLM provider: %s", chain[0].name)
        return chain[0]
    log.info("LLM chain: %s", " -> ".join(p.name for p in chain))
    return FallbackProvider(*chain)


def _verify_production_config(settings: Settings) -> None:
    """Refuse to boot on configuration that would run, but run wrongly.

    Each of these fails silently rather than loudly: SQLite on an ephemeral disk loses every
    row on the next restart, and a localhost frontend URL blocks the real site at CORS and
    sends the OAuth callback to a machine that is not there. Failing the deploy is far
    cheaper than discovering either in production.
    """
    problems: list[str] = []
    if settings.database_url.startswith("sqlite"):
        problems.append(
            "DATABASE_URL is unset, so the app would use SQLite on an ephemeral disk and lose "
            "all data on restart. Set the Neon connection string."
        )
    for name, value in (
        ("FRONTEND_URL", settings.frontend_url),
        ("GITHUB_REDIRECT_URI", settings.github_redirect_uri),
        # Optional: empty means the connector's Connect button is simply not offered.
        ("SLACK_REDIRECT_URI", settings.slack_redirect_uri),
        ("VERCEL_REDIRECT_URI", settings.vercel_redirect_uri),
    ):
        if "localhost" in value or "127.0.0.1" in value:
            problems.append(f"{name} still points at {value} - set the deployed URL.")
    if problems:
        raise RuntimeError(
            "Refusing to start with a development configuration in production:\n  - "
            + "\n  - ".join(problems)
        )


def create_app(
    settings: Settings | None = None,
    *,
    database: Database | None = None,
    token_verifier: TokenVerifier | None = None,
    github_transport: httpx.AsyncBaseTransport | None = None,
    job_runner: JobRunner | None = None,
    llm_provider: LLMProvider | None = None,
) -> FastAPI:
    settings = settings or get_settings()
    configure_logging(settings.log_level)
    if settings.is_production:
        _verify_production_config(settings)

    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncIterator[None]:
        log.info("kio backend %s starting (env=%s)", __version__, settings.app_env)
        try:
            with app.state.db.session_scope() as session:
                JobService.reconcile_orphans(session)
        except Exception:  # a degraded DB must not stop the app from booting
            log.warning("could not reconcile orphaned jobs at startup", exc_info=True)
        scheduler = getattr(app.state, "scheduler", None)
        if scheduler is not None:
            scheduler.start()
        yield
        if scheduler is not None:
            scheduler.stop()
        app.state.job_runner.shutdown()
        app.state.db.dispose()

    app = FastAPI(
        title="KIO API",
        version=__version__,
        docs_url="/docs" if not settings.is_production else None,
        lifespan=lifespan,
    )

    cipher = _build_cipher(settings)
    factory = GitHubClientFactory(settings, transport=github_transport)
    app.state.settings = settings
    app.state.db = database or Database(settings)
    app.state.cipher = cipher
    app.state.token_verifier = token_verifier or _build_verifier(settings)
    app.state.github_factory = factory
    app.state.github_oauth = GitHubOAuthService(
        settings, cipher, factory, transport=github_transport
    )
    app.state.repo_service = RepoService(cipher, factory)
    app.state.connection_service = ConnectionService(cipher)
    # OAuth install flows for the connectors (ADR-0015). Unconfigured ones stay registered
    # and report configured=False, so the UI can say so instead of offering a dead button.
    app.state.connector_oauth = {
        "slack": SlackOAuth(settings, cipher, app.state.connection_service),
        "vercel": VercelOAuth(settings, cipher, app.state.connection_service),
    }
    app.state.public_service = PublicRepoService(settings, factory)
    app.state.analysis_service = RepositoryAnalysisService(settings, cipher, factory)
    app.state.context_engine = ContextEngineService(settings, app.state.repo_service)
    app.state.job_runner = job_runner or ThreadJobRunner(app.state.db, workers=settings.job_workers)
    provider = llm_provider or _build_llm(settings)
    app.state.llm_provider = provider
    reviewer = AIReviewer(provider, model=None, max_findings=settings.review_max_findings)
    app.state.review_service = ReviewService(
        app.state.repo_service, app.state.context_engine, reviewer, settings
    )

    app.add_middleware(
        CORSMiddleware,
        allow_origins=settings.allowed_origins,
        allow_credentials=True,
        allow_methods=["GET", "POST", "PUT", "PATCH", "DELETE", "OPTIONS"],
        allow_headers=["Authorization", "Content-Type"],
    )

    @app.middleware("http")
    async def request_id_middleware(
        request: Request, call_next: Callable[[Request], Awaitable[Response]]
    ) -> Response:
        request_id = request.headers.get("X-Request-Id") or uuid.uuid4().hex[:16]
        request.state.request_id = request_id
        response = await call_next(request)
        response.headers["X-Request-Id"] = request_id
        return response

    @app.exception_handler(KIOError)
    async def kio_error_handler(request: Request, exc: KIOError) -> JSONResponse:
        headers = {}
        retry_after = exc.details.get("retry_after_seconds")
        if retry_after is not None:
            headers["Retry-After"] = str(int(retry_after) + 1)
        return JSONResponse(status_code=exc.status_code, content=exc.to_payload(), headers=headers)

    @app.exception_handler(RequestValidationError)
    async def validation_handler(request: Request, exc: RequestValidationError) -> JSONResponse:
        return JSONResponse(
            status_code=422,
            content={
                "error": {
                    "code": "validation_failed",
                    "message": "request validation failed",
                    "details": {"errors": exc.errors()},
                }
            },
        )

    @app.exception_handler(Exception)
    async def unhandled_handler(request: Request, exc: Exception) -> JSONResponse:
        log.exception(
            "unhandled error", extra={"request_id": getattr(request.state, "request_id", None)}
        )
        return JSONResponse(
            status_code=500,
            content={"error": {"code": "internal_error", "message": "unexpected server error"}},
        )

    app.state.pull_service = PullService(app.state.repo_service, app.state.review_service)
    writer = AIWriter(
        provider, model=settings.groq_fast_model if settings.llm_provider == "groq" else None
    )
    app.state.docs_service = DocsService(app.state.repo_service, writer)
    app.state.guidance_service = GuidanceService(settings, app.state.public_service, writer)
    app.state.deployment_analysis_service = DeploymentAnalysisService(
        app.state.connection_service, writer
    )
    app.state.report_service = ReportService(
        app.state.repo_service,
        writer,
        connections=app.state.connection_service,
        frontend_url=settings.frontend_url,
    )
    app.state.fix_service = FixService(
        settings,
        app.state.repo_service,
        app.state.review_service,
        AIFixer(
            provider, model=settings.groq_review_model if settings.llm_provider == "groq" else None
        ),
    )

    app.state.scheduler = (
        ReportScheduler(
            database=app.state.db,
            reports=app.state.report_service,
            runner=app.state.job_runner,
            redis_url=settings.redis_url,
            tick_seconds=settings.scheduler_tick_seconds,
        )
        if settings.scheduler_enabled
        else None
    )

    app.include_router(health.router)
    app.include_router(connections.router)
    app.include_router(deployments.router)
    app.include_router(me.router)
    app.include_router(auth.router)
    app.include_router(repos.router)
    app.include_router(public.router)
    app.include_router(contributions.router)
    app.include_router(jobs.router)
    app.include_router(pr.router)
    app.include_router(pulls.router)
    app.include_router(fixes.router)
    app.include_router(docs.router)
    app.include_router(reports.router)
    return app


app = create_app()
