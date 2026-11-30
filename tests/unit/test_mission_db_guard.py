"""Offline tests for the database-test startup guards (task 1.5). No database is contacted."""

from __future__ import annotations

from types import SimpleNamespace
from typing import Any, cast

import pytest

from tests.conftest import pytest_runtest_setup
from tests.integration.test_mission_engine_db_integration import (
    ADMIN_URL,
    _admin_engine_or_fail,
)


def _item(*, integration: bool) -> pytest.Item:
    marker = object() if integration else None
    item: Any = SimpleNamespace(get_closest_marker=lambda _name: marker)
    return cast(pytest.Item, item)


def test_integration_tests_fail_naming_the_test_database_variable_when_unset(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.delenv("ZOGO_TEST_DATABASE_URL", raising=False)
    with pytest.raises(pytest.fail.Exception, match="ZOGO_TEST_DATABASE_URL"):
        pytest_runtest_setup(_item(integration=True))
    pytest_runtest_setup(_item(integration=False))  # unit tests are not guarded


def test_unit_guard_passes_when_the_variable_is_set(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("ZOGO_TEST_DATABASE_URL", "postgresql://unused")
    pytest_runtest_setup(_item(integration=True))


@pytest.mark.parametrize("value", [None, "", "   "])
def test_admin_engine_helper_fails_naming_the_admin_variable(
    monkeypatch: pytest.MonkeyPatch, value: str | None
) -> None:
    if value is None:
        monkeypatch.delenv(ADMIN_URL, raising=False)
    else:
        monkeypatch.setenv(ADMIN_URL, value)
    with pytest.raises(pytest.fail.Exception, match=ADMIN_URL):
        _admin_engine_or_fail()
