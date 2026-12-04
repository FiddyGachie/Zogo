"""Completeness tests for ``.env.example`` and per-app env templates (task 2.4, R2.1 R2.2 R2.5).

Apps are discovered through ``load_apps`` (installed ``zogo.apps`` entry points) plus the
``reference_third`` fixture (task 10.2). Templates are scanned with ``scripts/secret_scan.py``
(task 17.4).
"""

from __future__ import annotations

import re
from collections.abc import Iterable
from pathlib import Path

import pytest
from platform_core.apps.naming import app_setting_names
from platform_core.registry import AppRegistry, load_apps
from zogo_api.settings import Settings

from scripts.secret_scan import scan_files
from tests.fixture_apps import FIXTURE_APP_ID, FIXTURE_DIR, fixture_entry_points

ROOT = Path(__file__).resolve().parents[2]
ROOT_TEMPLATE = ROOT / ".env.example"
ASSIGNMENT = re.compile(r"^([A-Z][A-Z0-9_]*)=(.*)$")


def parse_template(path: Path) -> dict[str, tuple[str, bool]]:
    """Return ``{variable: (value, has_preceding_comment)}`` for the assignments in ``path``."""
    result: dict[str, tuple[str, bool]] = {}
    previous = ""
    for line in path.read_text(encoding="utf-8").splitlines():
        match = ASSIGNMENT.match(line)
        if match:
            result[match.group(1)] = (match.group(2), previous.startswith("#"))
        previous = line
    return result


def missing_variables(template: Path, expected: Iterable[str]) -> list[str]:
    """Messages naming each expected variable absent from ``template`` and the template path."""
    present = parse_template(template)
    return [f"{name} missing from {template}" for name in expected if name not in present]


def settings_variable_names() -> list[str]:
    names: list[str] = []
    for field in Settings.model_fields.values():
        alias = field.validation_alias
        assert isinstance(alias, str), "every settings field must have a string alias"
        names.append(alias)
    return names


# ---------------------------------------------------------------- root .env.example


def test_root_template_lists_every_settings_variable() -> None:
    assert missing_variables(ROOT_TEMPLATE, settings_variable_names()) == []


def test_missing_variable_message_names_variable_and_template(tmp_path: Path) -> None:
    template = tmp_path / "env.example"
    template.write_text("# present\nZOGO_ENV=local\n", encoding="utf-8")
    messages = missing_variables(template, ["ZOGO_ENV", "ZOGO_AUTH_MODE"])
    assert messages == [f"ZOGO_AUTH_MODE missing from {template}"]


def test_root_template_comments_variables_or_their_documented_group() -> None:
    entries = parse_template(ROOT_TEMPLATE)
    lines = ROOT_TEMPLATE.read_text(encoding="utf-8").splitlines()
    for name, (_, has_comment) in entries.items():
        index = next(i for i, line in enumerate(lines) if line.startswith(f"{name}="))
        if not has_comment and name.startswith("ZOGO_HOME_"):
            assert any(
                line.startswith("# ZOGO Home simulator-only settings") for line in lines[:index]
            ), f"{name} has no documented group in {ROOT_TEMPLATE}"
            continue
        assert has_comment, f"{name} has no comment line in {ROOT_TEMPLATE}"
        comment = lines[index - 1].lower()
        assert "required" in comment or "optional" in comment, f"{name}: state required/optional"


def test_root_template_local_defaults() -> None:
    entries = parse_template(ROOT_TEMPLATE)
    assert entries["ZOGO_AUTH_MODE"][0] == "local_test"
    assert entries["ZOGO_ENV"][0] == "local"


def test_root_template_documents_convention_and_known_per_app_overrides() -> None:
    text = ROOT_TEMPLATE.read_text(encoding="utf-8")
    for pattern in (
        "ZOGO_DATABASE_URL_{APP_ID_UPPER}",
        "ZOGO_STORAGE_ACCESS_KEY_{APP_ID_UPPER}",
        "ZOGO_STORAGE_SECRET_KEY_{APP_ID_UPPER}",
        "ZOGO_APPROVAL_TTL_SECONDS_{APP_ID_UPPER}",
    ):
        assert pattern in text
    app_variables = re.findall(
        r"^(?:ZOGO_DATABASE_URL|ZOGO_STORAGE_ACCESS_KEY|ZOGO_STORAGE_SECRET_KEY|"
        r"ZOGO_APPROVAL_TTL_SECONDS)_([A-Z][A-Z0-9_]*)=",
        text,
        re.MULTILINE,
    )
    assert set(app_variables) <= {"CLOUD", "HOME"}
    for app_id in set(app_variables):
        template = ROOT / "apps" / f"zogo-{app_id.lower()}" / "domain" / "env.example"
        template_variables = parse_template(template)
        expected = {
            f"ZOGO_DATABASE_URL_{app_id}",
            f"ZOGO_STORAGE_ACCESS_KEY_{app_id}",
            f"ZOGO_STORAGE_SECRET_KEY_{app_id}",
        }
        assert expected <= set(template_variables)


def test_root_template_loads_as_valid_local_settings() -> None:
    from zogo_api.settings import load_settings

    environ = {name: value for name, (value, _) in parse_template(ROOT_TEMPLATE).items()}
    settings = load_settings(environ)
    assert settings.env == "local"
    assert settings.auth_mode == "local_test"


def test_root_template_values_are_placeholders() -> None:
    suspicious = re.compile(
        r"AKIA[0-9A-Z]{16}|eyJ[A-Za-z0-9_-]{10,}|-----BEGIN|sk-[A-Za-z0-9]{20,}"
    )
    text = ROOT_TEMPLATE.read_text(encoding="utf-8")
    assert not suspicious.search(text)
    for name, (value, _) in parse_template(ROOT_TEMPLATE).items():
        if "DATABASE_URL" in name:
            assert "change-me" in value, f"{name} must use a placeholder password"


def test_root_template_has_no_secret_scanner_findings() -> None:
    """R2.2: the Scan_Job scanner and rules report nothing for the root and per-app templates."""
    templates = [ROOT_TEMPLATE, *sorted((ROOT / "apps").glob("*/domain/env.example"))]
    assert len(templates) >= 3
    findings = [f.render() for f in scan_files(templates)]
    assert findings == []


def test_scanner_reports_synthetic_credential(tmp_path: Path) -> None:
    sample = tmp_path / "sample.txt"
    sample.write_text("aws_key = AKIA" + "IOSFODNN7EXAMPLQ\n", encoding="utf-8")
    findings = scan_files([sample])
    assert findings
    assert all("AKIA" not in f.render() for f in findings)


def test_scanner_never_reads_real_env_files(tmp_path: Path) -> None:
    env = tmp_path / ".env"
    env.write_text("KEY=AKIA" + "IOSFODNN7EXAMPLQ\n", encoding="utf-8")
    assert scan_files([env]) == []


# ---------------------------------------------------------------- per-app templates


def check_app_template(app_id: str, template: Path) -> list[str]:
    names = app_setting_names(app_id)
    problems = missing_variables(template, names.all_variables)
    if not template.exists():
        return [f"template {template} does not exist"]
    entries = parse_template(template)
    problems += [
        f"{name} has no comment line in {template}"
        for name in names.all_variables
        if name in entries and not entries[name][1]
    ]
    return problems


def discovered_templates(monkeypatch: pytest.MonkeyPatch) -> list[tuple[str, Path]]:
    """Discover apps through ``load_apps``: installed entry points plus the fixture."""
    monkeypatch.syspath_prepend(str(FIXTURE_DIR))
    registry = AppRegistry()
    installed = load_apps(registry)
    fixture = load_apps(registry, discover=fixture_entry_points)
    assert installed.ok and fixture.ok, (installed.failures, fixture.failures)
    found: list[tuple[str, Path]] = []
    for app_id in registry.app_ids():
        definition = registry.get_definition(app_id)
        assert definition is not None
        found.append((app_id, definition.env_template))
    return found


def test_reference_app_templates_exist(monkeypatch: pytest.MonkeyPatch) -> None:
    # Any additionally discovered app (e.g. status_desk) is allowed; none may need core edits.
    discovered_ids = {app_id for app_id, _ in discovered_templates(monkeypatch)}
    assert {"cloud", "home", FIXTURE_APP_ID} <= discovered_ids


@pytest.mark.parametrize("app_id", ["cloud", "home"])
def test_reference_app_template_has_its_per_app_variables(app_id: str) -> None:
    template = ROOT / "apps" / f"zogo-{app_id}" / "domain" / "env.example"
    assert check_app_template(app_id, template) == []


def test_app_template_check_names_variable_and_path(tmp_path: Path) -> None:
    template = tmp_path / "env.example"
    template.write_text(
        "# db\nZOGO_DATABASE_URL_DEMO=x\n# key\nZOGO_STORAGE_ACCESS_KEY_DEMO=x\n", encoding="utf-8"
    )
    problems = check_app_template("demo", template)
    assert f"ZOGO_STORAGE_SECRET_KEY_DEMO missing from {template}" in problems
    assert f"ZOGO_APPROVAL_TTL_SECONDS_DEMO missing from {template}" in problems


def test_root_template_only_repeats_specified_per_app_settings(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    root_names = set(parse_template(ROOT_TEMPLATE))
    expected_root_overrides = {
        "ZOGO_APPROVAL_TTL_SECONDS_HOME",
        "ZOGO_DATABASE_URL_CLOUD",
        "ZOGO_STORAGE_ACCESS_KEY_CLOUD",
        "ZOGO_STORAGE_SECRET_KEY_CLOUD",
        "ZOGO_APPROVAL_TTL_SECONDS_CLOUD",
    }
    all_app_settings: set[str] = set()
    for app_id, _ in discovered_templates(monkeypatch):
        all_app_settings.update(app_setting_names(app_id).all_variables)
    assert root_names & all_app_settings == expected_root_overrides


def test_discovered_apps_templates_complete(monkeypatch: pytest.MonkeyPatch) -> None:
    """Every discovered app, including the reference_third fixture, ships a complete template.

    The root ``.env.example`` is never edited for a new app (R2.5, R8.10, R8.23).
    """
    discovered = discovered_templates(monkeypatch)
    assert {"cloud", "home", FIXTURE_APP_ID} <= {app_id for app_id, _ in discovered}
    for app_id, template in discovered:
        assert check_app_template(app_id, template) == [], app_id
    root_names = set(parse_template(ROOT_TEMPLATE))
    all_app_settings = {
        variable for app_id, _ in discovered for variable in app_setting_names(app_id).all_variables
    }
    expected_root_overrides = {
        "ZOGO_APPROVAL_TTL_SECONDS_HOME",
        "ZOGO_DATABASE_URL_CLOUD",
        "ZOGO_STORAGE_ACCESS_KEY_CLOUD",
        "ZOGO_STORAGE_SECRET_KEY_CLOUD",
        "ZOGO_APPROVAL_TTL_SECONDS_CLOUD",
    }
    assert root_names & all_app_settings == expected_root_overrides
    assert FIXTURE_APP_ID.upper() not in ROOT_TEMPLATE.read_text(encoding="utf-8")
