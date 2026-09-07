"""Provider chain: Groq -> OpenRouter -> AIMLAPI -> Ollama, and 413 semantics."""

from __future__ import annotations

import asyncio

import pytest

from app.ai.provider import FakeProvider, FallbackProvider, LLMRequestTooLarge
from app.core.errors import DependencyUnavailable

MSG = [{"role": "user", "content": "hi"}]


@pytest.mark.asyncio
async def test_chain_walks_to_first_healthy_provider():
    a = FakeProvider(name="groq", fail_with=DependencyUnavailable("groq 503"))
    b = FakeProvider(name="openrouter", fail_with=DependencyUnavailable("openrouter 402"))
    c = FakeProvider(name="aimlapi", responses=[{"ok": True}])
    chain = FallbackProvider(a, b, c)
    assert chain.name == "groq->openrouter->aimlapi"
    res = await chain.complete(MSG)
    assert res.provider == "aimlapi"
    assert len(a.calls) == len(b.calls) == len(c.calls) == 1


@pytest.mark.asyncio
async def test_size_rejection_is_not_final_when_a_later_provider_accepts():
    a = FakeProvider(name="groq", fail_with=LLMRequestTooLarge(limit=8000, requested=12000))
    b = FakeProvider(name="openrouter", responses=[{"ok": True}])
    res = await FallbackProvider(a, b).complete(MSG)
    assert res.provider == "openrouter"


@pytest.mark.asyncio
async def test_all_down_reraises_size_error_so_caller_can_shrink():
    a = FakeProvider(name="groq", fail_with=LLMRequestTooLarge(limit=8000, requested=12000))
    b = FakeProvider(name="openrouter", fail_with=DependencyUnavailable("down"))
    with pytest.raises(LLMRequestTooLarge) as exc:
        await FallbackProvider(a, b).complete(MSG)
    assert exc.value.limit == 8000


@pytest.mark.asyncio
async def test_all_down_without_size_error_raises_last_error():
    a = FakeProvider(name="groq", fail_with=DependencyUnavailable("groq down"))
    b = FakeProvider(name="ollama", fail_with=DependencyUnavailable("ollama down"))
    with pytest.raises(DependencyUnavailable) as exc:
        await FallbackProvider(a, b).complete(MSG)
    assert "ollama" in exc.value.message


def test_builder_assembles_chain_from_settings(settings):
    from app.main import _build_llm

    s = settings.model_copy(
        update={
            "groq_api_key": "gsk_test",
            "openrouter_api_key": "sk-or-test",
            "aimlapi_api_key": "aiml-test",
            "llm_fallback_to_ollama": True,
        }
    )
    provider = _build_llm(s)
    # aimlapi is paid, so it is not in the default order even with a key set
    assert provider.name == "groq->openrouter->ollama"
    only_groq = _build_llm(settings.model_copy(update={"groq_api_key": "gsk_test"}))
    assert only_groq.name == "groq"


def test_provider_order_is_configurable_without_a_code_change() -> None:
    """A failing provider must be demotable or removable from the hosting dashboard, because
    a deployed instance cannot wait for a code deploy to stop calling a broken API."""
    from app.core.config import Settings
    from app.main import _build_llm

    keys = dict(groq_api_key="g", openrouter_api_key="o", gemini_api_key="k")

    default = _build_llm(Settings(_env_file=None, **keys))
    assert [p.name for p in default.providers] == ["groq", "gemini", "openrouter"]

    # Groq is misbehaving: promote OpenRouter, keep Groq as a backstop.
    promoted = _build_llm(Settings(_env_file=None, llm_provider_order="openrouter,groq", **keys))
    assert [p.name for p in promoted.providers] == ["openrouter", "groq"]

    # Groq is down entirely: drop it, even though its key is still configured.
    without = _build_llm(Settings(_env_file=None, llm_provider_order="gemini,openrouter", **keys))
    assert [p.name for p in without.providers] == ["gemini", "openrouter"]
    assert all(p.name != "groq" for p in without.providers)

    # A single surviving provider is used directly rather than wrapped in a chain.
    only = _build_llm(Settings(_env_file=None, llm_provider_order="gemini", **keys))
    assert only.name == "gemini"


def test_health_names_the_provider_whose_breaker_is_open() -> None:
    """ "The AI is down" and "one provider is down" are different incidents, and an operator
    reading /healthz needs to tell them apart."""
    from types import SimpleNamespace

    from app.api.health import _llm_status
    from app.core.resilience import breakers

    chain = FallbackProvider(
        FakeProvider(name="groq"), FakeProvider(name="openrouter"), FakeProvider(name="aimlapi")
    )
    request = SimpleNamespace(app=SimpleNamespace(state=SimpleNamespace(llm_provider=chain)))

    assert _llm_status(request) == "groq->openrouter->aimlapi"

    groq_breaker = breakers.get("llm")
    for _ in range(groq_breaker.failure_threshold):
        groq_breaker.record_failure()

    # the chain still serves requests - through OpenRouter - and says which one is failing
    assert _llm_status(request) == "groq(open)->openrouter->aimlapi"


def test_gemini_and_openai_join_the_chain_only_when_their_key_is_set() -> None:
    """Both reuse the OpenAI-compatible client, so neither adds a dependency. Neither may
    appear in the chain without an explicit key - OpenAI in particular is paid, and KIO must
    never require a paid service (CLAUDE.md invariant 4, ADR-0012)."""
    from app.core.config import Settings
    from app.main import _build_llm

    only_free = _build_llm(Settings(_env_file=None, groq_api_key="g"))
    assert only_free.name == "groq", "no key, no provider - the chain stays free-tier"

    with_gemini = _build_llm(Settings(_env_file=None, groq_api_key="g", gemini_api_key="k"))
    assert [p.name for p in with_gemini.providers] == ["groq", "gemini"]

    # A paid key alone must never enable a paid provider: OPENAI_API_KEY is commonly set
    # machine-wide, and picking it up silently would bill the user for every review.
    with_paid_key = _build_llm(
        Settings(
            _env_file=None,
            groq_api_key="g",
            gemini_api_key="k",
            openrouter_api_key="o",
            openai_api_key="p",
        )
    )
    assert [p.name for p in with_paid_key.providers] == ["groq", "gemini", "openrouter"]
    assert all(p.name != "openai" for p in with_paid_key.providers)

    # It is used only when named explicitly.
    opted_in = _build_llm(
        Settings(
            _env_file=None,
            groq_api_key="g",
            openai_api_key="p",
            llm_provider_order="groq,openai",
        )
    )
    assert [p.name for p in opted_in.providers] == ["groq", "openai"]

    # and the order knob still wins over the default
    reordered = _build_llm(
        Settings(
            _env_file=None,
            groq_api_key="g",
            gemini_api_key="k",
            openai_api_key="p",
            llm_provider_order="gemini,openai",
        )
    )
    assert [p.name for p in reordered.providers] == ["gemini", "openai"]
    assert all(p.name != "groq" for p in reordered.providers)


def test_each_provider_gets_its_own_circuit_breaker() -> None:
    """A shared breaker would let one dead provider trip the others out of the chain."""
    from app.core.config import Settings
    from app.main import _build_llm

    chain = _build_llm(
        Settings(
            _env_file=None,
            groq_api_key="g",
            gemini_api_key="k",
            openrouter_api_key="o",
            aimlapi_api_key="a",
            openai_api_key="p",
            llm_provider_order="groq,gemini,openrouter,aimlapi,openai",
        )
    )
    breaker_ids = {id(p._breaker) for p in chain.providers}
    assert len(breaker_ids) == len(chain.providers), "providers must not share a breaker"


# ---- Gemini as a configured fallback (ADR-0012) ---------------------------------------------


def test_gemini_key_is_read_from_the_environment(monkeypatch: pytest.MonkeyPatch) -> None:
    """B: the key comes from GEMINI_API_KEY, never from code, and never appears in the name."""
    from app.core.config import Settings
    from app.main import _build_llm

    monkeypatch.setenv("GEMINI_API_KEY", "gemini-secret-value")
    settings = Settings(_env_file=None, llm_provider_order="gemini")
    assert settings.gemini_api_key == "gemini-secret-value"

    provider = _build_llm(settings)
    assert provider.name == "gemini"
    assert "gemini-secret-value" not in provider.name
    assert "gemini-secret-value" not in repr(settings.llm_order)


def test_gemini_is_not_initialised_when_left_out_of_the_order() -> None:
    """C: a key present is not consent - only LLM_PROVIDER_ORDER decides."""
    from app.core.config import Settings
    from app.main import _build_llm

    keys = dict(openrouter_api_key="o", groq_api_key="g", gemini_api_key="k")
    chain = _build_llm(Settings(_env_file=None, llm_provider_order="openrouter,groq", **keys))
    assert [p.name for p in chain.providers] == ["openrouter", "groq"]
    assert all(p.name != "gemini" for p in chain.providers)


def test_gemini_serves_after_openrouter_and_groq_fail() -> None:
    """D: the production chain openrouter -> groq -> gemini, exercised without a real call."""
    openrouter = FakeProvider(name="openrouter", fail_with=DependencyUnavailable("down"))
    groq = FakeProvider(name="groq", fail_with=DependencyUnavailable("down"))
    gemini = FakeProvider(name="gemini", responses=[{"summary": "reviewed by gemini"}])

    chain = FallbackProvider(openrouter, groq, gemini)
    assert chain.name == "openrouter->groq->gemini"

    res = asyncio.run(chain.complete([{"role": "user", "content": "review"}]))
    assert res.provider == "gemini"
    assert "reviewed by gemini" in res.text
    assert len(openrouter.calls) == 1 and len(groq.calls) == 1, "both were tried first"


def test_a_missing_gemini_key_never_crashes_the_application() -> None:
    """F: naming a provider with no key must degrade, not raise at startup."""
    from app.core.config import Settings
    from app.main import _build_llm

    chain = _build_llm(
        Settings(
            _env_file=None,
            openrouter_api_key="o",
            groq_api_key="g",
            llm_provider_order="openrouter,groq,gemini",
        )
    )
    assert [p.name for p in chain.providers] == ["openrouter", "groq"]

    # even naming only the unconfigured provider must not raise
    alone = _build_llm(Settings(_env_file=None, llm_provider_order="gemini"))
    assert alone is not None


def test_when_gemini_also_fails_the_chain_reports_the_last_failure() -> None:
    """G: the end of the chain is the existing "AI unavailable" behaviour, not a silent pass."""
    chain = FallbackProvider(
        FakeProvider(name="openrouter", fail_with=DependencyUnavailable("openrouter down")),
        FakeProvider(name="groq", fail_with=DependencyUnavailable("groq down")),
        FakeProvider(name="gemini", fail_with=DependencyUnavailable("gemini down")),
    )
    with pytest.raises(DependencyUnavailable) as exc:
        asyncio.run(chain.complete([{"role": "user", "content": "review"}]))
    assert "gemini down" in exc.value.message


def test_gemini_uses_the_shared_openai_compatible_client_not_a_parallel_system() -> None:
    """The integration is configuration, not a second LLM stack: same class, same interface,
    same breaker treatment as OpenRouter and Groq."""
    from app.ai.provider import GroqProvider
    from app.core.config import Settings
    from app.main import _build_llm

    chain = _build_llm(
        Settings(
            _env_file=None,
            openrouter_api_key="o",
            groq_api_key="g",
            gemini_api_key="k",
            llm_provider_order="openrouter,groq,gemini",
        )
    )
    assert all(isinstance(p, GroqProvider) for p in chain.providers)
    gemini = next(p for p in chain.providers if p.name == "gemini")
    assert gemini._base.endswith("/v1beta/openai")  # Google's OpenAI-compatible endpoint
    assert len({id(p._breaker) for p in chain.providers}) == 3


def test_geminis_invalid_key_400_is_classified_as_a_credentials_failure() -> None:
    """Gemini answers 400 "Please pass a valid API key" where Groq and OpenAI use 401/403.
    Without this it would read as a generic provider fault and be retried pointlessly."""
    import httpx

    from app.ai.provider import GroqProvider
    from app.core.errors import DependencyUnavailable

    attempts = {"n": 0}

    def bad_key(_request: httpx.Request) -> httpx.Response:
        attempts["n"] += 1
        return httpx.Response(
            400,
            json={
                "error": {
                    "code": 400,
                    "message": "Please pass a valid API key",
                    "status": "INVALID_ARGUMENT",
                }
            },
        )

    provider = GroqProvider("wrong", transport=httpx.MockTransport(bad_key), name="gemini")
    with pytest.raises(DependencyUnavailable) as exc:
        asyncio.run(provider.complete([{"role": "user", "content": "hi"}]))
    assert exc.value.details["reason"] == "credentials_or_billing"
    assert attempts["n"] == 1, "a wrong key is not retried"


def test_a_successful_provider_short_circuits_the_rest_of_the_chain() -> None:
    """Phase 2: OpenRouter succeeding means Groq and Gemini are never called - one review is
    one provider call, not three."""
    openrouter = FakeProvider(name="openrouter", responses=[{"summary": "ok"}])
    groq = FakeProvider(name="groq", responses=[{"summary": "should not run"}])
    gemini = FakeProvider(name="gemini", responses=[{"summary": "should not run"}])

    res = asyncio.run(
        FallbackProvider(openrouter, groq, gemini).complete([{"role": "user", "content": "x"}])
    )
    assert res.provider == "openrouter"
    assert len(openrouter.calls) == 1
    assert groq.calls == [] and gemini.calls == [], "later providers must not be called"


def test_an_oversized_request_tries_a_bigger_provider_then_asks_the_caller_to_shrink() -> None:
    """Phase 8.5. Providers do not share a context limit - Groq's free tier is 8K tokens while
    Gemini's is far larger - so a request one refuses for size is worth offering to the next.
    A 413 is refused before the model runs, so it costs no quota. Only when *every* provider
    refuses for size is the size error re-raised, which is the caller's signal to shrink the
    context and retry within its bounded attempt count."""
    too_large = LLMRequestTooLarge(limit=8000, requested=40000)

    # a later provider with a bigger window accepts what Groq refused
    small = FakeProvider(name="groq", fail_with=too_large)
    big = FakeProvider(name="gemini", responses=[{"summary": "ok"}])
    res = asyncio.run(FallbackProvider(small, big).complete([{"role": "user", "content": "x"}]))
    assert res.provider == "gemini", "a size refusal is not final - the next window may fit"

    # nobody can take it: the size error surfaces so the caller shrinks, never retries blind
    all_small = FallbackProvider(
        FakeProvider(name="openrouter", fail_with=too_large),
        FakeProvider(name="groq", fail_with=too_large),
        FakeProvider(name="gemini", fail_with=too_large),
    )
    with pytest.raises(LLMRequestTooLarge) as exc:
        asyncio.run(all_small.complete([{"role": "user", "content": "x"}]))
    assert exc.value.limit == 8000 and exc.value.requested == 40000
