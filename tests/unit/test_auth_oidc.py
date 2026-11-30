"""Unit tests for OIDCAdapter (task 6.2; Requirements 3.2, 3.3, 3.6, 3.7, 3.8, 4.8).

Uses a locally generated key pair and an injected httpx MockTransport; no network.
"""

from __future__ import annotations

import base64
import json
import logging
from typing import Any

import httpx
import jwt
import pytest
from cryptography.hazmat.primitives.asymmetric import ec, rsa
from jwt.algorithms import ECAlgorithm, RSAAlgorithm
from platform_core.auth import AuthFailure
from platform_core.auth.oidc import OIDCAdapter

ISSUER = "https://idp.example.test/auth/v1"
AUDIENCE = "zogo-api"
NOW = 1_800_000_000.0

pytestmark = pytest.mark.anyio


@pytest.fixture
def anyio_backend() -> str:
    return "asyncio"


_RSA = rsa.generate_private_key(public_exponent=65537, key_size=2048)
_RSA_OTHER = rsa.generate_private_key(public_exponent=65537, key_size=2048)
_EC = ec.generate_private_key(ec.SECP256R1())


def _jwk(public: Any, kid: str, alg_cls: Any, alg: str) -> dict[str, Any]:
    data: dict[str, Any] = json.loads(alg_cls.to_jwk(public))
    data.update({"kid": kid, "use": "sig", "alg": alg})
    return data


RSA_JWK = _jwk(_RSA.public_key(), "rsa1", RSAAlgorithm, "RS256")
EC_JWK = _jwk(_EC.public_key(), "ec1", ECAlgorithm, "ES256")


class _Jwks:
    def __init__(self, keys: list[dict[str, Any]]) -> None:
        self.keys = keys
        self.calls = 0
        self.down = False

    def handler(self, request: httpx.Request) -> httpx.Response:
        self.calls += 1
        if self.down:
            raise httpx.ConnectError("boom", request=request)
        return httpx.Response(200, json={"keys": self.keys})


class _Time:
    def __init__(self) -> None:
        self.mono = 1000.0

    def __call__(self) -> float:
        return self.mono


def _adapter(jwks: _Jwks, clock: _Time | None = None, **kwargs: Any) -> OIDCAdapter:
    clock = clock or _Time()
    return OIDCAdapter(
        issuer=ISSUER,
        audience=AUDIENCE,
        http_client=httpx.AsyncClient(transport=httpx.MockTransport(jwks.handler)),
        clock=lambda: NOW,
        monotonic=clock,
        **kwargs,
    )


def _token(
    key: Any = _RSA,
    alg: str = "RS256",
    kid: str | None = "rsa1",
    **overrides: Any,
) -> str:
    claims: dict[str, Any] = {
        "iss": ISSUER,
        "aud": AUDIENCE,
        "sub": "user-1",
        "exp": NOW + 600,
        "nbf": NOW - 5,
    }
    claims.update(overrides)
    claims = {k: v for k, v in claims.items() if v is not None}
    headers = {"kid": kid} if kid else {}
    return jwt.encode(claims, key, algorithm=alg, headers=headers)


async def _reason(adapter: OIDCAdapter, token: str) -> str:
    with pytest.raises(AuthFailure) as info:
        await adapter.authenticate(token)
    return info.value.reason


async def test_valid_rs256_and_es256_tokens() -> None:
    jwks = _Jwks([RSA_JWK, EC_JWK])
    adapter = _adapter(jwks)
    identity = await adapter.authenticate(_token())
    assert identity.key == (ISSUER, "user-1")
    identity = await adapter.authenticate(_token(_EC, "ES256", "ec1", sub="user-2"))
    assert identity.subject == "user-2"
    assert jwks.calls == 1


async def test_audience_list_is_accepted() -> None:
    adapter = _adapter(_Jwks([RSA_JWK]))
    assert (await adapter.authenticate(_token(aud=["other", AUDIENCE]))).subject == "user-1"


@pytest.mark.parametrize(
    "overrides",
    [
        {"aud": "wrong"},
        {"aud": ["a", "b"]},
        {"aud": None},
        {"iss": "https://evil.example.test"},
        {"iss": None},
        {"exp": NOW - 61},
        {"exp": None},
        {"nbf": NOW + 61},
        {"sub": ""},
        {"sub": "   "},
        {"sub": None},
    ],
)
async def test_claim_failures_are_unauthenticated(overrides: dict[str, Any]) -> None:
    assert await _reason(_adapter(_Jwks([RSA_JWK])), _token(**overrides)) == "unauthenticated"


async def test_clock_skew_boundaries() -> None:
    adapter = _adapter(_Jwks([RSA_JWK]))
    await adapter.authenticate(_token(exp=NOW - 59))
    await adapter.authenticate(_token(nbf=NOW + 59))


async def test_zogo_local_issuer_rejected() -> None:
    adapter = _adapter(_Jwks([RSA_JWK]))
    assert await _reason(adapter, _token(iss="zogo-local")) == "unauthenticated"
    with pytest.raises(ValueError):
        OIDCAdapter(issuer="zogo-local", audience=AUDIENCE)


async def test_tampered_signature_and_wrong_key() -> None:
    adapter = _adapter(_Jwks([RSA_JWK]))
    good = _token()
    head, payload, sig = good.split(".")
    raw = bytearray(base64.urlsafe_b64decode(sig + "=" * (-len(sig) % 4)))
    raw[0] ^= 0xFF
    bad_sig = base64.urlsafe_b64encode(bytes(raw)).rstrip(b"=").decode()
    assert await _reason(adapter, f"{head}.{payload}.{bad_sig}") == "unauthenticated"
    assert await _reason(adapter, _token(_RSA_OTHER)) == "unauthenticated"


def _unsigned(alg: str) -> str:
    def enc(obj: dict[str, Any]) -> str:
        return base64.urlsafe_b64encode(json.dumps(obj).encode()).rstrip(b"=").decode()

    header = enc({"alg": alg, "typ": "JWT", "kid": "rsa1"})
    body = enc({"iss": ISSUER, "aud": AUDIENCE, "sub": "x", "exp": NOW + 600})
    return f"{header}.{body}."


async def test_none_and_hmac_algorithms_rejected_before_any_fetch() -> None:
    jwks = _Jwks([RSA_JWK])
    adapter = _adapter(jwks)
    assert await _reason(adapter, _unsigned("none")) == "unauthenticated"
    hs = jwt.encode(
        {"iss": ISSUER, "aud": AUDIENCE, "sub": "x", "exp": NOW + 600},
        "k" * 64,
        algorithm="HS256",
        headers={"kid": "rsa1"},
    )
    assert await _reason(adapter, hs) == "unauthenticated"
    assert jwks.calls == 0


async def test_algorithm_outside_allowlist_rejected() -> None:
    adapter = _adapter(_Jwks([RSA_JWK, EC_JWK]), allowed_algs=("RS256",))
    assert await _reason(adapter, _token(_EC, "ES256", "ec1")) == "unauthenticated"


@pytest.mark.parametrize("algs", [("none",), ("HS256",), ("RS256", "hs512"), ()])
def test_constructor_rejects_unsafe_algorithms(algs: tuple[str, ...]) -> None:
    with pytest.raises(ValueError):
        OIDCAdapter(issuer=ISSUER, audience=AUDIENCE, allowed_algs=algs)


@pytest.mark.parametrize("token", ["", "abc", "a.b", "a.b.c", "a.b.c.d"])
async def test_malformed_tokens(token: str) -> None:
    assert await _reason(_adapter(_Jwks([RSA_JWK])), token) == "unauthenticated"


async def test_missing_kid_rejected() -> None:
    assert await _reason(_adapter(_Jwks([RSA_JWK])), _token(kid=None)) == "unauthenticated"


async def test_jwks_cached_within_ttl_and_refetched_after() -> None:
    jwks = _Jwks([RSA_JWK])
    clock = _Time()
    adapter = _adapter(jwks, clock, jwks_cache_seconds=100)
    await adapter.authenticate(_token())
    clock.mono += 99
    await adapter.authenticate(_token())
    assert jwks.calls == 1
    clock.mono += 2
    await adapter.authenticate(_token())
    assert jwks.calls == 2


async def test_unreachable_without_cache_is_provider_unavailable() -> None:
    jwks = _Jwks([RSA_JWK])
    jwks.down = True
    assert await _reason(_adapter(jwks), _token()) == "provider_unavailable"


async def test_stale_cache_and_unreachable_is_provider_unavailable() -> None:
    jwks = _Jwks([RSA_JWK])
    clock = _Time()
    adapter = _adapter(jwks, clock, jwks_cache_seconds=10)
    await adapter.authenticate(_token())
    jwks.down = True
    clock.mono += 11
    assert await _reason(adapter, _token()) == "provider_unavailable"


async def test_fresh_cache_survives_outage() -> None:
    jwks = _Jwks([RSA_JWK])
    adapter = _adapter(jwks)
    await adapter.authenticate(_token())
    jwks.down = True
    assert (await adapter.authenticate(_token())).subject == "user-1"


async def test_non_json_and_error_status_are_provider_unavailable() -> None:
    def bad(_: httpx.Request) -> httpx.Response:
        return httpx.Response(500, text="oops")

    def junk(_: httpx.Request) -> httpx.Response:
        return httpx.Response(200, text="<html>")

    for handler in (bad, junk):
        adapter = OIDCAdapter(
            issuer=ISSUER,
            audience=AUDIENCE,
            http_client=httpx.AsyncClient(transport=httpx.MockTransport(handler)),
            clock=lambda: NOW,
        )
        assert await _reason(adapter, _token()) == "provider_unavailable"


async def test_unknown_kid_refetches_once_and_is_rate_limited() -> None:
    jwks = _Jwks([RSA_JWK])
    clock = _Time()
    adapter = _adapter(jwks, clock, refetch_min_interval_seconds=30)
    await adapter.authenticate(_token())
    assert jwks.calls == 1
    jwks.keys = [RSA_JWK, EC_JWK]
    clock.mono += 31
    assert (await adapter.authenticate(_token(_EC, "ES256", "ec1"))).subject == "user-1"
    assert jwks.calls == 2
    # Unknown kid again: one refetch, then rate limited.
    clock.mono += 31
    assert await _reason(adapter, _token(kid="nope")) == "unauthenticated"
    assert jwks.calls == 3
    for _ in range(3):
        assert await _reason(adapter, _token(kid="nope")) == "unauthenticated"
    assert jwks.calls == 3


async def test_unknown_kid_with_outage_and_fresh_cache_is_unauthenticated() -> None:
    jwks = _Jwks([RSA_JWK])
    clock = _Time()
    adapter = _adapter(jwks, clock, refetch_min_interval_seconds=1)
    await adapter.authenticate(_token())
    jwks.down = True
    clock.mono += 5
    assert await _reason(adapter, _token(kid="nope")) == "unauthenticated"


async def test_failures_leak_nothing_and_log_no_secrets(
    caplog: pytest.LogCaptureFixture,
) -> None:
    jwks = _Jwks([RSA_JWK])
    jwks.down = True
    adapter = _adapter(jwks)
    token = _token()
    caplog.set_level(logging.DEBUG)
    with pytest.raises(AuthFailure) as info:
        await adapter.authenticate(token)
    texts = [str(info.value), repr(info.value), info.value.reason]
    texts += [r.getMessage() + repr(r.__dict__) for r in caplog.records]
    for text in texts:
        assert token not in text
        assert ISSUER not in text
        assert AUDIENCE not in text
        assert "idp.example.test" not in text
    assert info.value.__cause__ is None


def test_default_jwks_url_is_derived_from_issuer() -> None:
    seen: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        seen.append(str(request.url))
        return httpx.Response(200, json={"keys": [RSA_JWK]})

    import asyncio

    adapter = OIDCAdapter(
        issuer=ISSUER + "/",
        audience=AUDIENCE,
        http_client=httpx.AsyncClient(transport=httpx.MockTransport(handler)),
        clock=lambda: NOW,
    )
    asyncio.run(adapter.authenticate(_token(iss=ISSUER + "/")))
    assert seen == [ISSUER + "/.well-known/jwks.json"]


def test_no_supabase_dependency() -> None:
    import pathlib

    import platform_core.auth.oidc as module

    source = pathlib.Path(module.__file__).read_text(encoding="utf-8").lower()
    assert "supabase" not in source
