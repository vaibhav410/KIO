"""LLMProvider abstraction (AI Engine Spec 3.1). Model ids come from config, never code.

Groq (OpenAI-compatible chat completions) is primary; Ollama is the local fallback. Both sit
behind the shared retry + circuit-breaker path and never receive secrets (prompts are redacted
before they get here).
"""

from __future__ import annotations

import json
import logging
import re
from collections.abc import Sequence
from dataclasses import dataclass, field
from typing import Any, Protocol

import httpx

from app.core.errors import DependencyUnavailable
from app.core.resilience import CircuitBreaker, CircuitOpenError, RetryPolicy, breakers, retry_async

log = logging.getLogger(__name__)

Message = dict[str, str]  # {"role": "system"|"user"|"assistant", "content": "..."}


@dataclass
class LLMResponse:
    text: str
    model: str
    prompt_tokens: int = 0
    completion_tokens: int = 0
    provider: str = ""
    #: "stop", "length" (hit max_tokens - the JSON will be cut mid-structure), or "".
    finish_reason: str = ""

    @property
    def truncated(self) -> bool:
        return self.finish_reason == "length"


class LLMProvider(Protocol):
    name: str

    async def complete(
        self,
        messages: Sequence[Message],
        *,
        json_mode: bool = True,
        max_tokens: int = 2000,
        temperature: float = 0.2,
        model: str | None = None,
    ) -> LLMResponse: ...


class _RetriableLLMError(Exception):
    pass


class LLMRequestTooLarge(DependencyUnavailable):
    """Provider refused the request for size (Groq free tier: 8K tokens per request)."""

    def __init__(self, *, limit: int | None, requested: int | None, detail: str = "") -> None:
        super().__init__(
            "LLM request too large for the provider's per-request limit",
            details={"dependency": "llm", "limit": limit, "requested": requested, "detail": detail},
        )
        self.limit = limit
        self.requested = requested


_LIMIT_RE = re.compile(r"Limit (\d+), Requested (\d+)")
#: Gemini answers 400, not 401, when the key is wrong. Same problem, different status.
_BAD_KEY_400 = re.compile(r"valid API key|API key not valid|API_KEY_INVALID", re.I)
#: A 429 that will never succeed on retry: the account is out of money, not going too fast.
_PERMANENT_429 = re.compile(r"insufficient_quota|credit_balance_exhausted|billing", re.I)


def _parse_limits(text: str) -> tuple[int | None, int | None]:
    m = _LIMIT_RE.search(text or "")
    if not m:
        return None, None
    return int(m.group(1)), int(m.group(2))


class GroqProvider:
    """OpenAI-compatible chat completions. Groq by default; also OpenRouter, AIMLAPI, etc."""

    name = "groq"

    def __init__(
        self,
        api_key: str,
        *,
        base_url: str = "https://api.groq.com/openai/v1",
        default_model: str = "openai/gpt-oss-120b",
        timeout: float = 60.0,
        breaker: CircuitBreaker | None = None,
        transport: httpx.AsyncBaseTransport | None = None,
        name: str | None = None,
        extra_headers: dict[str, str] | None = None,
    ) -> None:
        if name:
            self.name = name
        self._extra_headers = dict(extra_headers or {})
        self._key = api_key
        self._base = base_url.rstrip("/")
        self.default_model = default_model
        self._timeout = timeout
        self._breaker = breaker or breakers.get("llm")
        self._transport = transport
        self._policy = RetryPolicy(attempts=3, base_delay=1.0, max_delay=15.0)

    async def _once(self, payload: dict[str, Any]) -> LLMResponse:
        try:
            async with httpx.AsyncClient(
                transport=self._transport, timeout=self._timeout
            ) as client:
                res = await client.post(
                    f"{self._base}/chat/completions",
                    json=payload,
                    headers={
                        "Authorization": f"Bearer {self._key}",
                        "Content-Type": "application/json",
                        **self._extra_headers,
                    },
                )
        except httpx.HTTPError as exc:
            raise _RetriableLLMError(type(exc).__name__) from exc
        if res.status_code == 413:
            limit, requested = _parse_limits(res.text)
            raise LLMRequestTooLarge(limit=limit, requested=requested, detail=res.text[:300])
        if res.status_code == 429 and _PERMANENT_429.search(res.text or ""):
            # "You have no credits remaining" is a 429, but retrying it can never succeed:
            # three backoff attempts would burn ~20s per call on a provider that is finished.
            log.error(
                "%s has no quota left (429 %s) - out of credits, not rate limited",
                self.name,
                _PERMANENT_429.search(res.text).group(0),  # type: ignore[union-attr]
            )
            raise DependencyUnavailable(
                f"LLM provider {self.name} has no quota left - top it up or remove it from "
                "LLM_PROVIDER_ORDER",
                details={
                    "dependency": "llm",
                    "provider": self.name,
                    "detail": res.text[:300],
                    "reason": "credentials_or_billing",
                },
            )
        if res.status_code in (429, 500, 502, 503, 504):
            raise _RetriableLLMError(f"{self.name} {res.status_code}")
        if res.status_code >= 400:
            detail = res.text[:300]
            # Groq validates its own output in json_object mode: a reply cut off at
            # max_tokens comes back as 400 json_validate_failed, not as a truncated body.
            # Naming it keeps a self-inflicted budget problem from reading as an outage.
            if "json_validate_failed" in detail:
                log.warning(
                    "%s rejected its own truncated JSON (max_tokens=%s) - the response slot "
                    "is too small for this prompt",
                    self.name,
                    payload.get("max_tokens"),
                )
                raise DependencyUnavailable(
                    f"LLM provider {self.name} could not fit its answer in the response budget",
                    details={
                        "dependency": "llm",
                        "provider": self.name,
                        "detail": detail,
                        "reason": "json_validate_failed",
                    },
                )
            # Gemini reports a bad key as 400 "Please pass a valid API key", where the others
            # use 401/403. Same class of problem, so it gets the same classification.
            if res.status_code in (401, 403) or _BAD_KEY_400.search(detail):
                # A revoked key or an exhausted balance is a configuration problem: it will
                # not recover on its own, so it should not read as a passing outage.
                log.error(
                    "%s rejected the request (%s) - credentials or billing, not an outage: %s",
                    self.name,
                    res.status_code,
                    detail,
                )
                raise DependencyUnavailable(
                    f"LLM provider {self.name} refused the request ({res.status_code}) - "
                    "check its API key and account balance",
                    details={
                        "dependency": "llm",
                        "provider": self.name,
                        "detail": detail,
                        "reason": "credentials_or_billing",
                    },
                )
            raise DependencyUnavailable(
                f"LLM provider {self.name} returned {res.status_code}",
                details={"dependency": "llm", "provider": self.name, "detail": detail},
            )
        data = res.json()
        choice = (data.get("choices") or [{}])[0]
        usage = data.get("usage") or {}
        return LLMResponse(
            text=str(choice.get("message", {}).get("content") or ""),
            finish_reason=str(choice.get("finish_reason") or ""),
            model=str(data.get("model") or payload.get("model")),
            prompt_tokens=int(usage.get("prompt_tokens", 0) or 0),
            completion_tokens=int(usage.get("completion_tokens", 0) or 0),
            provider=self.name,
        )

    async def complete(
        self,
        messages: Sequence[Message],
        *,
        json_mode: bool = True,
        max_tokens: int = 2000,
        temperature: float = 0.2,
        model: str | None = None,
    ) -> LLMResponse:
        payload: dict[str, Any] = {
            "model": model or self.default_model,
            "messages": list(messages),
            "temperature": temperature,
            "max_tokens": max_tokens,
        }
        if json_mode:
            payload["response_format"] = {"type": "json_object"}
        try:
            return await retry_async(
                lambda: self._once(payload),
                policy=self._policy,
                retry_on=(_RetriableLLMError,),
                breaker=self._breaker,
            )
        except CircuitOpenError as exc:
            raise DependencyUnavailable(
                "LLM temporarily unavailable",
                details={"dependency": "llm", "retry_after_seconds": round(exc.retry_after, 1)},
            ) from exc
        except _RetriableLLMError as exc:
            raise DependencyUnavailable(
                "LLM temporarily unavailable", details={"dependency": "llm"}
            ) from exc


class OllamaProvider:
    name = "ollama"

    def __init__(
        self,
        *,
        base_url: str = "http://localhost:11434",
        default_model: str = "qwen2.5-coder:14b",
        timeout: float = 120.0,
        transport: httpx.AsyncBaseTransport | None = None,
    ) -> None:
        self._base = base_url.rstrip("/")
        self.default_model = default_model
        self._timeout = timeout
        self._transport = transport

    async def complete(
        self,
        messages: Sequence[Message],
        *,
        json_mode: bool = True,
        max_tokens: int = 2000,
        temperature: float = 0.2,
        model: str | None = None,
    ) -> LLMResponse:
        payload: dict[str, Any] = {
            "model": model or self.default_model,
            "messages": list(messages),
            "stream": False,
            "options": {"temperature": temperature, "num_predict": max_tokens},
        }
        if json_mode:
            payload["format"] = "json"
        try:
            async with httpx.AsyncClient(
                transport=self._transport, timeout=self._timeout
            ) as client:
                res = await client.post(f"{self._base}/api/chat", json=payload)
        except httpx.HTTPError as exc:
            raise DependencyUnavailable(
                "Ollama unavailable", details={"dependency": "llm"}
            ) from exc
        if res.status_code >= 400:
            raise DependencyUnavailable(
                f"Ollama returned {res.status_code}", details={"dependency": "llm"}
            )
        data = res.json()
        return LLMResponse(
            text=str(data.get("message", {}).get("content") or ""),
            model=str(data.get("model") or payload["model"]),
            prompt_tokens=int(data.get("prompt_eval_count", 0) or 0),
            completion_tokens=int(data.get("eval_count", 0) or 0),
            provider=self.name,
        )


class FallbackProvider:
    """Ordered chain: each provider is tried in turn on DependencyUnavailable.

    Groq -> OpenRouter -> AIMLAPI -> Ollama in production. A size rejection (413) from one
    provider is *not* final: a later provider may accept the request; if every provider fails
    and one of them rejected for size, that error is re-raised so the caller can shrink and retry.
    """

    def __init__(self, primary: LLMProvider, *others: LLMProvider) -> None:
        self.providers: list[LLMProvider] = [primary, *others]
        self.name = "->".join(p.name for p in self.providers)

    @property
    def primary(self) -> LLMProvider:
        return self.providers[0]

    async def complete(self, messages: Sequence[Message], **kw: Any) -> LLMResponse:
        errors: list[DependencyUnavailable] = []
        for provider in self.providers:
            try:
                return await provider.complete(messages, **kw)
            except DependencyUnavailable as exc:
                errors.append(exc)
                log.warning(
                    "LLM %s unavailable (%s) - trying next. provider said: %s",
                    provider.name,
                    exc.message,
                    str(exc.details.get("detail", ""))[:300],
                )
        too_large = next((e for e in errors if isinstance(e, LLMRequestTooLarge)), None)
        if too_large is not None:
            raise too_large
        raise errors[-1]


@dataclass
class FakeProvider:
    """Scripted responses for tests: pops from `responses` in order; records every call."""

    responses: list[str | dict[str, Any]] = field(default_factory=list)
    calls: list[list[Message]] = field(default_factory=list)
    name: str = "fake"
    default_model: str = "fake-model"
    fail_with: Exception | None = None
    errors: list[Exception] = field(default_factory=list)  # raised once each, in order

    async def complete(
        self,
        messages: Sequence[Message],
        *,
        json_mode: bool = True,
        max_tokens: int = 2000,
        temperature: float = 0.2,
        model: str | None = None,
    ) -> LLMResponse:
        self.calls.append(list(messages))
        if self.errors:
            raise self.errors.pop(0)
        if self.fail_with is not None:
            raise self.fail_with
        if not self.responses:
            raise DependencyUnavailable(
                "fake provider has no scripted response", details={"dependency": "llm"}
            )
        nxt = self.responses.pop(0)
        text = nxt if isinstance(nxt, str) else json.dumps(nxt)
        return LLMResponse(
            text=text,
            model=model or self.default_model,
            prompt_tokens=len(text) // 4,
            completion_tokens=50,
            provider=self.name,
        )
