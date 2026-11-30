"""Shared pytest configuration."""

from __future__ import annotations

import os
from collections.abc import Sequence
from pathlib import Path

import pytest
from platform_core.config.dotenv import load_project_dotenv

ROOT = Path(__file__).resolve().parent.parent
UNIT_DIR = Path(__file__).resolve().parent / "unit"


def is_unit_only_run(args: Sequence[str], base: Path) -> bool:
    """True when every pytest path argument lies under ``tests/unit`` (none means whole suite)."""
    paths = [a.split("::", 1)[0] for a in args if a and not a.startswith("-")]
    if not paths:
        return False
    return all((base / p).resolve().is_relative_to(UNIT_DIR) for p in paths)


def pytest_configure(config: pytest.Config) -> None:
    """Load ``.env``; only an offline unit-only run may skip it via ``ZOGO_SKIP_DOTENV``.

    Any run that can collect ``tests/integration`` (or anything outside ``tests/unit``) always
    loads ``.env``, so a flag leaked into a shared shell cannot starve the integration suite.
    """
    unit_only = is_unit_only_run(config.args, Path(str(config.invocation_params.dir)))
    load_project_dotenv(ROOT, honor_skip=unit_only)


def pytest_runtest_setup(item: pytest.Item) -> None:
    """Fail (never skip) integration tests when the test database is not configured."""
    if item.get_closest_marker("integration") is not None and not os.environ.get(
        "ZOGO_TEST_DATABASE_URL"
    ):
        pytest.fail(
            "ZOGO_TEST_DATABASE_URL is not set; integration tests require a PostgreSQL database",
            pytrace=False,
        )
