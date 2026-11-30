"""Unit tests for platform_core.apps.naming (task 2.1)."""

from __future__ import annotations

import pytest
from platform_core.apps.naming import app_setting_names, validate_app_settings


def test_names_for_cloud() -> None:
    n = app_setting_names("cloud")
    assert n.database_url == "ZOGO_DATABASE_URL_CLOUD"
    assert n.storage_access_key == "ZOGO_STORAGE_ACCESS_KEY_CLOUD"
    assert n.storage_secret_key == "ZOGO_STORAGE_SECRET_KEY_CLOUD"  # noqa: S105 (env var name)
    assert n.approval_ttl_seconds == "ZOGO_APPROVAL_TTL_SECONDS_CLOUD"
    assert n.role == "zogo_app_cloud"
    assert n.schema == "app_cloud"


def test_approval_ttl_is_named_but_not_required() -> None:
    n = app_setting_names("reference_third")
    assert n.approval_ttl_seconds not in n.required_variables
    assert n.approval_ttl_seconds in n.all_variables
    assert n.database_url == "ZOGO_DATABASE_URL_REFERENCE_THIRD"


@pytest.mark.parametrize("bad", ["", "ab", "Cloud", "1abc", "a-b-c", "x" * 33, "../x"])
def test_invalid_app_id_rejected(bad: str) -> None:
    with pytest.raises(ValueError, match="app_id"):
        app_setting_names(bad)


def full_env(app_id: str, value: str = "x" * 12) -> dict[str, str]:
    return {name: value for name in app_setting_names(app_id).required_variables}


def test_validate_passes_when_all_set_and_ttl_absent() -> None:
    assert validate_app_settings(["cloud", "home"], {**full_env("cloud"), **full_env("home")}) == []


def test_validate_names_each_missing_variable_without_values() -> None:
    env = {"ZOGO_DATABASE_URL_CLOUD": "secret-canary-value"}
    issues = validate_app_settings(["cloud"], env)
    assert [i.variable for i in issues] == [
        "ZOGO_STORAGE_ACCESS_KEY_CLOUD",
        "ZOGO_STORAGE_SECRET_KEY_CLOUD",
    ]
    assert all(i.code == "missing" for i in issues)
    assert all("secret-canary-value" not in i.message for i in issues)


def test_validate_treats_blank_as_missing() -> None:
    env = {**full_env("cloud"), "ZOGO_DATABASE_URL_CLOUD": "  "}
    assert [i.variable for i in validate_app_settings(["cloud"], env)] == [
        "ZOGO_DATABASE_URL_CLOUD"
    ]


def test_validate_short_secret_only_in_strict_environments() -> None:
    env = full_env("cloud", "short")
    assert validate_app_settings(["cloud"], env, env="local") == []
    issues = validate_app_settings(["cloud"], env, env="production")
    assert {i.code for i in issues} == {"too_short"}
    assert len(issues) == 3
