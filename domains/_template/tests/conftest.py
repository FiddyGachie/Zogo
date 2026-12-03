"""Shared fixtures for the {{app_title}} domain tests."""

from __future__ import annotations

import os
from collections.abc import Iterator
from datetime import UTC, datetime
from uuid import UUID

import pytest
from {{package_name}}.repositories import InMemory{{AppTitle}}Repository
from {{package_name}}.services import {{AppTitle}}Service, default_service
from {{package_name}}.settings import ENV_PREFIX, get_settings


@pytest.fixture
def tenant_a() -> UUID:
    return UUID("00000000-0000-4000-8000-00000000a001")


@pytest.fixture
def tenant_b() -> UUID:
    return UUID("00000000-0000-4000-8000-00000000b001")


@pytest.fixture
def fixed_now() -> datetime:
    return datetime(2026, 1, 1, 12, 0, tzinfo=UTC)


@pytest.fixture
def repo(fixed_now: datetime) -> InMemory{{AppTitle}}Repository:
    return InMemory{{AppTitle}}Repository(clock=lambda: fixed_now)


@pytest.fixture
def service(repo: InMemory{{AppTitle}}Repository) -> {{AppTitle}}Service:
    return {{AppTitle}}Service(repo)


@pytest.fixture(autouse=True)
def _fresh_singletons(monkeypatch: pytest.MonkeyPatch) -> Iterator[None]:
    """Each test starts with no cached settings or service and no domain variables set."""
    for name in [key for key in os.environ if key.startswith(ENV_PREFIX)]:
        monkeypatch.delenv(name, raising=False)
    get_settings.cache_clear()
    default_service.cache_clear()
    yield
    get_settings.cache_clear()
    default_service.cache_clear()
