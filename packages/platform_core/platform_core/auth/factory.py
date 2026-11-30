"""``build_auth_adapter``: choose the Auth_Adapter from settings (Requirements 3.1, 4.2).

``platform_core`` must not import the API package, so the settings are described by the
``AuthSettings`` Protocol, which ``zogo_api.settings.Settings`` satisfies structurally.
"""

from __future__ import annotations

from collections.abc import Sequence
from typing import Protocol

import httpx

from . import AuthAdapter
from .local_test import (
    LOCAL_TEST_ENVIRONMENTS,
    InsecureAuthModeError,
    LocalTestAuth,
    SubjectLookup,
)
from .oidc import OIDCAdapter


class AuthSettings(Protocol):
    """The settings read by ``build_auth_adapter``."""

    @property
    def env(self) -> str: ...
    @property
    def auth_mode(self) -> str: ...
    @property
    def oidc_issuer(self) -> str | None: ...
    @property
    def oidc_audience(self) -> str | None: ...
    @property
    def oidc_allowed_algs(self) -> Sequence[str]: ...
    @property
    def oidc_jwks_cache_seconds(self) -> int: ...
    @property
    def oidc_jwks_url(self) -> str | None: ...


def build_auth_adapter(
    settings: AuthSettings,
    *,
    subject_lookup: SubjectLookup | None = None,
    http_client: httpx.AsyncClient | None = None,
) -> AuthAdapter:
    """Return the adapter for ``settings.auth_mode``.

    ``local_test`` needs ``subject_lookup`` and is refused (``InsecureAuthModeError``) unless
    ``settings.env`` is ``local`` or ``test``. ``oidc`` needs an issuer and audience.
    """
    if settings.auth_mode == "local_test":
        if settings.env not in LOCAL_TEST_ENVIRONMENTS:
            raise InsecureAuthModeError
        if subject_lookup is None:
            raise ValueError("local_test auth requires a subject lookup")
        return LocalTestAuth(env=settings.env, lookup=subject_lookup)
    if settings.auth_mode == "oidc":
        if not settings.oidc_issuer or not settings.oidc_audience:
            raise ValueError("oidc auth requires an issuer and an audience")
        return OIDCAdapter(
            issuer=settings.oidc_issuer,
            audience=settings.oidc_audience,
            jwks_url=settings.oidc_jwks_url,
            allowed_algs=tuple(settings.oidc_allowed_algs),
            jwks_cache_seconds=settings.oidc_jwks_cache_seconds,
            http_client=http_client,
        )
    raise ValueError("unknown auth mode")
