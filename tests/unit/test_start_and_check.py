"""Pure-logic tests for scripts/start_and_check.py. No network, no database, no subprocess."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from scripts import start_and_check as sc

ROOT = Path(__file__).resolve().parents[2]
SECRET_PASSWORD = "s3cretPassw0rd!"  # noqa: S105  (synthetic canary)
DB_URL = f"postgresql://zogo_platform.proj:{SECRET_PASSWORD}@host.example:5432/postgres"


# ---- report aggregation


def test_exit_code_is_zero_without_fail_and_skip_does_not_count_as_pass() -> None:
    report = sc.Report()
    report.passed("s", "a")
    report.skipped("s", "b", "no mission types")
    assert report.exit_code == sc.EXIT_OK
    assert report.counts() == {"PASS": 1, "FAIL": 0, "SKIP": 1}


def test_a_single_fail_makes_the_report_fail() -> None:
    report = sc.Report()
    report.passed("s", "a")
    report.failed("s", "b", "boom")
    assert report.exit_code == sc.EXIT_FAIL
    assert report.to_dict()["overall"] == "FAIL"


def test_empty_report_is_not_reported_as_verified_pass_count() -> None:
    assert sc.Report().counts() == {"PASS": 0, "FAIL": 0, "SKIP": 0}


def test_report_json_and_markdown_contain_no_secret_values() -> None:
    secrets = {"ZOGO_DATABASE_URL#password": SECRET_PASSWORD}
    report = sc.Report(secrets=secrets)
    report.failed("s", "leaky", f"connect failed with {SECRET_PASSWORD}")
    rendered = json.dumps(report.to_dict()) + report.to_markdown()
    assert SECRET_PASSWORD not in rendered
    assert "[REDACTED:ZOGO_DATABASE_URL#password]" in rendered


def test_markdown_escapes_pipes_and_marks_skips_as_not_exercised() -> None:
    report = sc.Report()
    report.skipped("s", "x", "a|b")
    markdown = report.to_markdown()
    assert "a\\|b" in markdown
    assert "SKIP is not a pass" in markdown


# ---- redaction and canary scan


def test_collect_secrets_picks_secret_names_and_url_passwords() -> None:
    env = {
        "ZOGO_DATABASE_URL": DB_URL,
        "ZOGO_DB_PASSWORD_CLOUD": "another-password-1",
        "ZOGO_ENV": "local",
        "ZOGO_APPROVAL_TTL_SECONDS_CLOUD": "300000000",
        "SHORT_SECRET": "abc",
    }
    secrets = sc.collect_secrets(env)
    assert secrets["ZOGO_DATABASE_URL#password"] == SECRET_PASSWORD
    assert "ZOGO_DB_PASSWORD_CLOUD" in secrets
    assert "ZOGO_ENV" not in secrets
    assert "ZOGO_APPROVAL_TTL_SECONDS_CLOUD" not in secrets
    assert "SHORT_SECRET" not in secrets


def test_scan_reports_names_never_values() -> None:
    secrets = {"ZOGO_STORAGE_SECRET_KEY_CLOUD": "canary-value-123456"}
    found = sc.scan_for_secrets('{"status":"ok","x":"canary-value-123456"}', secrets)
    assert found == ["ZOGO_STORAGE_SECRET_KEY_CLOUD"]
    assert "canary-value-123456" not in "".join(found)
    assert sc.scan_for_secrets('{"status":"ok"}', secrets) == []


def test_redact_replaces_longest_value_first() -> None:
    secrets = {"SHORT": "abcdefgh", "LONG": "abcdefghijkl"}
    assert sc.redact("x abcdefghijkl y", secrets) == "x [REDACTED:LONG] y"


# ---- environment gate and child environment


@pytest.mark.parametrize("value", ["", "staging", "production", "LOCAL", "dev"])
def test_gate_refuses_everything_but_local_and_test(value: str) -> None:
    assert sc.gate_environment({"ZOGO_ENV": value}) is not None


def test_gate_refuses_when_unset() -> None:
    assert sc.gate_environment({}) is not None


@pytest.mark.parametrize("value", ["local", "test"])
def test_gate_allows_local_and_test(value: str) -> None:
    assert sc.gate_environment({"ZOGO_ENV": value}) is None


def test_child_environment_forces_local_test_and_drops_skip_flag() -> None:
    env = sc.child_environment(
        {"ZOGO_AUTH_MODE": "oidc", "ZOGO_SKIP_DOTENV": "1", "ZOGO_ENV": "local"}
    )
    assert env["ZOGO_AUTH_MODE"] == "local_test"
    assert "ZOGO_SKIP_DOTENV" not in env
    assert env["ZOGO_ENV"] == "local"


# ---- env-name preflight


def test_parse_required_names_uses_the_preceding_comment() -> None:
    text = (
        "# header\n"
        "# Required, secret.\nA_REQ=1\n"
        "# Optional, secret.\nB_OPT=2\n"
        "# Required by Cloud at startup.\nC_REQ=3\n"
        "D_NO_COMMENT=4\n"
    )
    assert sc.parse_required_names(text) == ["A_REQ", "C_REQ"]


def test_required_names_cover_both_reference_apps_from_the_real_templates() -> None:
    names = sc.required_names(ROOT)
    for expected in (
        "ZOGO_MIGRATION_DATABASE_URL",
        "ZOGO_DATABASE_URL",
        "ZOGO_DATABASE_URL_CLOUD",
        "ZOGO_DATABASE_URL_HOME",
        "ZOGO_STORAGE_ACCESS_KEY_CLOUD",
        "ZOGO_STORAGE_SECRET_KEY_HOME",
    ):
        assert expected in names
    assert len(names) == len(set(names))


def test_env_name_status_treats_blank_as_missing_and_returns_names_only() -> None:
    present, missing = sc.env_name_status({"A": "x", "B": "  ", "C": ""}, ["A", "B", "C", "D"])
    assert present == ["A"]
    assert missing == ["B", "C", "D"]


def test_missing_help_lists_names_and_points_at_derive_script_without_values() -> None:
    text = sc.missing_names_help(["ZOGO_DATABASE_URL_CLOUD"])
    assert "ZOGO_DATABASE_URL_CLOUD" in text
    assert "scripts/derive_role_urls.py" in text
    assert "--no-db" in text


def test_role_url_usernames_accept_pooler_form_and_flag_mismatch_by_name() -> None:
    env = {
        "ZOGO_DATABASE_URL": "postgresql://zogo_platform.projref:pw@h:5432/db",
        "ZOGO_DATABASE_URL_CLOUD": "postgresql://zogo_app_cloud:pw@h:5432/db",
        "ZOGO_DATABASE_URL_HOME": "postgresql://postgres.projref:pw@h:5432/db",
    }
    assert sc.role_url_username_mismatches(env) == ["ZOGO_DATABASE_URL_HOME"]


def test_role_url_mismatch_output_has_no_url_content() -> None:
    env = {"ZOGO_DATABASE_URL": "postgresql://wrong:topsecretvalue@h:5432/db"}
    assert "topsecretvalue" not in "".join(sc.role_url_username_mismatches(env))


# ---- process-tree cleanup command


def test_windows_kill_command_kills_the_tree_forcefully() -> None:
    assert sc.kill_tree_command(1234, windows=True) == ["taskkill", "/PID", "1234", "/T", "/F"]


def test_posix_has_no_external_kill_command() -> None:
    with pytest.raises(ValueError):
        sc.kill_tree_command(1234, windows=False)


def test_kill_command_coerces_pid_to_int_so_text_cannot_inject_arguments() -> None:
    with pytest.raises(ValueError):
        sc.kill_tree_command("1 /F /IM explorer.exe", windows=True)  # type: ignore[arg-type]


# ---- small helpers


def test_parse_mission_types() -> None:
    assert sc.parse_mission_types(["cloud=scan", "home = contain"]) == {
        "cloud": "scan",
        "home": "contain",
    }
    with pytest.raises(ValueError):
        sc.parse_mission_types(["cloud"])


def test_response_error_helpers_read_the_envelope() -> None:
    body = json.dumps({"error": {"code": "unauthenticated", "correlation_id": "abc12345"}})
    response = sc.Response(401, {}, body)
    assert response.error_code() == "unauthenticated"
    assert response.correlation_id() == "abc12345"
    assert sc.Response(200, {}, "not json").error_code() is None


def test_bearer_uses_the_local_test_token_form() -> None:
    assert sc.bearer("alice") == {"Authorization": "Bearer test:alice"}


def test_first_common_app_comes_from_seed_constants() -> None:
    from platform_core.seed import constants

    assert sc._first_common_app(constants) in {"cloud", "home"}
