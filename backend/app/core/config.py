"""Environment-driven settings. Model ids and provider choices live here, never in code."""

from __future__ import annotations

from functools import lru_cache
from typing import ClassVar, Literal

from pydantic import Field, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", env_file_encoding="utf-8", extra="ignore")

    app_env: Literal["development", "test", "production"] = "development"
    log_level: str = "INFO"
    frontend_url: str = "http://localhost:3000"
    #: Extra browser origins allowed to call the API and to hold a Clerk session, comma
    #: separated. Its only intended use is testing the dev server from another device on the
    #: LAN (`http://192.168.x.x:3000`); production runs with this empty.
    cors_extra_origins: str = ""

    # Data stores
    database_url: str = "sqlite+pysqlite:///./kio_dev.db"
    redis_url: str | None = None

    # Clerk - user authentication (login/session). GitHub OAuth is repo-connection only.
    clerk_issuer: str = ""
    clerk_secret_key: str = ""

    # GitHub OAuth app - repository access tokens
    github_client_id: str = ""
    github_client_secret: str = ""
    github_redirect_uri: str = "http://localhost:8000/api/auth/github/callback"
    github_oauth_scopes: str = "repo read:user read:org"
    github_api_base_url: str = "https://api.github.com"
    github_oauth_base_url: str = "https://github.com"
    # Optional read-only token for the PUBLIC explorer (anonymous 60/h -> 5000/h).
    github_server_token: str = ""

    # Slack app - OAuth v2 install for the Slack connector (ADR-0015). Empty = not offered.
    # SLACK_REDIRECT_URI must match a Redirect URL in the Slack app exactly, and be HTTPS.
    slack_client_id: str = ""
    slack_client_secret: str = ""
    slack_redirect_uri: str = ""
    # chat:write.public lets KIO post to any public channel without being invited first;
    # channels:read is what lists them. Nothing here reads messages.
    slack_oauth_scopes: str = "chat:write,chat:write.public,channels:read"

    # Vercel integration - "external installation" OAuth for the Vercel connector
    # (ADR-0015). Empty = not offered. The slug is the integration's URL slug in Vercel.
    vercel_client_id: str = ""
    vercel_client_secret: str = ""
    vercel_redirect_uri: str = ""
    vercel_integration_slug: str = ""

    # Open-source explorer (FR-F1..F4)
    public_cache_ttl_hours: int = Field(default=24, ge=1)
    public_max_files: int = Field(default=10_000, ge=100)
    public_fresh_analyses_per_hour: int = Field(default=12, ge=1)
    #: Guidance is unauthenticated and spends model tokens, so it gets its own ceiling.
    public_guidance_per_hour: int = Field(default=30, ge=1)

    # Repository analyzer (FR-B1..B3) + Context Engine (FR-C5)
    analysis_max_files: int = Field(default=10_000, ge=100)
    analysis_max_archive_bytes: int = Field(default=80_000_000, ge=1_000_000)
    analysis_max_file_bytes: int = Field(default=300_000, ge=10_000)
    analysis_json_max_bytes: int = Field(default=2_000_000, ge=100_000)
    # Sized for Groq's free tier (8K tokens per request): ~1K system + diff + context + 1.5K reply
    context_token_budget: int = Field(default=2_000, ge=300)
    diff_token_budget: int = Field(default=2_000, ge=300)
    job_workers: int = Field(default=2, ge=1)

    # Secrets at rest
    token_encryption_key: str = ""

    # LLM (Phase 2+) - ids in config, never in code
    llm_provider: Literal["groq", "ollama"] = "groq"
    #: Order to try LLM providers in, comma separated, e.g. "openrouter,groq,aimlapi".
    #: A provider left out of the list is not used even if its key is set, so a bad provider
    #: can be demoted or disabled from the hosting dashboard without a code deploy. Empty
    #: means the built-in order. Unknown names are ignored.
    llm_provider_order: str = ""
    groq_api_key: str = ""
    groq_review_model: str = "openai/gpt-oss-120b"
    groq_fast_model: str = "openai/gpt-oss-20b"
    groq_base_url: str = "https://api.groq.com/openai/v1"
    ollama_base_url: str = "http://localhost:11434"
    ollama_review_model: str = "qwen2.5-coder:14b"
    llm_fallback_to_ollama: bool = False
    # Optional OpenAI-compatible fallbacks, tried in order after Groq (keys server-only)
    openrouter_api_key: str = ""
    openrouter_base_url: str = "https://openrouter.ai/api/v1"
    openrouter_model: str = "openrouter/free"  # routes to an available :free model
    aimlapi_api_key: str = ""
    aimlapi_base_url: str = "https://api.aimlapi.com/v1"
    aimlapi_model: str = "openai/gpt-oss-120b"
    #: Google Gemini through its OpenAI-compatible endpoint, so it reuses the same client and
    #: adds no dependency. Free tier, which is why it sits above the paid providers.
    gemini_api_key: str = ""
    gemini_base_url: str = "https://generativelanguage.googleapis.com/v1beta/openai"
    #: gemini-2.0-flash was retired (404). Model ids are config, never code - ADR-0004.
    gemini_model: str = "gemini-2.5-flash"
    #: OpenAI. Paid - it is inert unless a key is set, and KIO never requires it (ADR-0012).
    openai_api_key: str = ""
    openai_base_url: str = "https://api.openai.com/v1"
    openai_model: str = "gpt-4o-mini"
    llm_timeout_seconds: float = Field(default=60.0, gt=0)
    llm_breaker_failure_threshold: int = Field(default=4, ge=1)
    llm_breaker_recovery_seconds: float = Field(default=45.0, gt=0)
    review_max_findings: int = Field(default=12, ge=1)
    static_checks_enabled: bool = True
    static_max_findings: int = Field(default=20, ge=1, le=100)
    static_max_files: int = Field(default=10, ge=1, le=40)

    # Fix pipeline + sandbox (AI Engine Spec 4.1) - the repo's own test command, empty env
    sandbox_root: str = ""  # empty = system temp
    sandbox_timeout_seconds: float = Field(default=300.0, gt=0)
    sandbox_install_timeout_seconds: float = Field(default=600.0, gt=0)
    sandbox_output_cap_bytes: int = Field(default=1_000_000, ge=10_000)
    sandbox_install_deps: bool = True
    # ADR-0006 kill switch: when false every GitHub write endpoint answers 409
    github_writes_enabled: bool = True

    # Docs, reports and the Redis-backed report scheduler (FR-E)
    scheduler_enabled: bool = True
    scheduler_tick_seconds: float = Field(default=60.0, ge=5.0)
    repo_review_max_files: int = Field(default=12, ge=1, le=40)
    repo_review_max_chunks: int = Field(default=4, ge=1, le=10)
    repo_review_max_file_bytes: int = Field(default=60_000, ge=1_000)

    # Resilience knobs
    db_retry_attempts: int = Field(default=4, ge=1)
    db_breaker_failure_threshold: int = Field(default=5, ge=1)
    db_breaker_recovery_seconds: float = Field(default=20.0, gt=0)
    github_breaker_failure_threshold: int = Field(default=5, ge=1)
    github_breaker_recovery_seconds: float = Field(default=30.0, gt=0)

    #: The order providers are tried in when `llm_provider_order` is unset.
    #: Free-tier providers only. A *paid* provider is never used just because its key is
    #: present - OPENAI_API_KEY in particular is commonly set machine-wide, and picking it up
    #: silently would bill the user for every review. Name it in LLM_PROVIDER_ORDER to opt in.
    DEFAULT_LLM_ORDER: ClassVar[tuple[str, ...]] = ("groq", "gemini", "openrouter", "ollama")
    #: Selectable by name, but never enabled by default: these cost money per call.
    PAID_PROVIDERS: ClassVar[frozenset[str]] = frozenset({"openai", "aimlapi"})

    @property
    def llm_order(self) -> list[str]:
        """Provider names to try, in order. Unknown names are dropped, duplicates collapse."""
        selectable = set(self.DEFAULT_LLM_ORDER) | self.PAID_PROVIDERS
        raw = [n.strip().lower() for n in self.llm_provider_order.split(",") if n.strip()]
        known = [n for n in raw if n in selectable]
        return list(dict.fromkeys(known)) or list(self.DEFAULT_LLM_ORDER)

    @property
    def allowed_origins(self) -> list[str]:
        """Browser origins the API trusts: the frontend, plus any explicit LAN extras.

        Never a wildcard - each origin has to be named, and blanks are dropped.
        """
        extra = [o.strip().rstrip("/") for o in self.cors_extra_origins.split(",") if o.strip()]
        return list(dict.fromkeys([self.frontend_url.rstrip("/"), *extra]))

    @field_validator(
        "slack_client_id",
        "slack_client_secret",
        "slack_redirect_uri",
        "slack_oauth_scopes",
        "vercel_client_id",
        "vercel_client_secret",
        "vercel_redirect_uri",
        "vercel_integration_slug",
        mode="before",
    )
    @classmethod
    def _strip_pasted_whitespace(cls, value: object) -> object:
        """Dashboards keep the newline a paste often carries. For a redirect URI that is fatal:
        the provider compares it byte for byte, so `.../callback\n` never matches - found in
        production, where Slack rejected an otherwise correct SLACK_REDIRECT_URI."""
        return value.strip() if isinstance(value, str) else value

    @field_validator("clerk_issuer", "frontend_url", "github_api_base_url", "github_oauth_base_url")
    @classmethod
    def _strip_trailing_slash(cls, value: str) -> str:
        return value.rstrip("/")

    @field_validator("database_url", mode="before")
    @classmethod
    def _normalize_database_url(cls, value: object) -> object:
        # `DATABASE_URL=` in a .env file must fall back to the sqlite default, not "".
        if isinstance(value, str) and not value.strip():
            return cls.model_fields["database_url"].default
        if isinstance(value, str):
            url = value.strip().strip("\"'")
            # Neon/Heroku-style URLs use `postgres://` or `postgresql://`; we ship psycopg 3.
            if url.startswith("postgres://"):
                url = "postgresql+psycopg://" + url[len("postgres://") :]
            elif url.startswith("postgresql://"):
                url = "postgresql+psycopg://" + url[len("postgresql://") :]
            return url
        return value

    @field_validator("redis_url", mode="before")
    @classmethod
    def _normalize_redis_url(cls, value: object) -> object:
        if not isinstance(value, str):
            return value
        url = value.strip().strip("\"'")
        if not url:
            return None
        if not url.startswith(("redis://", "rediss://", "unix://")):
            # e.g. a pasted `redis-cli` command or a bare host - refuse rather than fail /healthz
            raise ValueError(
                "REDIS_URL must be a redis:// or rediss:// URL "
                "(Upstash: copy the 'Redis URL', not the CLI command)"
            )
        return url

    @property
    def clerk_jwks_url(self) -> str:
        return f"{self.clerk_issuer}/.well-known/jwks.json" if self.clerk_issuer else ""

    @property
    def is_postgres(self) -> bool:
        return self.database_url.startswith("postgresql")

    @property
    def is_production(self) -> bool:
        return self.app_env == "production"


@lru_cache
def get_settings() -> Settings:
    return Settings()
