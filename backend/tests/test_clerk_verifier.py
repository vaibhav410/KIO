"""Real RS256 verification against a mocked Clerk JWKS (FR-A1 acceptance)."""

from __future__ import annotations

import time
from typing import Any

import jwt
import pytest
from cryptography.hazmat.primitives.asymmetric import rsa
from jwt import PyJWKClient, PyJWKClientError
from jwt.algorithms import RSAAlgorithm

from app.core.auth import ClerkTokenVerifier, UnconfiguredVerifier
from app.core.errors import DependencyUnavailable, UnauthorizedError

ISSUER = "https://test.clerk.accounts.dev"
FRONTEND = "http://localhost:3000"


@pytest.fixture(scope="module")
def keypair() -> tuple[rsa.RSAPrivateKey, dict[str, Any]]:
    private = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    jwk = RSAAlgorithm.to_jwk(private.public_key(), as_dict=True)
    jwk.update({"kid": "kid-1", "use": "sig", "alg": "RS256"})
    return private, {"keys": [jwk]}


@pytest.fixture
def verifier(
    keypair: tuple[rsa.RSAPrivateKey, dict[str, Any]], monkeypatch: pytest.MonkeyPatch
) -> ClerkTokenVerifier:
    _, jwks = keypair
    monkeypatch.setattr(PyJWKClient, "fetch_data", lambda self: jwks)
    return ClerkTokenVerifier(
        issuer=ISSUER, jwks_url=f"{ISSUER}/.well-known/jwks.json", authorized_parties=(FRONTEND,)
    )


def mint(private: rsa.RSAPrivateKey, **overrides: Any) -> str:
    now = int(time.time())
    claims: dict[str, Any] = {
        "sub": "user_2abc",
        "sid": "sess_1",
        "azp": FRONTEND,
        "iss": ISSUER,
        "iat": now,
        "exp": now + 60,
        "nbf": now,
    }
    claims.update(overrides)
    claims = {k: v for k, v in claims.items() if v is not None}
    return jwt.encode(claims, private, algorithm="RS256", headers={"kid": "kid-1"})


def test_valid_token_yields_claims(
    verifier: ClerkTokenVerifier, keypair: tuple[rsa.RSAPrivateKey, dict[str, Any]]
) -> None:
    private, _ = keypair
    claims = verifier.verify(mint(private))
    assert claims.sub == "user_2abc"
    assert claims.sid == "sess_1"
    assert claims.azp == FRONTEND


@pytest.mark.parametrize(
    ("overrides", "reason"),
    [
        ({"iss": "https://evil.example"}, "wrong issuer"),
        ({"exp": int(time.time()) - 120}, "expired"),
        ({"azp": "https://phish.example"}, "foreign origin"),
        ({"sub": None}, "missing sub"),
    ],
)
def test_bad_tokens_are_rejected(
    verifier: ClerkTokenVerifier,
    keypair: tuple[rsa.RSAPrivateKey, dict[str, Any]],
    overrides: dict[str, Any],
    reason: str,
) -> None:
    private, _ = keypair
    with pytest.raises(UnauthorizedError):
        verifier.verify(mint(private, **overrides))
    assert reason  # parametrize label, keeps failure output readable


def test_token_signed_by_another_key_is_rejected(verifier: ClerkTokenVerifier) -> None:
    rogue = rsa.generate_private_key(public_exponent=65537, key_size=2048)
    with pytest.raises(UnauthorizedError):
        verifier.verify(mint(rogue))


def test_garbage_token_is_unauthorized(verifier: ClerkTokenVerifier) -> None:
    with pytest.raises(UnauthorizedError):
        verifier.verify("not.a.jwt")


def test_jwks_outage_is_degraded_not_unauthorized(
    keypair: tuple[rsa.RSAPrivateKey, dict[str, Any]], monkeypatch: pytest.MonkeyPatch
) -> None:
    private, _ = keypair

    def boom(self: PyJWKClient) -> dict[str, Any]:
        raise PyJWKClientError("fetch failed")

    monkeypatch.setattr(PyJWKClient, "fetch_data", boom)
    verifier = ClerkTokenVerifier(issuer=ISSUER, jwks_url=f"{ISSUER}/.well-known/jwks.json")
    with pytest.raises(DependencyUnavailable):
        verifier.verify(mint(private))


def test_unconfigured_verifier_fails_loudly() -> None:
    with pytest.raises(DependencyUnavailable):
        UnconfiguredVerifier().verify("anything")
    with pytest.raises(ValueError, match="CLERK_ISSUER"):
        ClerkTokenVerifier(issuer="", jwks_url="")
