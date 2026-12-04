"""Offline checks of the Status Desk Alembic tree (``apps/status-desk/domain``). No database.

The SQL is rendered with ``--sql`` and a dummy URL. ``ZOGO_SKIP_DOTENV`` is not used: Alembic
ignores it by design. Instead every variable the assertions depend on is set explicitly in the
child environment, and the loader never overrides a variable that is already set.
"""

from __future__ import annotations

import importlib.util
import os
import re
import subprocess
import sys
from pathlib import Path
from types import ModuleType, SimpleNamespace
from typing import Any

import pytest
from alembic.config import Config
from alembic.script import ScriptDirectory

ROOT = Path(__file__).resolve().parents[3]
TREE = ROOT / "apps" / "status-desk" / "domain"
INI = "apps/status-desk/domain/alembic.ini"
REVISION_FILE = TREE / "migrations" / "versions" / "0001_status_desk_schema.py"
DUMMY_URL = "postgresql://offline:offline@localhost:5432/offline"
CANARY = "CANARY-SD-Pw-9Zq!x"
ROLE = "zogo_app_status_desk"


def _alembic(*args: str, extra: dict[str, str] | None = None) -> subprocess.CompletedProcess[str]:
    env = dict(os.environ)
    env.update(
        {
            "ZOGO_ENV": "test",
            "ZOGO_MIGRATION_DATABASE_URL": DUMMY_URL,
            "ZOGO_DB_PASSWORD_STATUS_DESK": "",
            "ZOGO_MIGRATION_DROP_ROLES": "",
            "ZOGO_MIGRATION_LOCK_TIMEOUT_MS": "",
            "ZOGO_MIGRATION_STATEMENT_TIMEOUT_MS": "",
        }
    )
    env.update(extra or {})
    return subprocess.run(  # noqa: S603
        [sys.executable, "-m", "alembic", "-c", INI, *args],
        cwd=ROOT,
        env=env,
        capture_output=True,
        text=True,
        check=False,
        timeout=300,
    )


def _sql(*args: str, extra: dict[str, str] | None = None) -> str:
    done = _alembic(*args, "--sql", extra=extra)
    assert done.returncode == 0, f"alembic {' '.join(args)} failed:\n{done.stderr[-2000:]}"
    return done.stdout


@pytest.fixture(scope="module")
def upgrade_sql() -> str:
    return _sql("upgrade", "head", extra={"ZOGO_DB_PASSWORD_STATUS_DESK": CANARY})


@pytest.fixture(scope="module")
def downgrade_sql() -> str:
    return _sql("downgrade", "0001_status_desk:base")


@pytest.fixture(scope="module")
def downgrade_drop_roles_sql() -> str:
    return _sql("downgrade", "0001_status_desk:base", extra={"ZOGO_MIGRATION_DROP_ROLES": "1"})


def _table(sql: str, name: str) -> str:
    match = re.search(rf"CREATE TABLE app_status_desk\.{name} \((.*?)\n\);", sql, re.DOTALL)
    assert match is not None, f"CREATE TABLE app_status_desk.{name} not found"
    return match.group(1)


# ---- the tree itself


def test_status_desk_tree_has_one_head_and_is_independent_of_the_root_tree() -> None:
    cfg = Config(str(ROOT / INI))
    cfg.set_main_option("script_location", str(TREE / "migrations"))
    assert ScriptDirectory.from_config(cfg).get_heads() == ["0001_status_desk"]


def test_env_uses_the_migration_url_and_never_the_app_url() -> None:
    text = (TREE / "migrations" / "env.py").read_text(encoding="utf-8")
    assert "resolve_migration_url" in text
    assert "load_project_dotenv" in text
    assert "migration_timeout_statements" in text
    code = "\n".join(line for line in text.splitlines() if not line.lstrip().startswith("#"))
    assert 'environ.get("ZOGO_DATABASE_URL_STATUS_DESK"' not in code
    assert "ZOGO_TEST_DATABASE_URL" not in text
    assert "sqlalchemy.url" not in code


def test_missing_migration_url_fails_and_does_not_fall_back_to_the_app_url() -> None:
    done = _alembic(
        "upgrade",
        "head",
        "--sql",
        extra={
            "ZOGO_MIGRATION_DATABASE_URL": "",
            "ZOGO_DATABASE_URL_STATUS_DESK": "postgresql://app:app@localhost:5432/app",
        },
    )
    assert done.returncode != 0
    assert "ZOGO_MIGRATION_DATABASE_URL" in done.stderr
    assert "localhost" not in done.stdout


def test_malformed_timeout_is_refused_online_helper_names_the_variable() -> None:
    from platform_core.db.engine import DatabaseConfigError
    from platform_core.db.migrations_support import migration_timeout_statements

    assert migration_timeout_statements({"ZOGO_MIGRATION_LOCK_TIMEOUT_MS": "5000"}) == [
        "SET lock_timeout = 5000"
    ]
    with pytest.raises(DatabaseConfigError):
        migration_timeout_statements({"ZOGO_MIGRATION_STATEMENT_TIMEOUT_MS": "1; DROP"})


# ---- upgrade SQL


def test_upgrade_requires_platform_first_then_role_then_tables(upgrade_sql: str) -> None:
    precondition = upgrade_sql.index("run the root migrations first")
    role = upgrade_sql.index("CREATE ROLE %I NOLOGIN")
    component = upgrade_sql.index("CREATE TABLE app_status_desk.component (")
    notice = upgrade_sql.index("CREATE TABLE app_status_desk.notice (")
    assert precondition < role < component < notice


def test_role_is_created_with_every_restriction_and_no_login(upgrade_sql: str) -> None:
    assert (
        "CREATE ROLE %I NOLOGIN NOSUPERUSER NOBYPASSRLS NOCREATEDB NOCREATEROLE\n"
        "      NOINHERIT NOREPLICATION" in upgrade_sql
    )
    assert f"'{ROLE}'" in upgrade_sql


def test_existing_role_is_altered_one_differing_attribute_at_a_time(upgrade_sql: str) -> None:
    alters = re.findall(r"ALTER ROLE [^\n]*", upgrade_sql)
    assert "ALTER ROLE %I %s" in " ".join(alters)
    for line in alters:
        assert not re.search(r"\b(?:NO)?(?:SUPERUSER|BYPASSRLS|REPLICATION)\b", line), line
    assert "WHERE v" in upgrade_sql  # only attributes that differ
    assert "still holds a forbidden attribute" in upgrade_sql  # fail closed afterwards
    assert "rolname::text" in upgrade_sql  # catalog values cast to text


def test_no_password_literal_and_the_canary_is_never_rendered(upgrade_sql: str) -> None:
    assert CANARY not in upgrade_sql
    assert not re.search(r"PASSWORD\s+'", upgrade_sql, re.IGNORECASE)
    assert "localhost" not in upgrade_sql
    # Offline output has no LOGIN statement at all; the server-side block that does is guarded.
    assert "LOGIN PASSWORD" not in upgrade_sql


def test_server_side_password_block_refuses_blank_values() -> None:
    source = REVISION_FILE.read_text(encoding="utf-8")
    guard = source.index("refusing to give role")
    assert source.index("btrim(pw) = ''") < guard < source.index("LOGIN PASSWORD %L")


def test_offline_upgrade_never_applies_a_password(upgrade_sql: str) -> None:
    assert "set_config" not in upgrade_sql
    assert "the role password is applied only by an online upgrade" in upgrade_sql


def test_tables_carry_tenant_and_app_columns_with_the_app_check(upgrade_sql: str) -> None:
    created = [
        n
        for n in re.findall(r"CREATE TABLE app_status_desk\.(\w+)", upgrade_sql)
        if n != "alembic_version_status_desk"
    ]
    assert sorted(created) == ["component", "notice"]
    for name in created:
        body = _table(upgrade_sql, name)
        assert "tenant_id uuid NOT NULL" in body
        assert "app_id text NOT NULL CHECK (app_id = 'status_desk')" in body
    notice = _table(upgrade_sql, "notice")
    assert "UNIQUE (tenant_id, app_id, idempotency_key)" in notice


def test_rls_is_enabled_forced_and_uses_the_shared_tenant_app_policy(upgrade_sql: str) -> None:
    for name in ("component", "notice"):
        enable = upgrade_sql.index(f"ALTER TABLE app_status_desk.{name} ENABLE ROW LEVEL SECURITY")
        force = upgrade_sql.index(f"ALTER TABLE app_status_desk.{name} FORCE ROW LEVEL SECURITY")
        policy = upgrade_sql.index(f"CREATE POLICY tenant_app_isolation ON app_status_desk.{name}")
        assert enable < force < policy
        block = upgrade_sql[policy : upgrade_sql.index("WITH CHECK", policy) + 200]
        assert "tenant_id = platform.current_tenant()" in block
        assert "app_id = platform.current_app()" in block
        assert "current_setting" not in block


def test_grants_go_only_to_the_status_desk_role_and_are_least_privilege(upgrade_sql: str) -> None:
    grants = re.findall(r"^GRANT [^\n;]*", upgrade_sql, re.MULTILINE)
    assert grants
    for line in grants:
        if "WITH INHERIT FALSE" in line or "GRANT %I TO %I" in line:
            continue
        assert line.rstrip().endswith(f"TO {ROLE}"), line
        assert "PUBLIC" not in line
        assert "DELETE" not in line.upper()
        assert "TRUNCATE" not in line.upper()
        assert "ALL PRIVILEGES" not in line.upper()
    assert f"GRANT SELECT, INSERT ON app_status_desk.notice TO {ROLE}" in upgrade_sql
    assert f"GRANT UPDATE (name, status, updated_at) ON app_status_desk.component TO {ROLE}" in (
        upgrade_sql
    )


def test_no_schema_wide_grant_or_revoke_outside_the_new_schema(upgrade_sql: str) -> None:
    for schema in re.findall(r"IN SCHEMA\s+(\w+)", upgrade_sql):
        assert schema == "app_status_desk"
    assert "ON SCHEMA platform FROM" not in upgrade_sql  # only the downgrade revokes this
    assert "ALL TABLES IN SCHEMA platform" not in upgrade_sql
    assert "DROP " not in upgrade_sql


def test_provider_roles_are_revoked_on_the_schema_tables_and_version_table(
    upgrade_sql: str,
) -> None:
    for provider in ("anon", "authenticated", "service_role"):
        assert f"'{provider}'" in upgrade_sql
    assert "REVOKE ALL ON SCHEMA app_status_desk FROM PUBLIC" in upgrade_sql
    assert "REVOKE ALL ON ALL TABLES IN SCHEMA app_status_desk FROM %I" in upgrade_sql
    assert "ARRAY['component', 'notice', 'alembic_version_status_desk']" in upgrade_sql
    assert "REVOKE ALL ON TABLE %s FROM %I" in upgrade_sql
    last_revoke = upgrade_sql.rindex("REVOKE ALL ON TABLE %s FROM %I")
    assert last_revoke > upgrade_sql.index(f"GRANT SELECT ON platform.app_installation TO {ROLE}")


def test_no_owner_change(upgrade_sql: str) -> None:
    assert "OWNER TO" not in upgrade_sql
    assert not re.search(r"ALTER ROLE [^\n]*\bCREATEROLE\b", upgrade_sql)


# ---- downgrade SQL


def test_downgrade_drops_only_its_own_tables_and_keeps_the_role(downgrade_sql: str) -> None:
    assert "DROP TABLE IF EXISTS app_status_desk.notice" in downgrade_sql
    assert "DROP TABLE IF EXISTS app_status_desk.component" in downgrade_sql
    assert "DROP ROLE" not in downgrade_sql
    assert "DROP SCHEMA" not in downgrade_sql
    assert "CASCADE" not in downgrade_sql.upper()
    assert f"REVOKE ALL ON FUNCTION platform.current_tenant() FROM {ROLE}" in downgrade_sql


def test_downgrade_drops_the_role_only_when_explicitly_requested(
    downgrade_drop_roles_sql: str,
) -> None:
    assert f"DROP ROLE IF EXISTS {ROLE}" in downgrade_drop_roles_sql
    assert "DROP SCHEMA" not in downgrade_drop_roles_sql
    assert "CASCADE" not in downgrade_drop_roles_sql.upper()


# ---- password handling in the revision (stubbed ``op``, no database)


class _FakeOp:
    """Records what the revision executes. ``as_sql`` False behaves like an online run."""

    def __init__(self, attributes: dict[str, Any], *, as_sql: bool = False) -> None:
        self.statements: list[str] = []
        self.bound: list[tuple[str, dict[str, Any]]] = []
        self._context = SimpleNamespace(
            as_sql=as_sql, config=SimpleNamespace(attributes=attributes)
        )
        self.bind = SimpleNamespace(execute=self._bind_execute)

    def _bind_execute(self, statement: Any, params: dict[str, Any] | None = None) -> None:
        self.bound.append((str(statement), dict(params or {})))

    def get_context(self) -> SimpleNamespace:
        return self._context

    def get_bind(self) -> SimpleNamespace:
        return self.bind

    def execute(self, statement: Any) -> None:
        self.statements.append(str(statement))


def _revision(fake: _FakeOp) -> ModuleType:
    spec = importlib.util.spec_from_file_location("status_desk_0001_under_test", REVISION_FILE)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    module.op = fake  # type: ignore[attr-defined]
    return module


@pytest.mark.parametrize("blank", ["", "   ", "\t"])
def test_blank_password_is_never_applied(blank: str, capsys: pytest.CaptureFixture[str]) -> None:
    fake = _FakeOp({"zogo_status_desk_password": blank})
    _revision(fake).upgrade()
    assert fake.bound == []
    assert not any("LOGIN PASSWORD" in s for s in fake.statements)
    assert "ZOGO_DB_PASSWORD_STATUS_DESK is not set" in capsys.readouterr().err


def test_missing_password_attribute_is_never_applied() -> None:
    fake = _FakeOp({})
    _revision(fake).upgrade()
    assert fake.bound == []
    assert not any("LOGIN PASSWORD" in s for s in fake.statements)


def test_non_blank_password_travels_only_as_a_bound_value_and_is_cleared(
    capsys: pytest.CaptureFixture[str],
) -> None:
    fake = _FakeOp({"zogo_status_desk_password": CANARY})
    _revision(fake).upgrade()
    assert CANARY not in "\n".join(fake.statements)
    assert [params.get("value") for _, params in fake.bound] == [CANARY, None]
    assert "'" in fake.bound[1][0]  # second call resets the setting to an empty literal
    assert all("set_config" in statement for statement, _ in fake.bound)
    assert sum("LOGIN PASSWORD" in s for s in fake.statements) == 1
    captured = capsys.readouterr()
    assert CANARY not in captured.out + captured.err


def test_offline_run_never_applies_a_password() -> None:
    fake = _FakeOp({"zogo_status_desk_password": CANARY}, as_sql=True)
    _revision(fake).upgrade()
    assert fake.bound == []
    assert not any("LOGIN PASSWORD" in s for s in fake.statements)


def test_downgrade_keeps_the_role_without_the_flag_and_drops_it_with() -> None:
    keep = _FakeOp({"zogo_drop_roles": False})
    _revision(keep).downgrade()
    assert not any("DROP ROLE" in s for s in keep.statements)
    drop = _FakeOp({"zogo_drop_roles": True})
    _revision(drop).downgrade()
    assert any(f"DROP ROLE IF EXISTS {ROLE}" in s for s in drop.statements)
