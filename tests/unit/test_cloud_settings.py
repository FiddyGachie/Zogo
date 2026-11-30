"""Cloud startup settings and entry-point tests."""

from __future__ import annotations

import base64
import re
from pathlib import Path
from types import SimpleNamespace

import pytest
from platform_core.registry import AppRegistry, load_apps
from platform_core.registry.registry import AppDefinition
from zogo_cloud.app import get_app
from zogo_cloud.manifest import CLOUD_MODULES, get_app_definition
from zogo_cloud.routes import CLOUD_ROUTES
from zogo_cloud.settings import CloudSettingsError, create_cloud_redactor, load_cloud_settings

ROOT = Path(__file__).resolve().parents[2]
VALID_KEY = base64.b64encode(b"zogo-test-fingerprint-key-value-32").decode("ascii")


def _valid_env(**updates: str) -> dict[str, str]:
    return {"ZOGO_CLOUD_SECRET_FINGERPRINT_KEY": VALID_KEY, **updates}


def test_cloud_settings_load_all_table_defaults() -> None:
    settings = load_cloud_settings(_valid_env())
    assert settings.git_timeout_seconds == 20
    assert settings.max_files == 5000
    assert settings.max_scan_results == 10_000
    assert settings.forecast_horizon_days == 30
    assert settings.fingerprint_key_bytes == b"zogo-test-fingerprint-key-value-32"


def test_missing_fingerprint_key_fails_without_logging_values(
    caplog: pytest.LogCaptureFixture,
) -> None:
    with pytest.raises(CloudSettingsError) as error:
        load_cloud_settings({})
    assert "ZOGO_CLOUD_SECRET_FINGERPRINT_KEY" in error.value.variables
    assert "invalid_cloud_setting variable=ZOGO_CLOUD_SECRET_FINGERPRINT_KEY" in caplog.text
    assert VALID_KEY not in caplog.text


def test_invalid_range_fails_and_logs_only_setting_name(caplog: pytest.LogCaptureFixture) -> None:
    with pytest.raises(CloudSettingsError) as error:
        load_cloud_settings(_valid_env(ZOGO_CLOUD_MAX_FILES="99"))
    assert "ZOGO_CLOUD_MAX_FILES" in error.value.variables
    assert "99" not in caplog.text
    assert "ZOGO_CLOUD_MAX_FILES" in caplog.text


@pytest.mark.parametrize(
    ("variable", "value"),
    [
        ("ZOGO_CLOUD_GIT_TIMEOUT_SECONDS", "0"),
        ("ZOGO_CLOUD_MAX_FILES", "99"),
        ("ZOGO_CLOUD_MAX_FILE_BYTES", "1023"),
        ("ZOGO_CLOUD_MAX_REPO_BYTES", "1048575"),
        ("ZOGO_CLOUD_MAX_SCAN_RESULTS", "0"),
        ("ZOGO_CLOUD_MAX_PATH_LENGTH", "0"),
        ("ZOGO_CLOUD_MAX_PATHS", "0"),
        ("ZOGO_CLOUD_FORECAST_HORIZON_DAYS", "8"),
        ("ZOGO_CLOUD_MAX_AGE_METADATA_SECONDS", "3599"),
        ("ZOGO_CLOUD_MAX_AGE_MANIFEST_SECONDS", "3599"),
        ("ZOGO_CLOUD_MAX_AGE_CONFIG_SECONDS", "3599"),
        ("ZOGO_CLOUD_MAX_AGE_SCAN_SECONDS", "3599"),
        ("ZOGO_CLOUD_MAX_AGE_SECRET_SECONDS", "3599"),
        ("ZOGO_CLOUD_AGENT_COST_BUDGET_MICRO_USD", "100000001"),
        ("ZOGO_STORAGE_MAX_OBJECT_BYTES", "0"),
        ("ZOGO_APPROVAL_TTL_SECONDS_CLOUD", "59"),
    ],
)
def test_cloud_settings_reject_out_of_range_values(variable: str, value: str) -> None:
    with pytest.raises(CloudSettingsError) as error:
        load_cloud_settings(_valid_env(**{variable: value}))
    assert variable in error.value.variables


@pytest.mark.parametrize(
    ("environment", "url"),
    [
        ("production", "http://example.test"),
        ("local", "http://example.test"),
    ],
)
def test_git_api_url_scheme_is_limited_by_environment(environment: str, url: str) -> None:
    with pytest.raises(CloudSettingsError) as error:
        load_cloud_settings(
            _valid_env(ZOGO_ENV=environment, ZOGO_CLOUD_GIT_API_BASE_URL=url)
        )
    assert "ZOGO_CLOUD_GIT_API_BASE_URL" in error.value.variables


def test_localhost_http_git_api_url_is_allowed() -> None:
    settings = load_cloud_settings(
        _valid_env(ZOGO_CLOUD_GIT_API_BASE_URL="http://localhost:9000/")
    )
    assert settings.git_api_base_url == "http://localhost:9000"


def test_cloud_approval_ttl_uses_platform_default_when_app_override_is_empty() -> None:
    settings = load_cloud_settings(
        _valid_env(ZOGO_APPROVAL_TTL_SECONDS="1200", ZOGO_APPROVAL_TTL_SECONDS_CLOUD="")
    )
    assert settings.approval_ttl_seconds == 1200


def test_cloud_environment_template_lists_all_settings() -> None:
    required = {
        "ZOGO_DATABASE_URL_CLOUD",
        "ZOGO_STORAGE_ACCESS_KEY_CLOUD",
        "ZOGO_STORAGE_SECRET_KEY_CLOUD",
        "ZOGO_APPROVAL_TTL_SECONDS_CLOUD",
        "ZOGO_CLOUD_SECRET_FINGERPRINT_KEY",
        "ZOGO_CLOUD_ISSUE_CREDENTIAL_REF",
        "ZOGO_CLOUD_ISSUE_CREDENTIAL_ATTESTED",
        "ZOGO_CLOUD_CREDENTIAL_REFS",
        "ZOGO_CLOUD_GIT_API_BASE_URL",
        "ZOGO_CLOUD_GIT_TIMEOUT_SECONDS",
        "ZOGO_CLOUD_MAX_FILES",
        "ZOGO_CLOUD_MAX_FILE_BYTES",
        "ZOGO_CLOUD_MAX_REPO_BYTES",
        "ZOGO_CLOUD_MAX_SCAN_RESULTS",
        "ZOGO_CLOUD_MAX_PATH_LENGTH",
        "ZOGO_CLOUD_MAX_PATHS",
        "ZOGO_CLOUD_FORECAST_HORIZON_DAYS",
        "ZOGO_CLOUD_MAX_AGE_METADATA_SECONDS",
        "ZOGO_CLOUD_MAX_AGE_MANIFEST_SECONDS",
        "ZOGO_CLOUD_MAX_AGE_CONFIG_SECONDS",
        "ZOGO_CLOUD_MAX_AGE_SCAN_SECONDS",
        "ZOGO_CLOUD_MAX_AGE_SECRET_SECONDS",
        "ZOGO_CLOUD_MODEL_PROFILE",
        "ZOGO_CLOUD_AGENT_COST_BUDGET_MICRO_USD",
    }
    for template in (ROOT / ".env.example", ROOT / "domains/cloud/env.example"):
        entries = set(re.findall(r"^([A-Z][A-Z0-9_]*)=", template.read_text(), re.MULTILINE))
        assert required <= entries, f"{template}: missing {sorted(required - entries)}"


def test_fingerprint_key_is_registered_with_platform_redactor() -> None:
    redactor = create_cloud_redactor(_valid_env())
    assert redactor.redact_text(VALID_KEY) == "[REDACTED]"


def test_cloud_module_store_fails_before_startup_when_key_is_missing(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.delenv("ZOGO_CLOUD_SECRET_FINGERPRINT_KEY", raising=False)
    with pytest.raises(CloudSettingsError):
        CLOUD_ROUTES.create_store()


def test_cloud_module_store_registers_key_with_redactor(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("ZOGO_CLOUD_SECRET_FINGERPRINT_KEY", VALID_KEY)
    store = CLOUD_ROUTES.create_store()
    assert store.settings is not None
    assert store.redactor.redact_text(VALID_KEY) == "[REDACTED]"


def test_app_definition_resolves_six_allowlisted_modules() -> None:
    definition = get_app_definition()
    registered = AppRegistry()
    manifest = registered.register_definition(definition)
    assert manifest.app_id == "cloud"
    assert set(manifest.modules) == set(CLOUD_MODULES)
    assert len(CLOUD_MODULES) == 6


def test_entry_point_loader_discovers_cloud() -> None:
    class EntryPoint:
        name = "cloud"
        group = "zogo.apps"
        dist = SimpleNamespace(name="zogo-cloud")

        @staticmethod
        def load() -> object:
            return get_app

    result = load_apps(AppRegistry(), discover=lambda group: [EntryPoint()])
    assert result.ok
    assert result.loaded == ("cloud",)


def test_entry_point_loader_fails_on_invalid_definition() -> None:
    class EntryPoint:
        name = "cloud"
        group = "zogo.apps"
        dist = SimpleNamespace(name="zogo-cloud")

        @staticmethod
        def load() -> object:
            def invalid_definition() -> AppDefinition:
                return AppDefinition({}, {}, ROOT / "domains/cloud/env.example")

            return invalid_definition

    result = load_apps(AppRegistry(), discover=lambda group: [EntryPoint()])
    assert not result.ok
    assert result.failures[0].entry_point == "cloud"


def test_cloud_per_app_database_variable_uses_platform_name_derivation() -> None:
    from platform_core.db import DatabaseConfigError, create_engines

    with pytest.raises(DatabaseConfigError) as error:
        create_engines(
            {"ZOGO_DATABASE_URL": "postgresql://zogo_platform:pw@localhost:5432/zogo"},
            ["cloud"],
        )
    assert error.value.variable == "ZOGO_DATABASE_URL_CLOUD"
