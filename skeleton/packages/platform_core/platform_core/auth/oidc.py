"""OIDC_Adapter with JWKS caching (Requirements 3.2, 3.3, 3.6, 3.7, 3.8, 4.8).

Uses PyJWT (generic JOSE) and ``httpx``. No identity-provider-specific package is imported, so any
OIDC-compliant provider works by configuration alone.

Validation order: parse header, reject ``alg`` outside the allowlist, resolve the key by ``kid``,
verify the signature, then check ``iss``, ``aud``, ``exp``, ``nbf`` (60 second skew) and ``sub``.
Every failure raises ``AuthFailure`` with a fixed reason. The token, issuer, audience and library
text are never put in the exception or in log messages.
"""

from __future__ import annotations

import asyncio
import logging
import time
from collections.abc import Callable, Collection
from typing import Any, Final

import httpx
import jwt
from jwt import PyJWK

from . import AuthFailure, Identity

LOCAL_ISSUER: Final = "zogo-local"
CLOCK_SKEW_SECONDS: Final = 60
DEFAULT_ALLOWED_ALGS: Final[tuple[str, ...]] = ("RS256", "ES256")
DEFAULT_CACHE_SECONDS: Final = 3600
DEFAULT_REFETCH_MIN_INTERVAL_SECONDS: Final = 30.0
_FETCH_TIMEOUT_SECONDS: Final = 5.0

_logger = logging.getLogger("platform_core.auth.oidc")


class _JwksUnavailableError(Exception):
    """Internal: the JWKS endpoint could not be read or returned unusable data."""


def _is_unsafe_alg(alg: str) -> bool:
    upper = alg.upper()
    return upper == "NONE" or upper.startswith("HS")


class OIDCAdapter:
    """Validate bearer JWTs against the JWKS of a configured OIDC issuer."""

    def __init__(
        self,
        *,
        issuer: str,
        audience: str,
        jwks_url: str | None = None,
        allowed_algs: Collection[str] = DEFAULT_ALLOWED_ALGS,
        jwks_cache_seconds: int = DEFAULT_CACHE_SECONDS,
        refetch_min_interval_seconds: float = DEFAULT_REFETCH_MIN_INTERVAL_SECONDS,
        http_client: httpx.AsyncClient | None = None,
        clock: Callable[[], float] = time.time,
        monotonic: Callable[[], float] = time.monotonic,
    ) -> None:
        if not issuer or not audience:
            raise ValueError("issuer and audience are required")
        if issuer == LOCAL_ISSUER:
            raise ValueError("issuer must not be the local test issuer")
        algs = tuple(allowed_algs)
        if not algs or any(_is_unsafe_alg(a) for a in algs):
            raise ValueError("allowed algorithms must be non-empty and exclude none and HMAC")
        if jwks_cache_seconds < 1:
            raise ValueError("jwks_cache_seconds must be at least 1")
        self._issuer = issuer
        self._audience = audience
        self._jwks_url = jwks_url or f"{issuer.rstrip('/')}/.well-known/jwks.json"
        self._allowed_algs = algs
        self._ttl = float(jwks_cache_seconds)
        self._min_refetch = refetch_min_interval_seconds
        self._client = http_client or httpx.AsyncClient(timeout=_FETCH_TIMEOUT_SECONDS)
        self._clock = clock
        self._monotonic = monotonic
        self._keys: dict[str, PyJWK] = {}
        self._fetched_at: float | None = None
        self._last_attempt_at: float | None = None
        self._lock = asyncio.Lock()

    async def authenticate(self, bearer_token: str) -> Identity:
        """Return the validated Identity or raise ``AuthFailure``."""
        if not bearer_token or bearer_token.count(".") != 2:
            raise AuthFailure("unauthenticated")
        try:
            header = jwt.get_unverified_header(bearer_token)
        except jwt.PyJWTError:
            raise AuthFailure("unauthenticated") from None
        alg = header.get("alg")
        if not isinstance(alg, str) or alg not in self._allowed_algs:
            raise AuthFailure("unauthenticated")
        kid = header.get("kid")
        if not isinstance(kid, str) or not kid:
            raise AuthFailure("unauthenticated")

        key = await self._resolve_key(kid)
        try:
            claims: dict[str, Any] = jwt.decode(
                bearer_token,
                key=key.key,
                algorithms=[alg],
                options={
                    "verify_signature": True,
                    "verify_exp": False,
                    "verify_nbf": False,
                    "verify_iat": False,
                    "verify_aud": False,
                    "verify_iss": False,
                },
            )
        except (jwt.PyJWTError, ValueError, TypeError):
            raise AuthFailure("unauthenticated") from None
        return self._check_claims(claims)

    def _check_claims(self, claims: dict[str, Any]) -> Identity:
        issuer = claims.get("iss")
        if issuer == LOCAL_ISSUER or issuer != self._issuer:
            raise AuthFailure("unauthenticated")
        aud = claims.get("aud")
        audiences = [aud] if isinstance(aud, str) else aud
        if not isinstance(audiences, list) or self._audience not in audiences:
            raise AuthFailure("unauthenticated")
        now = self._clock()
        exp = claims.get("exp")
        if isinstance(exp, bool) or not isinstance(exp, int | float):
            raise AuthFailure("unauthenticated")
        if exp <= now - CLOCK_SKEW_SECONDS:
            raise AuthFailure("unauthenticated")
        if "nbf" in claims:
            nbf = claims["nbf"]
            if isinstance(nbf, bool) or not isinstance(nbf, int | float):
                raise AuthFailure("unauthenticated")
            if nbf > now + CLOCK_SKEW_SECONDS:
                raise AuthFailure("unauthenticated")
        subject = claims.get("sub")
        if not isinstance(subject, str) or not subject.strip():
            raise AuthFailure("unauthenticated")
        return Identity(subject=subject, issuer=self._issuer)

    def _cache_is_fresh(self) -> bool:
        return self._fetched_at is not None and (self._monotonic() - self._fetched_at) < self._ttl

    async def _resolve_key(self, kid: str) -> PyJWK:
        async with self._lock:
            if self._cache_is_fresh():
                key = self._keys.get(kid)
                if key is not None:
                    return key
                # Unknown kid: one refetch, rate limited.
                if not self._may_refetch():
                    raise AuthFailure("unauthenticated")
                try:
                    await self._refresh()
                except _JwksUnavailableError:
                    # A fresh cache exists, so the provider outage is not the cause.
                    raise AuthFailure("unauthenticated") from None
            else:
                try:
                    await self._refresh()
                except _JwksUnavailableError:
                    raise AuthFailure("provider_unavailable") from None
            key = self._keys.get(kid)
            if key is None:
                raise AuthFailure("unauthenticated")
            return key

    def _may_refetch(self) -> bool:
        last = self._last_attempt_at
        return last is None or (self._monotonic() - last) >= self._min_refetch

    async def _refresh(self) -> None:
        self._last_attempt_at = self._monotonic()
        try:
            response = await self._client.get(self._jwks_url)
            response.raise_for_status()
            body = response.json()
        except (httpx.HTTPError, ValueError) as exc:
            _logger.warning("jwks_fetch_failed", extra={"error_type": type(exc).__name__})
            raise _JwksUnavailableError from None
        raw_keys = body.get("keys") if isinstance(body, dict) else None
        if not isinstance(raw_keys, list):
            _logger.warning("jwks_invalid_document")
            raise _JwksUnavailableError
        keys: dict[str, PyJWK] = {}
        for raw in raw_keys:
            if not isinstance(raw, dict):
                continue
            kid = raw.get("kid")
            if not isinstance(kid, str) or not kid:
                continue
            try:
                keys[kid] = PyJWK(raw)
            except (jwt.PyJWTError, ValueError, TypeError):
                continue
        self._keys = keys
        self._fetched_at = self._monotonic()

    async def aclose(self) -> None:
        """Close the HTTP client."""
        await self._client.aclose()


__all__ = [
    "CLOCK_SKEW_SECONDS",
    "DEFAULT_ALLOWED_ALGS",
    "DEFAULT_CACHE_SECONDS",
    "LOCAL_ISSUER",
    "OIDCAdapter",
]
