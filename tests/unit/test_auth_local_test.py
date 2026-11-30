"""Unit tests for LocalTestAuth and build_auth_adapter (task 6.3; R4.1 4.2 4.3 4.6 4.7 18.5)."""

from __future__ import annotations

import logging

import pytest
from platform_core.auth import AuthFailure
from platform_core.auth.factory import build_auth_adapter
from platform_core.auth.local_test import InsecureAuthModeError, LocalTestAuth
from platform_core.auth.oidc import OIDCAdapter
from platform_core.seed.constants import LOCAL_ISSUER, MEMBERSHIPS
from zogo_api.settings import Settings, load_settings

pytestmark = pytest.mark.anyio

SEEDED = sorted({m.subject for m in MEMBERSHIPS})


@pytest.fixture
def anyio_backend() -> str:
    return "asyncio"


class _SeedLookup:
    def __init__(self) -> None:
        self.calls: list[tuple[str, str]] = []

    async def is_known(self, issuer: str, subject: str) -> bool:
        self.calls.append((issuer, subject))
        return issuer == LOCAL_ISSUER and subject in SEEDED


class _BrokenLookup:
    async def is_known(self, issuer: str, subject: str) -> bool:
        raise RuntimeError("db password=hunter2")


def _settings(**overrides: str) -> Settings:
    env = {
        "ZOGO_ENV": "local",
        "ZOGO_AUTH_MODE": "local_test",
        "ZOGO_DATABASE_URL": "postgresql://u:change-me@localhost:5432/zogo",
    }
    env.update(overrides)
    return load_settings(env)


@pytest.mark.parametrize("env", ["local", "test"])
@pytest.mark.parametrize("subject", SEEDED)
async def test_seeded_subject_is_accepted(env: str, subject: str) -> None:
    lookup = _SeedLookup()
    identity = await LocalTestAuth(env=env, lookup=lookup).authenticate(f"test:{subject}")
    assert identity.key == (LOCAL_ISSUER, subject)
    assert lookup.calls == [(LOCAL_ISSUER, subject)]


@pytest.mark.parametrize(
    "token",
    ["", "test:", "test:mallory", "TEST:alice", "alice", "test: alice", "test:alice\n", "test:a/b"]
    + ["test:" + "a" * 65, "Bearer test:alice", "test:alice:extra"],
)
async def test_other_tokens_are_unauthenticated(token: str) -> None:
    with pytest.raises(AuthFailure) as info:
        await LocalTestAuth(env="local", lookup=_SeedLookup()).authenticate(token)
    assert info.value.reason == "unauthenticated"


@pytest.mark.parametrize("env", ["staging", "production", "dev", ""])
def test_construction_refused_outside_local_and_test(env: str) -> None:
    with pytest.raises(InsecureAuthModeError) as info:
        LocalTestAuth(env=env, lookup=_SeedLookup())
    assert info.value.code == "insecure_auth_mode"


@pytest.mark.parametrize("env", ["staging", "production"])
async def test_defence_in_depth_rejects_test_tokens(env: str) -> None:
    adapter = LocalTestAuth(env="local", lookup=_SeedLookup())
    adapter._env = env
    with pytest.raises(AuthFailure) as info:
        await adapter.authenticate("test:alice")
    assert info.value.reason == "unauthenticated"


async def test_success_logs_warning_with_auth_mode(caplog: pytest.LogCaptureFixture) -> None:
    with caplog.at_level(logging.DEBUG):
        await LocalTestAuth(env="local", lookup=_SeedLookup()).authenticate("test:alice")
    records = [r for r in caplog.records if r.name == "platform_core.auth.local_test"]
    assert [r.levelno for r in records] == [logging.WARNING]
    assert records[0].auth_mode == "local_test"  # type: ignore[attr-defined]


async def test_lookup_failure_is_provider_unavailable_without_leaking(
    caplog: pytest.LogCaptureFixture,
) -> None:
    with pytest.raises(AuthFailure) as info:
        await LocalTestAuth(env="local", lookup=_BrokenLookup()).authenticate("test:alice")
    assert info.value.reason == "provider_unavailable"
    assert "hunter2" not in caplog.text


# ---------------------------------------------------------------- factory


def test_factory_builds_local_test_auth() -> None:
    adapter = build_auth_adapter(_settings(), subject_lookup=_SeedLookup())
    assert isinstance(adapter, LocalTestAuth)


def test_factory_local_test_requires_lookup() -> None:
    with pytest.raises(ValueError, match="lookup"):
        build_auth_adapter(_settings())


class _Fake:
    env = "production"
    auth_mode = "local_test"
    oidc_issuer = None
    oidc_audience = None
    oidc_allowed_algs = ("RS256",)
    oidc_jwks_cache_seconds = 3600
    oidc_jwks_url = None


@pytest.mark.parametrize("env", ["staging", "production"])
def test_factory_refuses_local_test_in_strict_environments(env: str) -> None:
    fake = _Fake()
    fake.env = env
    with pytest.raises(InsecureAuthModeError):
        build_auth_adapter(fake, subject_lookup=_SeedLookup())


def test_factory_builds_oidc_adapter() -> None:
    settings = _settings(
        ZOGO_AUTH_MODE="oidc",
        ZOGO_OIDC_ISSUER="https://idp.example.test/auth/v1",
        ZOGO_OIDC_AUDIENCE="zogo-api",
        ZOGO_OIDC_JWKS_URL="https://keys.example.test/jwks.json",
    )
    adapter = build_auth_adapter(settings)
    assert isinstance(adapter, OIDCAdapter)
    assert adapter._jwks_url == "https://keys.example.test/jwks.json"


def test_factory_oidc_default_jwks_url_derives_from_issuer() -> None:
    settings = _settings(
        ZOGO_AUTH_MODE="oidc",
        ZOGO_OIDC_ISSUER="https://idp.example.test/auth/v1",
        ZOGO_OIDC_AUDIENCE="zogo-api",
    )
    adapter = build_auth_adapter(settings)
    assert isinstance(adapter, OIDCAdapter)
    assert adapter._jwks_url == "https://idp.example.test/auth/v1/.well-known/jwks.json"
