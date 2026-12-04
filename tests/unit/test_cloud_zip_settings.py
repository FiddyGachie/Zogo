"""ZIP and analysis settings of ZOGO Cloud (task 37.1; R37.6, R33.2, R33.8, R35.4, R35.6)."""

from __future__ import annotations

import base64
import os
import re
from pathlib import Path

import pytest
from zogo_cloud.settings import CloudSettingsError, effective_zip_work_dir, load_cloud_settings

ROOT = Path(__file__).resolve().parents[2]
KEY = base64.b64encode(b"zogo-test-fingerprint-key-value-32").decode("ascii")

# variable, default, minimum, maximum
INT_TABLE = [
    ("ZOGO_CLOUD_ZIP_MAX_BYTES", 26214400, 1024, 104857600),
    ("ZOGO_CLOUD_ZIP_MAX_ENTRIES", 20000, 10, 100000),
    ("ZOGO_CLOUD_ZIP_MAX_UNCOMPRESSED_BYTES", 209715200, 1048576, 1073741824),
    ("ZOGO_CLOUD_ZIP_MAX_RATIO", 100, 2, 1000),
    ("ZOGO_CLOUD_ZIP_MAX_DEPTH", 24, 4, 64),
    ("ZOGO_CLOUD_ZIP_UNPACK_TIMEOUT_SECONDS", 60, 5, 600),
    ("ZOGO_CLOUD_ZIP_RETENTION_DAYS", 7, 1, 90),
    ("ZOGO_CLOUD_ZIP_TEMP_MAX_AGE_MINUTES", 120, 10, 1440),
    ("ZOGO_CLOUD_ZIP_TENANT_QUOTA_BYTES", 524288000, 1048576, 10737418240),
    ("ZOGO_CLOUD_ANALYSIS_TIMEOUT_SECONDS", 300, 10, 1800),
    ("ZOGO_CLOUD_ANALYSIS_MAX_CPU_SECONDS", 240, 10, 1800),
    ("ZOGO_CLOUD_ANALYSIS_MAX_MEMORY_MB", 1024, 256, 8192),
    ("ZOGO_CLOUD_ANALYSIS_MAX_OUTPUT_BYTES", 8388608, 65536, 67108864),
    ("ZOGO_CLOUD_ANALYSIS_MAX_PROCESSES", 4, 1, 16),
    ("ZOGO_CLOUD_ANALYSIS_MAX_PACKAGES", 3000, 10, 20000),
    ("ZOGO_CLOUD_ANALYSIS_MAX_NETWORK_BYTES", 33554432, 1048576, 268435456),
    ("ZOGO_CLOUD_ANALYSIS_MAX_REQUESTS", 6000, 10, 50000),
    ("ZOGO_CLOUD_ANALYSIS_MAX_CONCURRENT", 1, 1, 4),
    ("ZOGO_CLOUD_MAX_AGE_ANALYSIS_SECONDS", 86400, 3600, 2592000),
]
FIELDS = {
    "ZOGO_CLOUD_ZIP_MAX_BYTES": "zip_max_bytes",
    "ZOGO_CLOUD_ZIP_MAX_ENTRIES": "zip_max_entries",
    "ZOGO_CLOUD_ZIP_MAX_UNCOMPRESSED_BYTES": "zip_max_uncompressed_bytes",
    "ZOGO_CLOUD_ZIP_MAX_RATIO": "zip_max_ratio",
    "ZOGO_CLOUD_ZIP_MAX_DEPTH": "zip_max_depth",
    "ZOGO_CLOUD_ZIP_UNPACK_TIMEOUT_SECONDS": "zip_unpack_timeout_seconds",
    "ZOGO_CLOUD_ZIP_RETENTION_DAYS": "zip_retention_days",
    "ZOGO_CLOUD_ZIP_TEMP_MAX_AGE_MINUTES": "zip_temp_max_age_minutes",
    "ZOGO_CLOUD_ZIP_TENANT_QUOTA_BYTES": "zip_tenant_quota_bytes",
    "ZOGO_CLOUD_ANALYSIS_TIMEOUT_SECONDS": "analysis_timeout_seconds",
    "ZOGO_CLOUD_ANALYSIS_MAX_CPU_SECONDS": "analysis_max_cpu_seconds",
    "ZOGO_CLOUD_ANALYSIS_MAX_MEMORY_MB": "analysis_max_memory_mb",
    "ZOGO_CLOUD_ANALYSIS_MAX_OUTPUT_BYTES": "analysis_max_output_bytes",
    "ZOGO_CLOUD_ANALYSIS_MAX_PROCESSES": "analysis_max_processes",
    "ZOGO_CLOUD_ANALYSIS_MAX_PACKAGES": "analysis_max_packages",
    "ZOGO_CLOUD_ANALYSIS_MAX_NETWORK_BYTES": "analysis_max_network_bytes",
    "ZOGO_CLOUD_ANALYSIS_MAX_REQUESTS": "analysis_max_requests",
    "ZOGO_CLOUD_ANALYSIS_MAX_CONCURRENT": "analysis_max_concurrent",
    "ZOGO_CLOUD_MAX_AGE_ANALYSIS_SECONDS": "max_age_analysis_seconds",
}
BOOL_VARIABLES = [
    "ZOGO_CLOUD_ZIP_ENABLED",
    "ZOGO_CLOUD_ANALYSIS_ENABLED",
    "ZOGO_CLOUD_ANALYSIS_REQUIRE_KERNEL_SANDBOX",
]
ALL_VARIABLES = [
    *(row[0] for row in INT_TABLE),
    *BOOL_VARIABLES,
    "ZOGO_CLOUD_ZIP_WORK_DIR",
    "ZOGO_CLOUD_ANALYSER_HOME",
]


def env(**updates: str) -> dict[str, str]:
    return {"ZOGO_CLOUD_SECRET_FINGERPRINT_KEY": KEY, **updates}


def failing(**updates: str) -> CloudSettingsError:
    with pytest.raises(CloudSettingsError) as error:
        load_cloud_settings(env(**updates))
    return error.value


def test_defaults_match_the_table_and_analysis_is_off() -> None:
    settings = load_cloud_settings(env())
    for variable, default, _, _ in INT_TABLE:
        assert getattr(settings, FIELDS[variable]) == default, variable
    assert settings.zip_enabled is True
    assert settings.analysis_enabled is False
    assert settings.analyser_home == ""
    assert settings.analysis_require_kernel_sandbox is True
    assert settings.zip_work_dir == ""
    assert effective_zip_work_dir("").name == "zogo-cloud-zip"


@pytest.mark.parametrize(("variable", "default", "low", "high"), INT_TABLE)
def test_range_bounds_are_accepted_and_one_beyond_is_rejected(
    variable: str, default: int, low: int, high: int
) -> None:
    assert default
    for value in (low, high):
        extra: dict[str, str] = {}
        if variable == "ZOGO_CLOUD_ZIP_MAX_BYTES":
            extra["ZOGO_STORAGE_MAX_OBJECT_BYTES"] = str(high)
        settings = load_cloud_settings(env(**{variable: str(value)}, **extra))
        assert getattr(settings, FIELDS[variable]) == value
    for value in (low - 1, high + 1):
        extra = {}
        if variable == "ZOGO_CLOUD_ZIP_MAX_BYTES":
            extra["ZOGO_STORAGE_MAX_OBJECT_BYTES"] = str(high + 1)
        assert variable in failing(**{variable: str(value)}, **extra).variables


@pytest.mark.parametrize("variable", [row[0] for row in INT_TABLE])
def test_non_integer_value_is_rejected(variable: str) -> None:
    assert variable in failing(**{variable: "abc"}).variables


@pytest.mark.parametrize("variable", BOOL_VARIABLES)
def test_booleans_accept_only_true_or_false(variable: str) -> None:
    assert variable in failing(**{variable: "yes"}).variables


def test_zip_max_bytes_above_storage_limit_names_zip_variable() -> None:
    error = failing(ZOGO_STORAGE_MAX_OBJECT_BYTES="2000000", ZOGO_CLOUD_ZIP_MAX_BYTES="2000001")
    assert error.variables == ("ZOGO_CLOUD_ZIP_MAX_BYTES",)
    ok = load_cloud_settings(
        env(ZOGO_STORAGE_MAX_OBJECT_BYTES="2000000", ZOGO_CLOUD_ZIP_MAX_BYTES="2000000")
    )
    assert ok.zip_max_bytes == 2_000_000


def test_default_zip_limit_follows_a_smaller_storage_limit() -> None:
    assert "ZOGO_CLOUD_ZIP_MAX_BYTES" in failing(ZOGO_STORAGE_MAX_OBJECT_BYTES="1000000").variables


def test_work_dir_must_be_absolute(tmp_path: Path) -> None:
    assert failing(ZOGO_CLOUD_ZIP_WORK_DIR="relative/dir").variables == ("ZOGO_CLOUD_ZIP_WORK_DIR",)
    target = tmp_path / "work"
    assert load_cloud_settings(env(ZOGO_CLOUD_ZIP_WORK_DIR=str(target))).zip_work_dir == str(target)


def test_work_dir_inside_git_working_tree_is_rejected(tmp_path: Path) -> None:
    (tmp_path / ".git").mkdir()
    assert failing(ZOGO_CLOUD_ZIP_WORK_DIR=str(tmp_path / "work")).variables == (
        "ZOGO_CLOUD_ZIP_WORK_DIR",
    )


def test_work_dir_inside_this_repository_is_rejected() -> None:
    error = failing(ZOGO_CLOUD_ZIP_WORK_DIR=str(ROOT / "zip-work-never-created"))
    assert error.variables == ("ZOGO_CLOUD_ZIP_WORK_DIR",)
    assert not (ROOT / "zip-work-never-created").exists()


@pytest.mark.skipif(os.name != "posix", reason="mode bits apply on POSIX only")
def test_world_writable_work_dir_without_sticky_bit_is_rejected(tmp_path: Path) -> None:
    target = tmp_path / "open"
    target.mkdir()
    target.chmod(0o777)
    assert "ZOGO_CLOUD_ZIP_WORK_DIR" in failing(ZOGO_CLOUD_ZIP_WORK_DIR=str(target)).variables
    target.chmod(0o1777)
    assert load_cloud_settings(env(ZOGO_CLOUD_ZIP_WORK_DIR=str(target))).zip_work_dir


def test_work_dir_inside_local_checkout_root_is_rejected(tmp_path: Path) -> None:
    root = tmp_path / "checkouts"
    root.mkdir()
    error = failing(
        ZOGO_ENV="local",
        ZOGO_CLOUD_LOCAL_CHECKOUT_ROOT=str(root),
        ZOGO_CLOUD_ZIP_WORK_DIR=str(root / "work"),
    )
    assert error.variables == ("ZOGO_CLOUD_ZIP_WORK_DIR",)


def test_work_dir_that_is_a_file_is_rejected(tmp_path: Path) -> None:
    file = tmp_path / "file"
    file.write_text("x", encoding="utf-8")
    assert "ZOGO_CLOUD_ZIP_WORK_DIR" in failing(ZOGO_CLOUD_ZIP_WORK_DIR=str(file)).variables


def test_analysis_enabled_requires_an_existing_analyser_home(tmp_path: Path) -> None:
    assert failing(ZOGO_CLOUD_ANALYSIS_ENABLED="true").variables == ("ZOGO_CLOUD_ANALYSER_HOME",)
    missing = tmp_path / "missing"
    assert (
        "ZOGO_CLOUD_ANALYSER_HOME"
        in failing(
            ZOGO_CLOUD_ANALYSIS_ENABLED="true", ZOGO_CLOUD_ANALYSER_HOME=str(missing)
        ).variables
    )
    settings = load_cloud_settings(
        env(ZOGO_CLOUD_ANALYSIS_ENABLED="true", ZOGO_CLOUD_ANALYSER_HOME=str(tmp_path))
    )
    assert settings.analysis_enabled is True


def test_analyser_home_must_be_absolute_even_when_analysis_is_off() -> None:
    assert failing(ZOGO_CLOUD_ANALYSER_HOME="relative").variables == ("ZOGO_CLOUD_ANALYSER_HOME",)


@pytest.mark.parametrize("environment", ["staging", "production"])
def test_kernel_sandbox_cannot_be_disabled_outside_local_and_test(environment: str) -> None:
    error = failing(ZOGO_ENV=environment, ZOGO_CLOUD_ANALYSIS_REQUIRE_KERNEL_SANDBOX="false")
    assert "ZOGO_CLOUD_ANALYSIS_REQUIRE_KERNEL_SANDBOX" in error.variables


@pytest.mark.parametrize("environment", ["local", "test"])
def test_kernel_sandbox_can_be_disabled_in_local_and_test(environment: str) -> None:
    settings = load_cloud_settings(
        env(ZOGO_ENV=environment, ZOGO_CLOUD_ANALYSIS_REQUIRE_KERNEL_SANDBOX="false")
    )
    assert settings.analysis_require_kernel_sandbox is False


def test_errors_and_logs_name_the_variable_and_never_the_value(
    caplog: pytest.LogCaptureFixture, tmp_path: Path
) -> None:
    canary = "canary-value-7391"
    secret_path = str(tmp_path / canary)
    with pytest.raises(CloudSettingsError) as error:
        load_cloud_settings(
            env(
                ZOGO_CLOUD_ZIP_MAX_RATIO="999999",
                ZOGO_CLOUD_ZIP_ENABLED=canary,
                ZOGO_CLOUD_ANALYSER_HOME="relative-" + canary,
                ZOGO_CLOUD_ZIP_WORK_DIR="relative-" + canary,
                ZOGO_CLOUD_ANALYSIS_ENABLED="true",
            )
        )
    text = str(error.value) + caplog.text
    assert canary not in text
    assert secret_path not in text
    assert "999999" not in text
    for variable in (
        "ZOGO_CLOUD_ZIP_MAX_RATIO",
        "ZOGO_CLOUD_ZIP_ENABLED",
        "ZOGO_CLOUD_ANALYSER_HOME",
        "ZOGO_CLOUD_ZIP_WORK_DIR",
    ):
        assert variable in error.value.variables


@pytest.mark.parametrize("template", [".env.example", "apps/zogo-cloud/domain/env.example"])
def test_env_templates_list_each_variable_with_comment_and_no_secret(template: str) -> None:
    lines = (ROOT / template).read_text(encoding="utf-8").splitlines()
    for variable in ALL_VARIABLES:
        index = next((i for i, line in enumerate(lines) if line.startswith(f"{variable}=")), None)
        assert index is not None, f"{variable} missing from {template}"
        comment = lines[index - 1].lower()
        assert comment.startswith("#")
        assert "required" in comment or "optional" in comment, (
            f"{variable}: state required/optional"
        )
    values = dict(
        line.split("=", 1)
        for line in lines
        if re.match(r"^ZOGO_CLOUD_(ZIP|ANALYS|MAX_AGE_ANALYSIS)", line)
    )
    assert values["ZOGO_CLOUD_ANALYSIS_ENABLED"] == "false"
    assert values["ZOGO_CLOUD_ANALYSER_HOME"] == ""
    assert values["ZOGO_CLOUD_ZIP_WORK_DIR"] == ""
    assert values["ZOGO_CLOUD_ANALYSIS_REQUIRE_KERNEL_SANDBOX"] == "true"


@pytest.mark.parametrize("template", [".env.example", "apps/zogo-cloud/domain/env.example"])
def test_env_template_zip_values_load_as_defaults(template: str) -> None:
    lines = (ROOT / template).read_text(encoding="utf-8").splitlines()
    values = {
        key: value
        for key, _, value in (line.partition("=") for line in lines)
        if re.match(r"^ZOGO_CLOUD_(ZIP|ANALYS|MAX_AGE_ANALYSIS)", key)
    }
    loaded = load_cloud_settings(env(**values))
    assert loaded == load_cloud_settings(env())
