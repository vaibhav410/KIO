"""Probe every configured LLM provider and report whether it can actually serve a review.

Read-only: it sends one tiny completion per provider and prints the outcome. Use it when
`/healthz` says a provider's breaker is open, or before trusting a fallback you have never
exercised - a key that is present is not the same as a key that works.

    python scripts/llm_probe.py

Exit code is 0 when at least one provider can serve, 1 when none can.
"""

from __future__ import annotations

import asyncio
import sys
import time

from app.ai.provider import LLMProvider, OllamaProvider
from app.core.config import Settings, get_settings
from app.core.errors import DependencyUnavailable
from app.main import _build_llm

PROMPT = [
    {
        "role": "system",
        "content": (
            'You are a health probe. Reply with the JSON object {"ok": true} and nothing '
            "else. Do not explain."
        ),
    },
    {"role": "user", "content": "ping"},
]


def _chain(settings: Settings) -> list[LLMProvider]:
    provider = _build_llm(settings)
    providers = getattr(provider, "providers", None)
    return list(providers) if providers else [provider]


async def _probe(provider: LLMProvider) -> tuple[bool, str]:
    started = time.monotonic()
    try:
        res = await provider.complete(PROMPT, json_mode=True, max_tokens=512, temperature=0.0)
    except DependencyUnavailable as exc:
        reason = str(exc.details.get("reason") or "")
        detail = str(exc.details.get("detail") or "")[:140]
        return False, f"{exc.message}{f' [{reason}]' if reason else ''}\n      {detail}".rstrip()
    except Exception as exc:  # an operational tool reports, it never crashes
        return False, f"{type(exc).__name__}: {exc}"
    ms = int((time.monotonic() - started) * 1000)
    return True, f"{res.model} in {ms}ms ({res.completion_tokens} completion tokens)"


async def main() -> int:
    settings = get_settings()
    providers = _chain(settings)
    model_of = {
        "groq": settings.groq_review_model,
        "gemini": settings.gemini_model,
        "openrouter": settings.openrouter_model,
        "aimlapi": settings.aimlapi_model,
        "openai": settings.openai_model,
        "ollama": settings.ollama_review_model,
    }
    print(f"order: {' -> '.join(p.name for p in providers)}")
    print(f"(from LLM_PROVIDER_ORDER={settings.llm_provider_order or '<default>'})\n")

    healthy = 0
    for provider in providers:
        kind = "ollama" if isinstance(provider, OllamaProvider) else provider.name
        configured = model_of.get(kind, "?")
        ok, message = await _probe(provider)
        healthy += ok
        print(f"  {'OK  ' if ok else 'FAIL'}  {provider.name:<12} {configured}")
        print(f"        {message}\n")

    if healthy:
        print(f"{healthy}/{len(providers)} provider(s) can serve a review.")
        return 0
    print("No provider can serve a review. See docs/runbooks/llm-provider-outage.md")
    return 1


if __name__ == "__main__":
    sys.exit(asyncio.run(main()))
