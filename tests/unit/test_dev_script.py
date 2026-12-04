"""Pure-logic tests for scripts/dev.py. No network, no database, no subprocess."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from scripts import dev as sc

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
    assert "derive_role_urls.py" in text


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


# ---- dev.py commands: parser, preflight names, pid file, stop commands


def test_parser_offers_the_documented_commands_and_requires_one() -> None:
    parser = sc.build_parser()
    for command in ("setup", "migrate", "seed", "start", "check", "stop"):
        assert parser.parse_args([command]).command == command
    with pytest.raises(SystemExit):
        parser.parse_args([])
    with pytest.raises(SystemExit):
        parser.parse_args(["deploy"])


def test_check_flags_default_to_a_running_stack_not_a_boot() -> None:
    args = sc.build_parser().parse_args(["check"])
    assert args.boot is False
    assert args.skip_frontend is False
    assert sc.build_parser().parse_args(["check", "--boot"]).boot is True


def test_required_names_are_discovered_from_domain_templates_and_skip_the_scaffold(
    tmp_path: Path,
) -> None:
    for app, text in {
        "alpha": "# URL. Required, secret.\nALPHA_URL=x\n# Optional thing.\nALPHA_OPT=\n",
        "_template": "# URL. Required.\nTEMPLATE_URL=x\n",
        "noenv": "",
    }.items():
        (tmp_path / "apps" / app / "domain").mkdir(parents=True)
        if text:
            (tmp_path / "apps" / app / "domain" / "env.example").write_text(text, encoding="utf-8")
    assert sc.domain_apps(tmp_path) == ["alpha"]
    names = sc.required_names(tmp_path)
    assert names == [*sc.BASE_REQUIRED_NAMES, "ALPHA_URL"]


def test_preflight_name_check_reports_names_only_and_treats_blank_as_missing() -> None:
    environ = {"ZOGO_DATABASE_URL": SECRET_PASSWORD, "ZOGO_MIGRATION_DATABASE_URL": "  "}
    present, missing = sc.env_name_status(environ, sc.BASE_REQUIRED_NAMES)
    assert present == ["ZOGO_DATABASE_URL"]
    assert missing == ["ZOGO_MIGRATION_DATABASE_URL"]
    text = sc.missing_names_help(missing)
    assert "derive_role_urls.py" in text
    assert SECRET_PASSWORD not in text


def test_environment_gate_refuses_everything_but_local_and_test() -> None:
    for value in ("", "staging", "production", "LOCAL", "dev"):
        assert sc.gate_environment({"ZOGO_ENV": value}) is not None
    assert sc.gate_environment({}) is not None
    assert sc.gate_environment({"ZOGO_ENV": "local"}) is None
    assert sc.gate_environment({"ZOGO_ENV": "test"}) is None


def test_child_environment_forces_local_test_auth_and_drops_skip_flag() -> None:
    env = sc.child_environment(
        {"ZOGO_ENV": "local", "ZOGO_AUTH_MODE": "oidc", "ZOGO_SKIP_DOTENV": "1"}
    )
    assert env["ZOGO_AUTH_MODE"] == "local_test"
    assert "ZOGO_SKIP_DOTENV" not in env


def test_report_aggregation_counts_each_status_and_writes_check_report_names(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(sc, "BUILD_DIR", tmp_path)
    report = sc.Report()
    report.passed("s", "a")
    report.skipped("s", "b", "no mission type registered")
    report.failed("s", "c", "boom")
    assert report.counts() == {"PASS": 1, "FAIL": 1, "SKIP": 1}
    assert sc.write_report(report, {"boot": False}) == sc.EXIT_FAIL
    data = json.loads((tmp_path / "check-report.json").read_text(encoding="utf-8"))
    assert data["overall"] == "FAIL"
    assert data["counts"] == {"PASS": 1, "FAIL": 1, "SKIP": 1}
    assert "SKIP is not a pass" in (tmp_path / "check-report.md").read_text(encoding="utf-8")


def test_canary_secret_is_redacted_from_reports_and_found_in_logs(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(sc, "BUILD_DIR", tmp_path)
    secrets = sc.collect_secrets({"ZOGO_DATABASE_URL": DB_URL})
    assert SECRET_PASSWORD in secrets.values()
    report = sc.Report(secrets=secrets)
    report.failed("s", "leak", f"saw {DB_URL} and {SECRET_PASSWORD}")
    assert SECRET_PASSWORD not in json.dumps(report.to_dict())
    assert SECRET_PASSWORD not in report.to_markdown()
    (tmp_path / "api.log").write_text(f"connect {SECRET_PASSWORD}", encoding="utf-8")
    scan = sc.Report(secrets=secrets)
    sc.scan_logs(scan, secrets)
    result = scan.results[0]
    assert result.status is sc.Status.FAIL
    assert "api.log" in result.reason
    assert SECRET_PASSWORD not in result.reason


def test_log_scan_without_logs_is_a_skip_not_a_pass(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(sc, "BUILD_DIR", tmp_path)
    report = sc.Report()
    sc.scan_logs(report, {})
    assert report.results[0].status is sc.Status.SKIP


def test_kill_tree_command_targets_the_pid_with_tree_and_force_flags() -> None:
    assert sc.kill_tree_command(4242, windows=True) == ["taskkill", "/PID", "4242", "/T", "/F"]
    with pytest.raises(ValueError):
        sc.kill_tree_command(4242, windows=False)


def test_stop_commands_are_taskkill_on_windows_and_empty_elsewhere() -> None:
    assert sc.stop_commands([10, 20], windows=True) == [
        ["taskkill", "/PID", "10", "/T", "/F"],
        ["taskkill", "/PID", "20", "/T", "/F"],
    ]
    assert sc.stop_commands([10], windows=False) == []


def test_pid_file_round_trips_and_ignores_malformed_entries() -> None:
    payload = sc.pid_file_payload([("api", 11), ("worker", 12)])
    assert sc.parse_pid_file(json.dumps(payload)) == [("api", 11), ("worker", 12)]
    assert sc.parse_pid_file("not json") == []
    assert sc.parse_pid_file(json.dumps({"processes": "x"})) == []
    bad = {"processes": [{"name": "a", "pid": -1}, {"name": "b", "pid": True}, {"pid": 5}]}
    assert sc.parse_pid_file(json.dumps(bad)) == []


def test_role_url_user_mismatch_is_reported_by_variable_name_only() -> None:
    environ = {"ZOGO_DATABASE_URL": f"postgresql://wrong_user:{SECRET_PASSWORD}@h/db"}
    assert sc.role_url_username_mismatches(environ) == ["ZOGO_DATABASE_URL"]


# ---- migrate command construction (root tree, then each domain tree)


def test_migration_steps_run_root_first_then_status_desk_with_the_same_interpreter() -> None:
    steps = sc.migration_steps(ROOT, python="PY")
    assert steps[0] == (
        "alembic upgrade head",
        ["PY", "-m", "alembic", "upgrade", "head"],
        "alembic.log",
    )
    assert (
        "alembic upgrade head (status-desk)",
        ["PY", "-m", "alembic", "-c", "apps/status-desk/domain/alembic.ini", "upgrade", "head"],
        "alembic-status-desk.log",
    ) in steps
    names = [name for name, _, _ in steps]
    assert names.index("alembic upgrade head") < names.index("alembic upgrade head (status-desk)")


def test_migration_steps_have_no_shell_strings_and_no_urls() -> None:
    for _, argv, _ in sc.migration_steps(ROOT):
        assert all(isinstance(part, str) for part in argv)
        assert not any("://" in part for part in argv)


def test_migration_steps_skip_underscore_templates_and_dirs_without_an_ini(tmp_path: Path) -> None:
    for app, ini in (("alpha", True), ("_template", True), ("beta", False)):
        (tmp_path / "apps" / app / "domain").mkdir(parents=True)
        if ini:
            ini = tmp_path / "apps" / app / "domain" / "alembic.ini"
            ini.write_text("[alembic]\n", encoding="utf-8")
    steps = sc.migration_steps(tmp_path, python="PY")
    assert [name for name, _, _ in steps] == [
        "alembic upgrade head",
        "alembic upgrade head (alpha)",
    ]
    assert steps[1][1] == [
        "PY",
        "-m",
        "alembic",
        "-c",
        "apps/alpha/domain/alembic.ini",
        "upgrade",
        "head",
    ]


def test_migration_steps_without_an_apps_directory_is_root_only(tmp_path: Path) -> None:
    assert [n for n, _, _ in sc.migration_steps(tmp_path, python="PY")] == ["alembic upgrade head"]


def test_cmd_migrate_stops_after_the_first_failing_tree(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    ran: list[str] = []

    class _Ctx:
        env: dict[str, str] = {}
        report = sc.Report()

    def fake_run_step(_report: object, _step: str, name: str, *_a: object, **_k: object) -> bool:
        ran.append(name)
        return False

    monkeypatch.setattr(sc, "prepare", lambda **_k: _Ctx())
    monkeypatch.setattr(sc, "run_step", fake_run_step)
    assert sc.cmd_migrate(sc.build_parser().parse_args(["migrate"])) == sc.EXIT_FAIL
    assert ran == ["alembic upgrade head"]


def test_cmd_migrate_runs_every_tree_in_order_and_refuses_without_context(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    ran: list[str] = []

    class _Ctx:
        env: dict[str, str] = {}
        report = sc.Report()

    def fake_run_step(_report: object, _step: str, name: str, *_a: object, **_k: object) -> bool:
        ran.append(name)
        return True

    monkeypatch.setattr(sc, "run_step", fake_run_step)
    monkeypatch.setattr(sc, "prepare", lambda **_k: _Ctx())
    assert sc.cmd_migrate(sc.build_parser().parse_args(["migrate"])) == sc.EXIT_OK
    assert ran[0] == "alembic upgrade head"
    assert "alembic upgrade head (status-desk)" in ran
    monkeypatch.setattr(sc, "prepare", lambda **_k: None)
    ran.clear()
    assert sc.cmd_migrate(sc.build_parser().parse_args(["migrate"])) == sc.EXIT_PRECONDITION
    assert ran == []


def test_status_desk_names_are_in_the_preflight_lists() -> None:
    assert "ZOGO_DB_PASSWORD_STATUS_DESK" in sc.ROLE_PASSWORD_NAMES
    assert sc.ROLE_URL_VARIABLES["ZOGO_DATABASE_URL_STATUS_DESK"] == "zogo_app_status_desk"
    assert "ZOGO_DATABASE_URL_STATUS_DESK" in sc.required_names(ROOT)
    env = {"ZOGO_DATABASE_URL_STATUS_DESK": "postgresql://zogo_app_cloud:pw@h:5432/db"}
    assert sc.role_url_username_mismatches(env) == ["ZOGO_DATABASE_URL_STATUS_DESK"]
    ok = {"ZOGO_DATABASE_URL_STATUS_DESK": "postgresql://zogo_app_status_desk.ref:pw@h:5432/db"}
    assert sc.role_url_username_mismatches(ok) == []


# ---- local role URL derivation, mismatch detection and connection preflight

PW_PLATFORM = "Pl@t:form/pw#1 x%"  # noqa: S105  (synthetic canary with URL-special characters)
PW_CLOUD = "cl0ud-Canary-pw"  # noqa: S105
PW_HOME = "h0me-Canary-pw"  # noqa: S105
PW_DESK = "d3sk-Canary-pw"  # noqa: S105
LOCAL_MIGRATION = "postgresql://zogo_migrator:mig-pw-canary@localhost:5432/zogo?sslmode=disable"
POOLER_MIGRATION = "postgresql://postgres.projref:mig-pw-canary@pooler.example:5432/postgres"
SPECS = sc.role_specs(ROOT)


def _local_env(migration: str = LOCAL_MIGRATION, **extra: str) -> dict[str, str]:
    env = {
        "ZOGO_ENV": "local",
        "ZOGO_MIGRATION_DATABASE_URL": migration,
        "ZOGO_DB_PASSWORD_PLATFORM": PW_PLATFORM,
        "ZOGO_DB_PASSWORD_CLOUD": PW_CLOUD,
        "ZOGO_DB_PASSWORD_HOME": PW_HOME,
        "ZOGO_DB_PASSWORD_STATUS_DESK": PW_DESK,
    }
    env.update(extra)
    return env


def _parsed(url: str) -> tuple[str | None, str | None, str | None, int | None, str | None]:
    from sqlalchemy.engine import make_url

    u = make_url(url)
    return u.username, u.password, u.host, u.port, u.database


def test_role_specs_discover_every_domain_app_with_normalised_names() -> None:
    by_role = {s.role: s for s in SPECS}
    assert by_role["zogo_platform"].url_variable == "ZOGO_DATABASE_URL"
    assert by_role["zogo_app_status_desk"].url_variable == "ZOGO_DATABASE_URL_STATUS_DESK"
    assert by_role["zogo_app_status_desk"].password_variable == "ZOGO_DB_PASSWORD_STATUS_DESK"  # noqa: S105
    assert by_role["zogo_app_cloud"].password_variable == "ZOGO_DB_PASSWORD_CLOUD"  # noqa: S105
    assert not any(s.role.startswith("zogo_app__") or "template" in s.role for s in SPECS)


def test_derivation_for_local_url_keeps_host_port_database_query_and_encodes_password() -> None:
    result = sc.derive_local_environment(_local_env(), SPECS)
    assert result.problems == []
    assert sorted(result.derived) == sorted(s.url_variable for s in SPECS)
    user, password, host, port, database = _parsed(result.env["ZOGO_DATABASE_URL"])
    assert (user, password, host, port, database) == (
        "zogo_platform",
        PW_PLATFORM,
        "localhost",
        5432,
        "zogo",
    )
    assert "sslmode=disable" in result.env["ZOGO_DATABASE_URL"]
    assert PW_PLATFORM not in result.env["ZOGO_DATABASE_URL"]  # stored percent-encoded
    assert _parsed(result.env["ZOGO_DATABASE_URL_STATUS_DESK"])[:2] == (
        "zogo_app_status_desk",
        PW_DESK,
    )
    assert _parsed(result.env["ZOGO_DATABASE_URL_HOME"])[:2] == ("zogo_app_home", PW_HOME)


def test_derivation_for_supabase_pooler_keeps_the_project_ref_suffix() -> None:
    result = sc.derive_local_environment(_local_env(POOLER_MIGRATION), SPECS)
    assert result.problems == []
    assert _parsed(result.env["ZOGO_DATABASE_URL"])[0] == "zogo_platform.projref"
    assert _parsed(result.env["ZOGO_DATABASE_URL_CLOUD"])[0] == "zogo_app_cloud.projref"
    assert _parsed(result.env["ZOGO_DATABASE_URL_CLOUD"])[2:] == (
        "pooler.example",
        5432,
        "postgres",
    )
    assert sc.role_url_username_mismatches(result.env) == []


def test_derivation_matches_the_shared_platform_core_logic() -> None:
    from platform_core.db.migrations_support import derive_role_url

    placeholder = derive_role_url(POOLER_MIGRATION, "zogo_app_home")
    assert "<password>" in placeholder
    result = sc.derive_local_environment(_local_env(POOLER_MIGRATION), SPECS)
    assert result.env["ZOGO_DATABASE_URL_HOME"] == derive_role_url(
        POOLER_MIGRATION, "zogo_app_home", PW_HOME
    )


def test_blank_url_is_derived_and_explicit_matching_url_is_kept_untouched() -> None:
    explicit = "postgresql://zogo_platform:" + "Pl%40t%3Aform%2Fpw%231%20x%25" + "@h:5432/zogo"
    env = _local_env(ZOGO_DATABASE_URL=explicit, ZOGO_DATABASE_URL_CLOUD="   ")
    result = sc.derive_local_environment(env, SPECS)
    assert result.problems == []
    assert result.env["ZOGO_DATABASE_URL"] == explicit
    assert "ZOGO_DATABASE_URL" not in result.derived
    assert "ZOGO_DATABASE_URL_CLOUD" in result.derived


def test_input_environment_is_not_mutated() -> None:
    env = _local_env()
    before = dict(env)
    sc.derive_local_environment(env, SPECS)
    assert env == before


def test_password_mismatch_is_reported_by_variable_names_only() -> None:
    other = "postgresql://zogo_platform:another-pw-canary@h:5432/zogo"
    result = sc.derive_local_environment(_local_env(ZOGO_DATABASE_URL=other), SPECS)
    assert result.problems == [
        "password in ZOGO_DATABASE_URL does not match ZOGO_DB_PASSWORD_PLATFORM; "
        "remove the URL line to let dev.py derive it, or make them equal"
    ]
    text = " ".join(result.problems)
    for secret in ("another-pw-canary", PW_PLATFORM, "mig-pw-canary"):
        assert secret not in text


def test_user_mismatch_is_reported_without_values() -> None:
    wrong = f"postgresql://zogo_app_home:{PW_CLOUD}@h:5432/zogo"
    result = sc.derive_local_environment(_local_env(ZOGO_DATABASE_URL_CLOUD=wrong), SPECS)
    assert len(result.problems) == 1
    assert "ZOGO_DATABASE_URL_CLOUD" in result.problems[0]
    assert "zogo_app_cloud" in result.problems[0]
    assert PW_CLOUD not in result.problems[0]


@pytest.mark.parametrize("wrap", ['"{}"', "'{}'", " {}", "{} ", '"{}', "{}'"])
def test_quotes_or_whitespace_around_url_or_password_fail(wrap: str) -> None:
    url = f"postgresql://zogo_platform:{'abc-def-ghi'}@h:5432/zogo"
    wrapped = wrap.format(url)
    result = sc.derive_local_environment(
        _local_env(
            ZOGO_DATABASE_URL=wrapped,
            ZOGO_DB_PASSWORD_PLATFORM="abc-def-ghi",  # noqa: S106
        ),
        SPECS,
    )
    assert result.problems == [
        "ZOGO_DATABASE_URL has surrounding quotes or whitespace; remove them"
    ]
    pw_wrapped = sc.derive_local_environment(
        _local_env(ZOGO_DB_PASSWORD_HOME=wrap.format("pw-value")), SPECS
    )
    assert "ZOGO_DB_PASSWORD_HOME has surrounding quotes or whitespace; remove them" in (
        pw_wrapped.problems
    )
    assert "ZOGO_DATABASE_URL_HOME" not in pw_wrapped.derived
    assert "pw-value" not in " ".join(pw_wrapped.problems)


def test_wrapped_migration_url_fails_by_name() -> None:
    result = sc.derive_local_environment(_local_env(f'"{LOCAL_MIGRATION}"'), SPECS)
    assert result.problems == [
        "ZOGO_MIGRATION_DATABASE_URL has surrounding quotes or whitespace; remove them"
    ]
    assert result.derived == []


def test_missing_password_blocks_derivation_and_names_the_variable() -> None:
    env = _local_env()
    del env["ZOGO_DB_PASSWORD_HOME"]
    result = sc.derive_local_environment(env, SPECS)
    assert result.problems == [
        "cannot derive ZOGO_DATABASE_URL_HOME: ZOGO_DB_PASSWORD_HOME is not set"
    ]
    assert "ZOGO_DATABASE_URL_HOME" not in result.env
    assert "ZOGO_DATABASE_URL_CLOUD" in result.derived


def test_without_a_migration_url_nothing_is_derived() -> None:
    env = _local_env()
    del env["ZOGO_MIGRATION_DATABASE_URL"]
    result = sc.derive_local_environment(env, SPECS)
    assert result.derived == [] and result.problems == []
    assert "ZOGO_DATABASE_URL" not in result.env


@pytest.mark.parametrize("value", ["staging", "production", "", "LOCAL"])
def test_derivation_and_checks_are_skipped_outside_local_and_test(value: str) -> None:
    env = _local_env(ZOGO_ENV=value, ZOGO_DATABASE_URL="postgresql://zogo_platform:x@h/zogo")
    result = sc.derive_local_environment(env, SPECS)
    assert result.env == env
    assert result.derived == [] and result.problems == []
    assert "ZOGO_DATABASE_URL_CLOUD" not in result.env


def test_test_environment_also_derives() -> None:
    result = sc.derive_local_environment(_local_env(ZOGO_ENV="test"), SPECS)
    assert "ZOGO_DATABASE_URL" in result.derived


def test_production_api_and_worker_have_no_derivation_code_path() -> None:
    import platform_core.config as config_package

    root = Path(config_package.__file__).resolve().parent.parent
    for path in root.rglob("*.py"):
        text = path.read_text(encoding="utf-8")
        assert "derive_local_environment" not in text, path


def test_gate_message_is_unchanged() -> None:
    assert sc.gate_environment({"ZOGO_ENV": "production"}) == (
        "ZOGO_ENV must be 'local' or 'test'; refusing to start anything"
    )


# ---- connection preflight


def test_connection_preflight_reports_per_role_and_never_the_url_or_password() -> None:
    env = sc.derive_local_environment(_local_env(), SPECS).env
    secret_url = env["ZOGO_DATABASE_URL"]

    class DriverError(Exception):
        pass

    def connect(url: str) -> None:
        if url == secret_url:
            raise DriverError(
                f'password authentication failed for user "zogo_platform" pw={PW_PLATFORM}\nextra'
            )

    report = sc.Report()
    ok = sc.connection_preflight(report, env, SPECS, connect)
    assert ok is False
    by_name = {r.name: r for r in report.results}
    failed = by_name["database login zogo_platform"]
    assert failed.status is sc.Status.FAIL
    assert "DriverError: password authentication failed" in failed.reason
    assert by_name["database login zogo_app_cloud"].status is sc.Status.PASS
    rendered = json.dumps(report.to_dict()) + report.to_markdown()
    for secret in (PW_PLATFORM, PW_CLOUD, PW_HOME, PW_DESK, secret_url, "extra"):
        assert secret not in rendered


def test_connection_preflight_passes_when_every_role_connects() -> None:
    env = sc.derive_local_environment(_local_env(), SPECS).env
    seen: list[str] = []
    report = sc.Report()
    assert sc.connection_preflight(report, env, SPECS, seen.append) is True
    assert len(seen) == len(SPECS)
    assert all(r.status is sc.Status.PASS for r in report.results)


def test_connection_preflight_uses_sqlalchemy_orig_message() -> None:
    class Wrapper(Exception):  # mimics sqlalchemy.exc.DBAPIError
        def __init__(self) -> None:
            super().__init__("wrapper text with the whole statement")
            self.orig = ConnectionError("server closed the connection")

    assert sc.describe_connect_error(Wrapper()) == "ConnectionError: server closed the connection"


def test_default_connect_has_a_five_second_timeout() -> None:
    assert sc.CONNECT_TIMEOUT_SECONDS == 5


def test_status_desk_web_is_started_on_5175_with_its_own_log_and_app_id() -> None:
    assert sc.STATUS_DESK_PORT == 5175
    by_label = {entry[0]: entry for entry in sc.FRONTENDS}
    assert list(by_label) == ["cloud-web", "home-web", "status-desk-web", "portal-web"]
    _, package, port, app_id, _subject = by_label["status-desk-web"]
    assert (package, port, app_id) == ("@zogo/status-desk-web", 5175, "status_desk")
    assert sc.FRONTEND_PORTS == (5173, 5174, 5175, 5176)
    assert len(set(sc.FRONTEND_PORTS)) == len(sc.FRONTEND_PORTS)


def test_portal_web_is_started_on_5176_without_an_auth_subject() -> None:
    assert sc.PORTAL_PORT == 5176
    by_label = {entry[0]: entry for entry in sc.FRONTENDS}
    _, package, port, app_id, subject = by_label["portal-web"]
    assert (package, port, app_id, subject) == ("@zogo/portal-web", 5176, "portal", "")
    command = sc.vite_command(package, port)
    assert isinstance(command, list)
    assert command[1:3] == ["--filter", "@zogo/portal-web"]
    assert command[-3:] == ["--port", "5176", "--strictPort"]


def test_vite_command_pins_the_status_desk_port_and_never_uses_a_shell_string() -> None:
    command = sc.vite_command("@zogo/status-desk-web", sc.STATUS_DESK_PORT)
    assert isinstance(command, list)
    assert command[1:3] == ["--filter", "@zogo/status-desk-web"]
    assert command[-3:] == ["--port", "5175", "--strictPort"]


def test_vite_env_for_status_desk_carries_only_public_settings() -> None:
    env = sc.vite_env({"PATH": "p"}, "status_desk", "status-desk-test")
    assert env["VITE_ZOGO_APP_ID"] == "status_desk"
    assert env["VITE_ZOGO_API_BASE_URL"] == "/api/v1"
    assert env["VITE_ZOGO_AUTH_MODE"] == "local-test"


def test_check_frontends_requires_html_from_every_dev_server(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    asked: list[str] = []

    def fake_http(method: str, url: str, **_kwargs: object) -> sc.Response:
        asked.append(url)
        if url.endswith(":5175/"):
            return sc.Response(200, {"content-type": "application/json"}, "{}")
        return sc.Response(200, {"content-type": "text/html"}, "<!doctype html><html></html>")

    monkeypatch.setattr(sc, "http", fake_http)
    report = sc.Report()
    sc.check_frontends(report, {})
    html_checks = {r.name: r.status for r in report.results if r.name.endswith("serves HTML")}
    assert html_checks["cloud-web serves HTML"] is sc.Status.PASS
    assert html_checks["home-web serves HTML"] is sc.Status.PASS
    assert html_checks["status-desk-web serves HTML"] is sc.Status.FAIL
    assert html_checks["portal-web serves HTML"] is sc.Status.PASS
    assert any(url.endswith(":5175/") for url in asked)
    assert any(url.endswith(":5176/") for url in asked)
