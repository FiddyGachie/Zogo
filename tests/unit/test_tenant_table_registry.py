"""Offline registry test: every ``tenant_id`` table has a registered negative test (R6.6).

The table set comes from the migration SQL and from the SQLAlchemy Core metadata. No database
connection is made. The live-catalog variant is
tests/integration/test_tenant_registry_integration.py.
"""

from __future__ import annotations

from pathlib import Path

from platform_core.repositories import tables

from tests.tenant_registry import (
    NEGATIVE_TESTS,
    ROOT,
    STATUS_DESK_VERSIONS,
    check_registered_tests,
    describe_missing,
    find_unregistered,
    tenant_tables_from_migrations,
)

VERSIONS = ROOT / "skeleton" / "migrations" / "versions"


def _migrated() -> frozenset[str]:
    """Root tree plus the Status Desk tree (its own Alembic tree, run after the root one)."""
    return tenant_tables_from_migrations(VERSIONS) | tenant_tables_from_migrations(
        STATUS_DESK_VERSIONS
    )


def _core_tenant_tables() -> frozenset[str]:
    return frozenset(
        f"{t.schema}.{t.name}" for t in tables.metadata.tables.values() if "tenant_id" in t.c
    )


def test_migration_scan_finds_the_platform_tenant_tables() -> None:
    found = tenant_tables_from_migrations(VERSIONS)
    assert {"platform.membership", "platform.app_installation", "platform.audit_event"} <= found
    assert "platform.tenant" not in found  # keyed by ``id``, no tenant_id column


def test_every_migrated_tenant_table_has_a_registered_negative_test() -> None:
    missing = find_unregistered(_migrated(), NEGATIVE_TESTS)
    assert not missing, describe_missing(missing)


def test_core_metadata_tenant_tables_are_registered_and_migrated() -> None:
    core = _core_tenant_tables()
    missing = find_unregistered(core, NEGATIVE_TESTS)
    assert not missing, describe_missing(missing)
    assert core <= _migrated(), "Core table not in a migration"


def test_status_desk_tables_are_found_in_their_own_tree() -> None:
    found = tenant_tables_from_migrations(STATUS_DESK_VERSIONS)
    assert found == {"app_status_desk.component", "app_status_desk.notice"}


def test_registry_has_no_stale_entries() -> None:
    stale = sorted(set(NEGATIVE_TESTS) - _migrated())
    assert not stale, f"registered tables that have no tenant_id column in a migration: {stale}"


def test_registered_negative_tests_exist_and_are_integration_marked() -> None:
    assert check_registered_tests(NEGATIVE_TESTS) == []


def test_unregistered_table_is_reported_by_name() -> None:
    missing = find_unregistered({"app_cloud.incident", "platform.membership"}, NEGATIVE_TESTS)
    assert missing == ["app_cloud.incident"]
    assert "app_cloud.incident" in describe_missing(missing)


def test_registration_check_reports_missing_function_and_file(tmp_path: Path) -> None:
    (tmp_path / "t.py").write_text("import pytest\npytestmark = pytest.mark.integration\n")
    problems = check_registered_tests(
        {"app_home.sensor": "t.py::test_gone", "app_home.hub": "nope.py::test_x"}, tmp_path
    )
    assert any("app_home.sensor" in p and "test_gone" in p for p in problems)
    assert any("app_home.hub" in p and "does not exist" in p for p in problems)


def test_tenant_scan_ignores_tables_without_the_column(tmp_path: Path) -> None:
    (tmp_path / "m.py").write_text(
        'SQL = """\nCREATE TABLE app_cloud.thing (\n  id uuid PRIMARY KEY,\n'
        "  tenant_id uuid NOT NULL\n);\n"
        "CREATE TABLE app_cloud.lookup (\n  id uuid PRIMARY KEY\n);\n"
        'CREATE TABLE other.x (\n  tenant_id uuid\n);\n"""\n'
    )
    assert tenant_tables_from_migrations(tmp_path) == {"app_cloud.thing"}
