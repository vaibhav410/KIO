"""Crypto (FR-A2), redaction (NFR-5), retry + breaker (Design 3.1)."""

from __future__ import annotations

import pytest

from app.core.config import Settings
from app.core.crypto import TokenCipher, generate_key
from app.core.logging import redact
from app.core.resilience import (
    BreakerState,
    CircuitBreaker,
    CircuitOpenError,
    RetryPolicy,
    retry_async,
    retry_sync,
)


def test_cipher_roundtrip_and_key_binding() -> None:
    cipher = TokenCipher(generate_key())
    token = "ghp_" + "a" * 36
    sealed = cipher.encrypt(token)
    assert token not in sealed
    assert cipher.decrypt(sealed) == token
    with pytest.raises(ValueError):
        TokenCipher(generate_key()).decrypt(sealed)
    with pytest.raises(ValueError):
        TokenCipher("")
    with pytest.raises(ValueError):
        TokenCipher("not-a-key")


def test_cipher_signatures_are_purpose_bound() -> None:
    cipher = TokenCipher(generate_key())
    sig = cipher.sign("oauth", b"payload")
    assert cipher.verify_signature("oauth", b"payload", sig)
    assert not cipher.verify_signature("other", b"payload", sig)
    assert not cipher.verify_signature("oauth", b"payload2", sig)


@pytest.mark.parametrize(
    "text",
    [
        "token ghp_" + "b" * 36 + " leaked",
        "Authorization: Bearer eyJhbGciOiJSUzI1NiJ9.abc.def",
        "client_secret=supersecret&code=1",
        "key sk_test_ABCDEFGHIJKLMNOP",
        "groq gsk_ABCDEFGHIJKLMNOPQRSTUVWXYZ",
    ],
)
def test_redaction_strips_secrets(text: str) -> None:
    out = redact(text)
    assert "[REDACTED]" in out
    for secret in ("ghp_", "eyJ", "supersecret", "sk_test_ABC", "gsk_ABC"):
        assert secret not in out.replace("client_secret=", "")


def test_retry_sync_recovers_then_succeeds() -> None:
    calls = {"n": 0}

    def flaky() -> str:
        calls["n"] += 1
        if calls["n"] < 3:
            raise ConnectionError("blip")
        return "ok"

    slept: list[float] = []
    result = retry_sync(
        flaky, policy=RetryPolicy(attempts=4, base_delay=0.01, jitter=0), sleep=slept.append
    )
    assert result == "ok"
    assert calls["n"] == 3
    assert slept == pytest.approx([0.01, 0.02])


def test_retry_sync_gives_up_and_raises_last_error() -> None:
    def always_fails() -> None:
        raise TimeoutError("down")

    with pytest.raises(TimeoutError):
        retry_sync(always_fails, policy=RetryPolicy(attempts=2, base_delay=0), sleep=lambda _: None)


def test_breaker_opens_after_threshold_and_recovers(monkeypatch: pytest.MonkeyPatch) -> None:
    clock = {"t": 1000.0}
    monkeypatch.setattr("app.core.resilience.time.monotonic", lambda: clock["t"])
    breaker = CircuitBreaker("test", failure_threshold=2, recovery_timeout=10)

    def boom() -> None:
        raise ConnectionError("down")

    with pytest.raises(ConnectionError):
        retry_sync(
            boom,
            policy=RetryPolicy(attempts=5, base_delay=0),
            breaker=breaker,
            sleep=lambda _: None,
        )
    assert breaker.state is BreakerState.OPEN

    with pytest.raises(CircuitOpenError) as exc:
        retry_sync(boom, breaker=breaker, sleep=lambda _: None)
    assert exc.value.retry_after == pytest.approx(10.0)

    clock["t"] += 11  # recovery window elapsed -> half-open lets one probe through
    assert breaker.state is BreakerState.HALF_OPEN
    assert retry_sync(lambda: "back", breaker=breaker, sleep=lambda _: None) == "back"
    assert breaker.state is BreakerState.CLOSED


async def test_retry_async_with_breaker() -> None:
    breaker = CircuitBreaker("async", failure_threshold=3, recovery_timeout=10)
    attempts = {"n": 0}

    async def flaky() -> int:
        attempts["n"] += 1
        if attempts["n"] == 1:
            raise OSError("first fails")
        return 7

    assert (
        await retry_async(
            flaky, policy=RetryPolicy(attempts=3, base_delay=0, jitter=0), breaker=breaker
        )
        == 7
    )
    assert breaker.state is BreakerState.CLOSED


def test_blank_env_values_fall_back_to_defaults() -> None:
    s = Settings(_env_file=None, database_url="", redis_url="")
    assert s.database_url.startswith("sqlite")
    assert s.redis_url is None
    assert Settings(_env_file=None, database_url="postgresql+psycopg://u:p@h/db").is_postgres


def test_database_url_driver_is_normalized_for_psycopg3() -> None:
    s = Settings(_env_file=None, database_url="postgresql://u:p@host.neon.tech/db?sslmode=require")
    assert s.database_url.startswith("postgresql+psycopg://")
    assert s.is_postgres
    assert Settings(_env_file=None, database_url="postgres://u:p@h/db").database_url.startswith(
        "postgresql+psycopg://"
    )


def test_redis_url_must_be_a_url() -> None:
    import pytest as _pytest

    assert Settings(_env_file=None, redis_url="rediss://:pw@host:6379").redis_url
    with _pytest.raises(ValueError, match="REDIS_URL"):
        Settings(_env_file=None, redis_url="redis-cli --tls -u rediss://x")
