"""Retry with backoff + circuit breaker, shared by every outbound dependency.

Failure path (Design 3.1): failure -> retry with backoff -> breaker opens ->
graceful degraded state (503 + reason) -> auto-recover when the dependency returns.
"""

from __future__ import annotations

import asyncio
import logging
import random
import threading
import time
from collections.abc import Awaitable, Callable, Iterable
from dataclasses import dataclass, field
from enum import StrEnum
from typing import TypeVar

log = logging.getLogger(__name__)

T = TypeVar("T")


class BreakerState(StrEnum):
    CLOSED = "closed"
    OPEN = "open"
    HALF_OPEN = "half_open"


class CircuitOpenError(RuntimeError):
    def __init__(self, name: str, retry_after: float) -> None:
        super().__init__(f"circuit '{name}' is open")
        self.name = name
        self.retry_after = retry_after


@dataclass
class CircuitBreaker:
    name: str
    failure_threshold: int = 5
    recovery_timeout: float = 30.0
    _failures: int = 0
    _state: BreakerState = BreakerState.CLOSED
    _opened_at: float = 0.0
    _lock: threading.Lock = field(default_factory=threading.Lock, repr=False)

    @property
    def state(self) -> BreakerState:
        with self._lock:
            self._maybe_half_open()
            return self._state

    def _maybe_half_open(self) -> None:
        if self._state is BreakerState.OPEN and (
            time.monotonic() - self._opened_at >= self.recovery_timeout
        ):
            self._state = BreakerState.HALF_OPEN

    def before_call(self) -> None:
        with self._lock:
            self._maybe_half_open()
            if self._state is BreakerState.OPEN:
                remaining = self.recovery_timeout - (time.monotonic() - self._opened_at)
                raise CircuitOpenError(self.name, max(remaining, 0.0))

    def record_success(self) -> None:
        with self._lock:
            if self._state is not BreakerState.CLOSED:
                log.info("circuit '%s' closed (recovered)", self.name)
            self._failures = 0
            self._state = BreakerState.CLOSED

    def record_failure(self) -> None:
        with self._lock:
            self._failures += 1
            if self._state is BreakerState.HALF_OPEN or self._failures >= self.failure_threshold:
                if self._state is not BreakerState.OPEN:
                    log.warning("circuit '%s' opened after %d failures", self.name, self._failures)
                self._state = BreakerState.OPEN
                self._opened_at = time.monotonic()

    def reset(self) -> None:
        with self._lock:
            self._failures = 0
            self._state = BreakerState.CLOSED


class BreakerRegistry:
    def __init__(self) -> None:
        self._breakers: dict[str, CircuitBreaker] = {}

    def get(
        self, name: str, *, failure_threshold: int = 5, recovery_timeout: float = 30.0
    ) -> CircuitBreaker:
        if name not in self._breakers:
            self._breakers[name] = CircuitBreaker(name, failure_threshold, recovery_timeout)
        return self._breakers[name]

    def snapshot(self) -> dict[str, str]:
        return {name: b.state.value for name, b in self._breakers.items()}

    def reset_all(self) -> None:
        for b in self._breakers.values():
            b.reset()


breakers = BreakerRegistry()


@dataclass(frozen=True)
class RetryPolicy:
    attempts: int = 3
    base_delay: float = 0.5
    max_delay: float = 8.0
    jitter: float = 0.2

    def delay_for(self, attempt: int) -> float:
        raw: float = min(self.max_delay, self.base_delay * (2.0**attempt))
        return raw + random.uniform(0, self.jitter * raw)  # noqa: S311 - jitter, not crypto


def _should_stop(attempt: int, policy: RetryPolicy, breaker: CircuitBreaker | None) -> bool:
    return attempt == policy.attempts - 1 or (
        breaker is not None and breaker.state is BreakerState.OPEN
    )


def retry_sync(
    fn: Callable[[], T],
    *,
    policy: RetryPolicy = RetryPolicy(),
    retry_on: Iterable[type[BaseException]] = (Exception,),
    breaker: CircuitBreaker | None = None,
    sleep: Callable[[float], None] = time.sleep,
) -> T:
    """Call `fn` (zero-arg; wrap with functools.partial/lambda) with backoff + breaker."""
    retry_exc = tuple(retry_on)
    last_exc: BaseException | None = None
    for attempt in range(policy.attempts):
        if breaker:
            breaker.before_call()
        try:
            result = fn()
        except retry_exc as exc:
            last_exc = exc
            if breaker:
                breaker.record_failure()
            if _should_stop(attempt, policy, breaker):
                break
            log.warning(
                "retry %d/%d after %s: %s", attempt + 1, policy.attempts, type(exc).__name__, exc
            )
            sleep(policy.delay_for(attempt))
        else:
            if breaker:
                breaker.record_success()
            return result
    assert last_exc is not None
    raise last_exc


async def retry_async(
    fn: Callable[[], Awaitable[T]],
    *,
    policy: RetryPolicy = RetryPolicy(),
    retry_on: Iterable[type[BaseException]] = (Exception,),
    breaker: CircuitBreaker | None = None,
) -> T:
    retry_exc = tuple(retry_on)
    last_exc: BaseException | None = None
    for attempt in range(policy.attempts):
        if breaker:
            breaker.before_call()
        try:
            result = await fn()
        except retry_exc as exc:
            last_exc = exc
            if breaker:
                breaker.record_failure()
            if _should_stop(attempt, policy, breaker):
                break
            log.warning(
                "retry %d/%d after %s: %s", attempt + 1, policy.attempts, type(exc).__name__, exc
            )
            await asyncio.sleep(policy.delay_for(attempt))
        else:
            if breaker:
                breaker.record_success()
            return result
    assert last_exc is not None
    raise last_exc
