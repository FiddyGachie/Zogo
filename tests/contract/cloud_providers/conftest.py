"""Hermetic setup for the Cloud provider contract tests (no network beyond 127.0.0.1)."""

from __future__ import annotations

import os
import ssl
from collections.abc import Callable, Iterator
from typing import Any

import pytest
from platform_core.config import dotenv

from tests.contract.cloud_providers.provider_harness import Handler, Rig, network_rig

_TRUST_STORE = ssl.create_default_context()


@pytest.fixture(autouse=True)
def _fast_trust_store(monkeypatch: pytest.MonkeyPatch) -> None:
    """Build the system trust store once: every request would reload it (about 0.7 s on Windows)."""
    monkeypatch.setattr(ssl, "create_default_context", lambda *a, **k: _TRUST_STORE)


@pytest.fixture(autouse=True)
def _hermetic_zogo_environment(monkeypatch: pytest.MonkeyPatch) -> Iterator[None]:
    """Ambient ``ZOGO_*`` variables (shell or root ``.env``) never reach these tests."""
    for name in [n for n in os.environ if n.startswith("ZOGO_")]:
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setattr(dotenv, "load_project_dotenv", lambda *a, **k: 0)
    yield


@pytest.fixture
def network() -> Iterator[Callable[..., Rig]]:
    """Build ``github`` or ``gitlab`` rigs; at teardown every request must be GET or HEAD."""
    rigs: list[Rig] = []

    def _build(provider: str, handler: Handler, **options: Any) -> Rig:
        rig = network_rig(provider, handler, **options)
        rigs.append(rig)
        return rig

    yield _build
    try:
        for rig in rigs:
            assert rig.methods <= {"GET", "HEAD"}, rig.methods
    finally:
        for rig in rigs:
            rig.close()
