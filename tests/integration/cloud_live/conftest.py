"""Session fixture and options of the opt-in Live_Tests (cloud-security Requirement 29).

These tests send real read requests to GitHub and GitLab. They carry the marker
``live_provider`` and ``pyproject.toml`` deselects it by default. A provider runs only when its
``ZOGO_CLOUD_LIVE_TEST_*`` variables and the credential variable they name are set; otherwise the
tests skip with a reason that names the missing variables and never a value.
"""

from __future__ import annotations

import os
from pathlib import Path

import pytest

from tests.integration.cloud_live.live_checks import LiveSession

ROOT = Path(__file__).resolve().parents[3]


def pytest_addoption(parser: pytest.Parser) -> None:
    parser.addoption(
        "--write-live-evidence",
        action="store_true",
        default=False,
        help="write docs/evidence/cloud-provider-live-*.json after an executed live run",
    )


@pytest.fixture(scope="module", autouse=True)
def _migrated_and_seeded() -> None:
    """Replaces the database fixture of ``tests/integration/conftest.py``: these tests need no
    PostgreSQL and must not touch it."""
    return None


@pytest.fixture(scope="session")
def live_session() -> LiveSession:
    return LiveSession(os.environ)


@pytest.fixture(scope="session")
def write_live_evidence(request: pytest.FixtureRequest) -> bool:
    return bool(request.config.getoption("--write-live-evidence"))


@pytest.fixture(scope="session")
def repo_root() -> Path:
    return ROOT
