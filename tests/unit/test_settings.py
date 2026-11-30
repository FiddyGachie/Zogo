"""Unit tests for zogo_api.settings (task 2.1)."""

from __future__ import annotations

import logging
from collections.abc import Mapping

import pytest
from pydantic import ValidationError
from zogo_api.settings import (
    INSECURE_AUTH_MODE,
    Settings,
    issues_from_validation_error,
    load_settings,
    load_settings_or_exit,
    validate_app_settings_or_exit,
)

CANARY = "canary-secret-value-XYZ"
DB_URL = f"postgresql://zogo_platform:{CANARY}@localhost:5432/zogo"


def base_env(**overrides: str) -> dict[str, str]:
    env = {
        "ZOGO_ENV": "local",
        "ZOGO_AUTH_MODE": "local_test",
        "ZOGO_DATABASE_URL": DB_URL,
    }
    env.update(overrides)
    return env


def issues_for(env: Mapping[str, str]) -> dict[str, str]:
    with pytest.raises(ValidationError) as info:
        load_settings(env)
    return {i.variable: i.code for i in issues_from_validation_error(info.value)}


def test_explicit_mapping_ignores_process_environment(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("ZOGO_ENV", "test")
    monkeypatch.setenv("ZOGO_AUTH_MODE", "local_test")
    monkeypatch.setenv("ZOGO_DATABASE_URL", DB_URL)
    env = {k: v for k, v in base_env().items() if k != "ZOGO_ENV"}
    assert issues_for(env) == {"ZOGO_ENV": "missing"}
    assert load_settings(None).env == "test"


def test_defaults_and_secret_handling() -> None:
    s = load_settings(base_env())
    assert s.env == "local"
    assert s.oidc_allowed_algs == ("RS256", "ES256")
    assert s.oidc_jwks_cache_seconds == 3600
    assert s.oidc_jwks_url is None
    assert s.storage_max_object_bytes == 26214400
    assert (s.worker_poll_interval_seconds, s.worker_lease_seconds) == (5, 60)
    assert CANARY not in repr(s)
    assert CANARY not in str(s)
    assert s.database_url.get_secret_value() == DB_URL


def test_oidc_settings_parse() -> None:
    s = load_settings(
        base_env(
            ZOGO_AUTH_MODE="oidc",
            ZOGO_OIDC_ISSUER="https://idp.example.test",
            ZOGO_OIDC_AUDIENCE="zogo",
            ZOGO_OIDC_ALLOWED_ALGS="ES256, RS256",
        )
    )
    assert s.oidc_allowed_algs == ("ES256", "RS256")


@pytest.mark.parametrize("variable", ["ZOGO_ENV", "ZOGO_AUTH_MODE", "ZOGO_DATABASE_URL"])
def test_missing_required_variable_is_named(variable: str) -> None:
    env = base_env()
    del env[variable]
    assert issues_for(env) == {variable: "missing"}


@pytest.mark.parametrize("value", ["dev", "prod", "LOCAL", "Production"])
def test_invalid_env_value_rejected(value: str) -> None:
    assert "ZOGO_ENV" in issues_for(base_env(ZOGO_ENV=value))


@pytest.mark.parametrize("env", ["staging", "production"])
def test_local_test_forbidden_in_strict_environments(env: str) -> None:
    assert issues_for(base_env(ZOGO_ENV=env)) == {"ZOGO_AUTH_MODE": INSECURE_AUTH_MODE}


@pytest.mark.parametrize("env", ["local", "test"])
def test_local_test_allowed_in_local_and_test(env: str) -> None:
    assert load_settings(base_env(ZOGO_ENV=env)).auth_mode == "local_test"


def test_oidc_mode_requires_issuer_and_audience() -> None:
    assert issues_for(base_env(ZOGO_AUTH_MODE="oidc")) == {
        "ZOGO_OIDC_ISSUER": "missing",
        "ZOGO_OIDC_AUDIENCE": "missing",
    }


def test_oidc_issuer_must_not_be_local_issuer() -> None:
    env = base_env(ZOGO_AUTH_MODE="oidc", ZOGO_OIDC_ISSUER="zogo-local", ZOGO_OIDC_AUDIENCE="a")
    assert list(issues_for(env)) == ["ZOGO_OIDC_ISSUER"]


@pytest.mark.parametrize("algs", ["none", "NONE", "RS256,none", "HS256", "RS256,hs512", ","])
def test_disallowed_algorithms_rejected(algs: str) -> None:
    assert "ZOGO_OIDC_ALLOWED_ALGS" in issues_for(base_env(ZOGO_OIDC_ALLOWED_ALGS=algs))


@pytest.mark.parametrize(
    ("poll", "lease", "ok"),
    [("1", "10", True), ("60", "900", True), ("5", "11", True), ("5", "10", False)],
)
def test_worker_lease_must_exceed_twice_poll(poll: str, lease: str, ok: bool) -> None:
    env = base_env(ZOGO_WORKER_POLL_INTERVAL_SECONDS=poll, ZOGO_WORKER_LEASE_SECONDS=lease)
    if ok:
        assert load_settings(env).worker_lease_seconds == int(lease)
    else:
        with pytest.raises(ValidationError) as info:
            load_settings(env)
        message = " ".join(i.message for i in issues_from_validation_error(info.value))
        assert "ZOGO_WORKER_LEASE_SECONDS" in message
        assert "ZOGO_WORKER_POLL_INTERVAL_SECONDS" in message


@pytest.mark.parametrize(
    ("variable", "value"),
    [
        ("ZOGO_WORKER_POLL_INTERVAL_SECONDS", "0"),
        ("ZOGO_WORKER_POLL_INTERVAL_SECONDS", "61"),
        ("ZOGO_WORKER_LEASE_SECONDS", "9"),
        ("ZOGO_WORKER_LEASE_SECONDS", "901"),
        ("ZOGO_WORKER_LEASE_SECONDS", "abc"),
    ],
)
def test_worker_ranges(variable: str, value: str) -> None:
    assert variable in issues_for(base_env(**{variable: value}))


@pytest.mark.parametrize("env", ["staging", "production"])
def test_short_secret_rejected_in_strict_environments(env: str) -> None:
    got = issues_for(
        base_env(
            ZOGO_ENV=env,
            ZOGO_AUTH_MODE="oidc",
            ZOGO_OIDC_ISSUER="https://idp.example.test",
            ZOGO_OIDC_AUDIENCE="zogo",
            ZOGO_DATABASE_URL="short",
        )
    )
    assert got == {"ZOGO_DATABASE_URL": "too_short"}


def test_short_secret_allowed_in_local() -> None:
    assert load_settings(base_env(ZOGO_DATABASE_URL="short")).env == "local"


def test_multiple_issues_reported_per_variable() -> None:
    got = issues_for(base_env(ZOGO_ENV="production", ZOGO_WORKER_LEASE_SECONDS="10"))
    assert set(got) == {"ZOGO_AUTH_MODE", "ZOGO_WORKER_LEASE_SECONDS"}


def test_empty_values_count_as_unset() -> None:
    assert issues_for(base_env(ZOGO_DATABASE_URL="")) == {"ZOGO_DATABASE_URL": "missing"}


def test_non_zogo_variables_are_ignored() -> None:
    assert load_settings(base_env(PATH="x", ZOGO_DATABASE_URL_CLOUD="y")).env == "local"


def test_settings_are_frozen() -> None:
    s = load_settings(base_env())
    with pytest.raises(ValidationError):
        s.env = "test"


def test_startup_exits_nonzero_with_one_record_per_variable_and_no_values(
    caplog: pytest.LogCaptureFixture,
) -> None:
    env = base_env(
        ZOGO_ENV="production",
        ZOGO_WORKER_POLL_INTERVAL_SECONDS="999",
        ZOGO_OIDC_ALLOWED_ALGS=f"HS256,{CANARY}",
        ZOGO_DATABASE_URL=CANARY[:4],
    )
    with caplog.at_level(logging.ERROR, logger="zogo_api.settings"):
        with pytest.raises(SystemExit) as exit_info:
            load_settings_or_exit(env)
    assert exit_info.value.code == 1
    named = [str(getattr(r, "variable", None)) for r in caplog.records]
    assert sorted(named) == sorted(set(named))
    # Field-level errors are reported first; cross-field rules run once fields are valid.
    assert set(named) == {"ZOGO_WORKER_POLL_INTERVAL_SECONDS", "ZOGO_OIDC_ALLOWED_ALGS"}
    for record in caplog.records:
        text = record.getMessage() + str(record.__dict__)
        assert CANARY not in text
        assert "999" not in record.getMessage()


def test_startup_logs_insecure_auth_mode_code(caplog: pytest.LogCaptureFixture) -> None:
    with caplog.at_level(logging.ERROR, logger="zogo_api.settings"):
        with pytest.raises(SystemExit) as exit_info:
            load_settings_or_exit(base_env(ZOGO_ENV="production", ZOGO_DATABASE_URL=DB_URL))
    assert exit_info.value.code == 1
    assert INSECURE_AUTH_MODE in caplog.text
    assert CANARY not in caplog.text


def test_load_settings_or_exit_returns_settings_when_valid() -> None:
    assert isinstance(load_settings_or_exit(base_env()), Settings)


def test_app_settings_exit_names_missing_variable_without_value(
    caplog: pytest.LogCaptureFixture,
) -> None:
    settings = load_settings(base_env())
    env = {"ZOGO_DATABASE_URL_CLOUD": CANARY, "ZOGO_STORAGE_ACCESS_KEY_CLOUD": CANARY}
    with caplog.at_level(logging.ERROR, logger="zogo_api.settings"):
        with pytest.raises(SystemExit) as exit_info:
            validate_app_settings_or_exit(["cloud"], settings, env)
    assert exit_info.value.code == 1
    assert [getattr(r, "variable", None) for r in caplog.records] == [
        "ZOGO_STORAGE_SECRET_KEY_CLOUD"
    ]
    assert CANARY not in caplog.text
