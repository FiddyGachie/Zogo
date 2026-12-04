"""Offline checks of revision ``cloud_security_0003`` (no database, no .env).

Parses the module and renders ``alembic upgrade/downgrade --sql`` with a dummy URL. Behaviour on
a real database (RLS isolation, CHECK rejections) is covered by the integration tests of task 37.2.
"""

from __future__ import annotations

import importlib.util
import os
import re
import subprocess
import sys
from pathlib import Path

import pytest
from platform_core.db.migrations_support import ROLE_PASSWORD_VARIABLES

ROOT = Path(__file__).resolve().parents[2]
VERSIONS = ROOT / "skeleton" / "migrations" / "versions"
DUMMY_URL = "postgresql://offline:offline@localhost:5432/offline"
START = "Running upgrade home_safety_0002 -> cloud_security_0003"
NEW_TABLES = ("cloud_zip_upload", "cloud_analysis_run")


def _alembic_sql(*args: str) -> str:
    env = dict(os.environ)
    env.update(ZOGO_SKIP_DOTENV="1", ZOGO_ENV="test", ZOGO_MIGRATION_DATABASE_URL=DUMMY_URL)
    for variable in ROLE_PASSWORD_VARIABLES.values():
        env.pop(variable, None)
    env.pop("ZOGO_MIGRATION_DROP_ROLES", None)
    done = subprocess.run(  # noqa: S603
        [sys.executable, "-m", "alembic", *args, "--sql"],
        cwd=ROOT,
        env=env,
        capture_output=True,
        text=True,
        check=False,
        timeout=300,
    )
    assert done.returncode == 0, f"alembic {' '.join(args)} failed:\n{done.stderr[-2000:]}"
    return done.stdout


@pytest.fixture(scope="module")
def upgrade_sql() -> str:
    full = _alembic_sql("upgrade", "head")
    return full[full.index(START) :]


@pytest.fixture(scope="module")
def downgrade_sql() -> str:
    return _alembic_sql("downgrade", "cloud_security_0003:home_safety_0002")


def test_revision_sits_at_the_single_head_after_home_safety_0002() -> None:
    spec = importlib.util.spec_from_file_location(
        "cloud_security_0003_under_test", VERSIONS / "cloud_security_0003.py"
    )
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    assert module.revision == "cloud_security_0003"
    assert module.down_revision == "home_safety_0002"
    assert module.NEW_TABLES == NEW_TABLES


def test_applied_revisions_are_not_edited() -> None:
    assert 'down_revision: str | None = "mission_engine_0002"' in (
        VERSIONS / "cloud_security_0001.py"
    ).read_text("utf-8")
    assert 'down_revision: str | None = "mission_engine_0004"' in (
        VERSIONS / "home_safety_0002.py"
    ).read_text("utf-8")


def test_columns_and_checks(upgrade_sql: str) -> None:
    assert "snapshot_digest TEXT" in upgrade_sql
    assert "snapshot_digest ~ '^sha256:[0-9a-f]{64}$'" in upgrade_sql
    assert "(commit_sha IS NULL) <> (snapshot_digest IS NULL)" in upgrade_sql
    assert "origin TEXT DEFAULT 'imported' NOT NULL" in upgrade_sql
    assert "origin in ('imported','server_analysis')" in upgrade_sql
    assert "provider_id in ('github','local_fixture','zip_upload')" in upgrade_sql
    assert "'known_exploited','osv_batch'" in upgrade_sql
    assert "'zip_summary','analysis_summary'" in upgrade_sql
    for code in (
        "server_analysis_not_run",
        "analysis_scope_dependencies_only",
        "snapshot_is_archive_hash",
        "zip_files_excluded",
        "analysis_unavailable",
        "advisory_data_unavailable",
        "packages_not_audited",
        "analysis_sandbox_partial",
    ):
        assert f"'{code}'" in upgrade_sql


def test_unique_key_of_the_audit_retry(upgrade_sql: str) -> None:
    assert re.search(r"UNIQUE \(snapshot_id, analysis_run_id, tool_name\)", upgrade_sql), (
        "unique key (snapshot_id, analysis_run_id, tool_name) missing"
    )


@pytest.mark.parametrize("table", NEW_TABLES)
def test_new_tables_have_forced_rls_and_no_delete_or_truncate(upgrade_sql: str, table: str) -> None:
    assert f"ALTER TABLE app_cloud.{table} ENABLE ROW LEVEL SECURITY" in upgrade_sql
    assert f"ALTER TABLE app_cloud.{table} FORCE ROW LEVEL SECURITY" in upgrade_sql
    assert re.search(rf"CREATE POLICY tenant_app_isolation ON app_cloud\.{table} ", upgrade_sql)
    assert f"GRANT SELECT, INSERT ON app_cloud.{table} TO zogo_app_cloud" in upgrade_sql
    assert f"REVOKE ALL ON app_cloud.{table} FROM zogo_app_cloud, zogo_app_home" in upgrade_sql
    grants = [ln for ln in upgrade_sql.splitlines() if "GRANT" in ln and table in ln]
    assert grants and all("DELETE" not in ln and "TRUNCATE" not in ln for ln in grants)


def test_policy_uses_both_session_helpers_in_using_and_with_check(upgrade_sql: str) -> None:
    policies = re.findall(
        r"CREATE POLICY tenant_app_isolation ON app_cloud\.cloud_\w+ .*", upgrade_sql
    )
    assert len(policies) == len(NEW_TABLES)
    for policy in policies:
        assert policy.count("platform.current_tenant()") == 2
        assert policy.count("platform.current_app()") == 2


def test_composite_tenant_keys(upgrade_sql: str) -> None:
    for name in (
        "cloud_zip_upload_tenant_app_id_key",
        "cloud_analysis_run_tenant_app_id_key",
        "cloud_analysis_run_snapshot_id_key",
        "zip_upload_repository_scope",
        "analysis_run_snapshot_scope",
        "analysis_run_upload_scope",
        "scan_analysis_run_scope",
    ):
        assert name in upgrade_sql
    assert "FOREIGN KEY(tenant_id, app_id, upload_id)" in upgrade_sql


def test_provider_revoke_is_the_last_statement_on_the_new_tables(upgrade_sql: str) -> None:
    grant = upgrade_sql.rindex("GRANT UPDATE")
    revoke = upgrade_sql.index("'anon', 'authenticated', 'service_role'")
    assert grant < revoke


def test_downgrade_restores_earlier_definitions(downgrade_sql: str) -> None:
    assert "DROP TABLE IF EXISTS app_cloud.cloud_analysis_run CASCADE" in downgrade_sql
    assert "DROP TABLE IF EXISTS app_cloud.cloud_zip_upload CASCADE" in downgrade_sql
    assert "provider_id in ('github','local_fixture'))" in downgrade_sql
    assert "'known_exploited'))" in downgrade_sql
    assert "ALTER COLUMN commit_sha SET NOT NULL" in downgrade_sql
    assert "ALTER COLUMN credential_ref SET NOT NULL" in downgrade_sql
    assert "DROP COLUMN snapshot_digest" in downgrade_sql
    assert "DROP COLUMN origin" in downgrade_sql
    assert "'zip_summary'" not in downgrade_sql
    # Dropping a table drops its policies and grants, so the downgrade grants nothing.
    assert "GRANT" not in downgrade_sql.replace("ZOGO", "")
