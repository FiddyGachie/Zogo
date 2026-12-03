"""Task 1.5: Home settings validation, provider gate and `.env.example` coverage.

Covers Requirements 11.2, 21.1 and 21.2: out-of-range and cross-field Home variables exit
non-zero naming the variable and never its value, ``ZOGO_HOME_ACTION_PROVIDER`` accepts only
``simulator`` with the error code ``provider_not_supported``, and every Home setting appears
in ``.env.example``. The domain-level ``HomeSettings`` model is validated alongside the
platform settings that load it from the environment.
"""

from __future__ import annotations

import logging
import re
from collections.abc import Mapping
from pathlib import Path

import pytest
from pydantic import ValidationError
from zogo_api.settings import (
    Settings,
    issues_from_validation_error,
    load_settings,
    load_settings_or_exit,
)
from zogo_home.settings import HomeSettings

ROOT_ENV_EXAMPLE = Path(__file__).resolve().parents[2] / ".env.example"
ASSIGNMENT = re.compile(r"^([A-Z][A-Z0-9_]*)=", re.M)


def base_env(**overrides: str) -> dict[str, str]:
    env = {
        "ZOGO_ENV": "local",
        "ZOGO_AUTH_MODE": "local_test",
        "ZOGO_DATABASE_URL": "postgresql://zogo_platform:secret@localhost:5432/zogo",
    }
    env.update(overrides)
    return env


def issues_for(env: Mapping[str, str]) -> dict[str, str]:
    with pytest.raises(ValidationError) as info:
        load_settings(env)
    return {i.variable: i.code for i in issues_from_validation_error(info.value)}


def home_settings_aliases() -> list[str]:
    return [
        str(field.validation_alias)
        for field in Settings.model_fields.values()
        if field.validation_alias and str(field.validation_alias).startswith("ZOGO_HOME_")
    ]


# --- defaults and env overrides -------------------------------------------------------------


def test_home_settings_defaults() -> None:
    s = load_settings(base_env())
    assert s.home_action_provider == "simulator"
    assert s.home_accept_real_readings is False
    assert s.home_max_body_bytes == 65536
    assert s.home_max_batch_readings == 100
    assert s.home_future_skew_tolerate_seconds == 5
    assert s.home_future_skew_reject_seconds == 30
    assert s.home_verify_settle_seconds == 5
    assert s.home_verify_window_seconds == 120
    assert s.home_offline_factor == 3
    assert s.home_reading_retention_days == 30
    assert s.home_model_profile == ""
    assert s.home_max_age_gas_lel_seconds == 60


def test_home_settings_env_overrides() -> None:
    s = load_settings(
        base_env(
            ZOGO_HOME_MAX_BODY_BYTES="4096",
            ZOGO_HOME_MAX_BATCH_READINGS="10",
            ZOGO_HOME_VERIFY_SETTLE_SECONDS="2",
            ZOGO_HOME_VERIFY_WINDOW_SECONDS="60",
            ZOGO_HOME_READING_RETENTION_DAYS="90",
            ZOGO_HOME_MODEL_PROFILE="home-investigator",
            ZOGO_HOME_MAX_AGE_GAS_LEL_SECONDS="90",
        )
    )
    assert s.home_max_body_bytes == 4096
    assert s.home_max_batch_readings == 10
    assert (s.home_verify_settle_seconds, s.home_verify_window_seconds) == (2, 60)
    assert s.home_reading_retention_days == 90
    assert s.home_model_profile == "home-investigator"
    assert s.home_max_age_gas_lel_seconds == 90


# --- out-of-range values ---------------------------------------------------------------------


@pytest.mark.parametrize(
    ("variable", "value"),
    [
        ("ZOGO_HOME_MAX_BODY_BYTES", "1023"),
        ("ZOGO_HOME_MAX_BODY_BYTES", "1048577"),
        ("ZOGO_HOME_MAX_BODY_BYTES", "abc"),
        ("ZOGO_HOME_MAX_BATCH_READINGS", "0"),
        ("ZOGO_HOME_MAX_BATCH_READINGS", "1001"),
        ("ZOGO_HOME_MAX_BACKFILL_SECONDS", "59"),
        ("ZOGO_HOME_MAX_BACKFILL_SECONDS", "604801"),
        ("ZOGO_HOME_FUTURE_SKEW_TOLERATE_SECONDS", "-1"),
        ("ZOGO_HOME_FUTURE_SKEW_REJECT_SECONDS", "0"),
        ("ZOGO_HOME_RATE_SENSOR_PER_MINUTE", "0"),
        ("ZOGO_HOME_OFFLINE_FACTOR", "1"),
        ("ZOGO_HOME_INCIDENT_COOLDOWN_SECONDS", "59"),
        ("ZOGO_HOME_MAX_AGE_WATER_LEAK_SECONDS", "0"),
        ("ZOGO_HOME_MAX_AGE_TEMPERATURE_SECONDS", "86401"),
        ("ZOGO_HOME_SIM_MAX_ADVANCE_SECONDS", "0"),
        ("ZOGO_HOME_OBSERVE_MAX_POLLS", "0"),
        ("ZOGO_HOME_SIM_STEP_SECONDS", "abc"),
        ("ZOGO_HOME_READING_RETENTION_DAYS", "0"),
        ("ZOGO_HOME_VERIFY_WINDOW_SECONDS", "0"),
        ("ZOGO_HOME_FLOW_STOPPED_MAX_L_PER_MIN", "-1"),
    ],
)
def test_out_of_range_home_variable_is_named(variable: str, value: str) -> None:
    assert variable in issues_for(base_env(**{variable: value}))


def test_startup_exits_non_zero_naming_each_home_variable_without_its_value(
    caplog: pytest.LogCaptureFixture,
) -> None:
    bad_value = "1048577"
    env = base_env(
        ZOGO_HOME_MAX_BODY_BYTES=bad_value,
        ZOGO_HOME_READING_RETENTION_DAYS="0",
    )
    with caplog.at_level(logging.ERROR, logger="zogo_api.settings"):
        with pytest.raises(SystemExit) as exit_info:
            load_settings_or_exit(env)
    assert exit_info.value.code == 1
    named = [str(getattr(record, "variable", None)) for record in caplog.records]
    assert named == ["ZOGO_HOME_MAX_BODY_BYTES", "ZOGO_HOME_READING_RETENTION_DAYS"]
    for record in caplog.records:
        assert bad_value not in record.getMessage()


# --- cross-field rules ------------------------------------------------------------------------


def test_tolerate_skew_above_reject_skew_is_rejected() -> None:
    got = issues_for(
        base_env(
            ZOGO_HOME_FUTURE_SKEW_TOLERATE_SECONDS="31",
            ZOGO_HOME_FUTURE_SKEW_REJECT_SECONDS="30",
        )
    )
    assert got == {"ZOGO_HOME_FUTURE_SKEW_TOLERATE_SECONDS": "invalid_skew"}


def test_tolerate_skew_equal_to_reject_skew_is_accepted() -> None:
    s = load_settings(
        base_env(
            ZOGO_HOME_FUTURE_SKEW_TOLERATE_SECONDS="30",
            ZOGO_HOME_FUTURE_SKEW_REJECT_SECONDS="30",
        )
    )
    assert s.home_future_skew_tolerate_seconds == 30


def test_settle_seconds_not_below_window_seconds_is_rejected() -> None:
    got = issues_for(
        base_env(
            ZOGO_HOME_VERIFY_SETTLE_SECONDS="120",
            ZOGO_HOME_VERIFY_WINDOW_SECONDS="120",
        )
    )
    assert got == {"ZOGO_HOME_VERIFY_SETTLE_SECONDS": "invalid_verify_window"}


# --- provider gate (Requirement 11.2) ---------------------------------------------------------


def test_non_simulator_action_provider_fails_with_provider_not_supported() -> None:
    got = issues_for(base_env(ZOGO_HOME_ACTION_PROVIDER="real_device_hub"))
    assert got == {"ZOGO_HOME_ACTION_PROVIDER": "provider_not_supported"}


def test_non_simulator_action_provider_exits_non_zero_before_startup(
    caplog: pytest.LogCaptureFixture,
) -> None:
    provider = "real_device_hub"
    with caplog.at_level(logging.ERROR, logger="zogo_api.settings"):
        with pytest.raises(SystemExit) as exit_info:
            load_settings_or_exit(base_env(ZOGO_HOME_ACTION_PROVIDER=provider))
    assert exit_info.value.code == 1
    assert "provider_not_supported" in caplog.text
    assert provider not in caplog.text


def test_simulator_action_provider_is_accepted() -> None:
    assert load_settings(base_env(ZOGO_HOME_ACTION_PROVIDER="simulator")).home_action_provider == (
        "simulator"
    )


# --- `.env.example` coverage (Requirement 21.1) ------------------------------------------------


def test_every_home_setting_appears_in_env_example() -> None:
    template = ROOT_ENV_EXAMPLE.read_text(encoding="utf-8")
    aliases = home_settings_aliases()
    assert len(aliases) >= 25, "the Home settings block must be complete"
    missing = [name for name in aliases if not re.search(rf"^{name}=", template, re.M)]
    assert missing == []


# --- domain-level HomeSettings model -----------------------------------------------------------


def test_home_settings_model_defaults() -> None:
    s = HomeSettings()
    assert s.action_provider == "simulator"
    assert s.max_body_bytes == 65536
    assert s.verify_settle_seconds < s.verify_window_seconds
    assert s.future_skew_tolerate_seconds < s.future_skew_reject_seconds


def test_home_settings_model_rejects_invalid_values() -> None:
    with pytest.raises(ValidationError):
        HomeSettings(action_provider="real")
    with pytest.raises(ValidationError):
        HomeSettings(max_body_bytes=10)
    with pytest.raises(ValidationError):
        HomeSettings(sim_max_advance_seconds="abc")
    with pytest.raises(ValidationError):
        HomeSettings(unknown_field=1)
    with pytest.raises(ValidationError, match="tolerate skew"):
        HomeSettings(future_skew_tolerate_seconds=10, future_skew_reject_seconds=5)
    with pytest.raises(ValidationError, match="settle seconds"):
        HomeSettings(verify_settle_seconds=120, verify_window_seconds=120)
    with pytest.raises(ValidationError):
        HomeSettings().max_body_bytes = 1  # type: ignore[misc]  # frozen model
