"""Unit-test hermeticity: ambient ``ZOGO_*`` variables (shell or root ``.env``) never leak in."""

from __future__ import annotations

import os
from collections.abc import Iterator

import pytest
from platform_core.config import dotenv


@pytest.fixture(autouse=True)
def _hermetic_zogo_environment(monkeypatch: pytest.MonkeyPatch) -> Iterator[None]:
    """Remove every ``ZOGO_*`` variable for the test; monkeypatch restores them afterwards.

    Applies to ``tests/unit`` only, so integration tests keep ``ZOGO_TEST_DATABASE_URL``.
    Tests that need a variable set it themselves with ``monkeypatch.setenv``.
    """
    for name in [n for n in os.environ if n.startswith("ZOGO_")]:
        monkeypatch.delenv(name, raising=False)
    # Alembic's env.py and the scripts always load .env now; in-process unit runs must not read
    # the real one. Subprocess-based tests get no such patch and set every variable they need.
    monkeypatch.setattr(dotenv, "load_project_dotenv", lambda *a, **k: 0)
    yield
