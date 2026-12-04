"""Offline checks of the initial migration (task 4.2). No database connection is made."""

from __future__ import annotations

import importlib.util
import io
import re
from pathlib import Path

import pytest
from alembic import command
from alembic.config import Config
from alembic.script import ScriptDirectory
from platform_core.db.migrations_support import (
    ROLE_PASSWORD_VARIABLES,
    derive_role_url,
    drop_roles_requested,
    read_role_passwords,
)

ROOT = Path(__file__).resolve().parents[2]
CANARY = "CANARY-PW-Zq81!x"
TABLES = ("tenant", "membership", "app_installation", "audit_event")


@pytest.fixture
def offline_env(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("ZOGO_SKIP_DOTENV", "1")
    monkeypatch.setenv("ZOGO_MIGRATION_DATABASE_URL", "postgresql://u:p@localhost:5432/dummy")
    for variable in ROLE_PASSWORD_VARIABLES.values():
        monkeypatch.setenv(variable, CANARY)


def _config() -> Config:
    cfg = Config(str(ROOT / "alembic.ini"))
    cfg.set_main_option("script_location", str(ROOT / "skeleton" / "migrations"))
    return cfg


def _sql(direction: str) -> str:
    cfg = _config()
    buffer = io.StringIO()
    cfg.output_buffer = buffer
    if direction == "up":
        command.upgrade(cfg, "head", sql=True)
    else:
        command.downgrade(cfg, "platform_0001:base", sql=True)
    return buffer.getvalue()


def test_single_head() -> None:
    script = ScriptDirectory.from_config(_config())
    heads = script.get_heads()
    assert len(heads) == 1
    chain = [r.revision for r in script.walk_revisions()]
    assert chain.index("mission_engine_0004") > chain.index(heads[0])
    assert chain[-1] == "platform_0001"


def test_upgrade_sql_has_no_password_and_no_url(offline_env: None) -> None:
    sql = _sql("up")
    assert CANARY not in sql
    assert "localhost" not in sql
    assert not re.search(r"PASSWORD\s+'", sql, re.IGNORECASE)


def test_migration_files_contain_no_password_literal() -> None:
    revision = ROOT / "skeleton" / "migrations" / "versions" / "platform_0001_initial.py"
    source = revision.read_text("utf-8")
    assert not re.search(r"PASSWORD\s+'", source, re.IGNORECASE)
    assert "ALTER ROLE" not in source.replace("ALTER ROLE %I %s", "")


def _load_migration() -> object:
    spec = importlib.util.spec_from_file_location(
        "platform_0001_initial_under_test",
        ROOT / "skeleton" / "migrations" / "versions" / "platform_0001_initial.py",
    )
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def test_existing_role_alter_is_conditional_per_attribute() -> None:
    sql = str(_load_migration()._CREATE_ROLES)  # type: ignore[attr-defined]
    alter = sql[sql.index("ELSE") :]
    # Existing-role path never names NOSUPERUSER/NOREPLICATION/NOBYPASSRLS in a fixed ALTER.
    assert "ALTER ROLE %I NOSUPERUSER" not in alter
    assert "ALTER ROLE %I %s" in alter
    assert "WHERE v" in alter
    for column in ("rolsuper", "rolbypassrls", "rolreplication", "rolcreatedb", "rolcreaterole"):
        assert f"rec.{column}" in alter
    assert "WHEN insufficient_privilege" in alter
    assert "cannot remove it" in alter
    assert "USING ERRCODE = 'insufficient_privilege'" in alter


def test_new_role_create_still_uses_restrictive_attributes() -> None:
    sql = str(_load_migration()._CREATE_ROLES)  # type: ignore[attr-defined]
    create = sql[sql.index("CREATE ROLE") : sql.index("ELSE")]
    assert "NOLOGIN NOSUPERUSER NOBYPASSRLS NOCREATEDB NOCREATEROLE" in create
    assert "NOINHERIT NOREPLICATION" in create


def test_membership_grant_is_guarded_and_fails_clearly() -> None:
    sql = str(_load_migration()._GRANT_SET)  # type: ignore[attr-defined]
    assert "IF NOT can_set THEN" in sql
    assert "WITH INHERIT FALSE, SET TRUE" in sql
    assert "cannot be granted membership" in sql


def test_upgrade_sql_creates_schemas_roles_and_forced_rls(offline_env: None) -> None:
    sql = _sql("up")
    for schema in ("platform", "app_cloud", "app_home"):
        assert f"CREATE SCHEMA {schema};" in sql
    for role in ("zogo_platform", "zogo_app_cloud", "zogo_app_home", "zogo_identity_lookup"):
        assert f"'{role}'" in sql
    assert "NOSUPERUSER NOBYPASSRLS NOCREATEDB NOCREATEROLE" in sql
    assert "NOINHERIT" in sql
    for table in TABLES:
        assert f"ALTER TABLE platform.{table} ENABLE ROW LEVEL SECURITY" in sql
        assert f"ALTER TABLE platform.{table} FORCE ROW LEVEL SECURITY" in sql
        assert re.search(rf"CREATE POLICY tenant_isolation ON platform\.{table}\b", sql)
    assert "is_demo boolean NOT NULL DEFAULT false" in sql
    assert "UNIQUE (tenant_id, issuer, subject)" in sql


def test_identity_lookup_is_narrow(offline_env: None) -> None:
    sql = _sql("up")
    assert "SECURITY DEFINER SET search_path = platform, pg_temp" in sql
    assert "GRANT SELECT (tenant_id, issuer, subject, role) ON platform.membership" in sql
    assert "GRANT SELECT (id, name) ON platform.tenant TO zogo_identity_lookup" in sql
    assert "memberships_for_subject(text, text) FROM PUBLIC" in sql
    assert "memberships_for_subject(text, text) TO zogo_platform;" in sql
    assert "OWNER TO zogo_identity_lookup" in sql


def test_provider_revokes_run_before_function_owner_change(offline_env: None) -> None:
    sql = _sql("up")
    owner = sql.index("ALTER FUNCTION platform.memberships_for_subject(text, text) OWNER TO")
    assert sql.index("REVOKE ALL ON ALL FUNCTIONS IN SCHEMA platform, app_cloud, app_home") < owner
    assert sql.index("memberships_for_subject(text, text) FROM PUBLIC") < owner
    assert "'anon', 'authenticated', 'service_role'" in sql
    assert sql.count("OWNER TO zogo_identity_lookup") == 1
    # Schema-scoped default-privilege revokes only; never public or provider schemas.
    assert "IN SCHEMA platform, app_cloud, app_home REVOKE ALL ON TABLES" in sql
    assert not re.search(r"DEFAULT PRIVILEGES[^;]*IN SCHEMA\s+(public|auth|storage)\b", sql)


def test_downgrade_drops_function_as_its_owner(offline_env: None) -> None:
    sql = _sql("down")
    set_role = sql.index("SET LOCAL ROLE %I")
    drop = sql.index("DROP FUNCTION platform.memberships_for_subject(text, text)")
    assert set_role < drop < sql.index("RESET ROLE")
    assert drop < sql.index("DROP SCHEMA IF EXISTS platform")


def test_audit_event_is_append_only(offline_env: None) -> None:
    sql = _sql("up")
    assert "GRANT SELECT, INSERT ON platform.audit_event TO zogo_platform" in sql
    grants = [line for line in sql.splitlines() if "audit_event" in line and "GRANT" in line]
    assert all("UPDATE" not in line and "DELETE" not in line for line in grants)


def test_no_session_level_set_and_no_public_schema_changes(offline_env: None) -> None:
    sql = _sql("up")
    assert not re.search(r"\bpublic\.", sql)
    assert not re.search(r"SCHEMA\s+public\b", sql)
    for forbidden in ("auth", "storage", "realtime", "vault", "extensions", "graphql"):
        assert not re.search(rf"\b{forbidden}\.", sql)


def test_downgrade_does_not_touch_roles_by_default(offline_env: None) -> None:
    sql = _sql("down")
    assert "DROP ROLE" not in sql
    assert "ALTER ROLE" not in sql
    assert "DROP SCHEMA IF EXISTS platform" in sql
    assert CANARY not in sql


def test_drop_roles_is_opt_in() -> None:
    assert drop_roles_requested({"ZOGO_MIGRATION_DROP_ROLES": "1"})
    assert not drop_roles_requested({"ZOGO_MIGRATION_DROP_ROLES": "true"})
    assert not drop_roles_requested({})


def test_read_role_passwords_ignores_blank() -> None:
    env = {"ZOGO_DB_PASSWORD_PLATFORM": "a", "ZOGO_DB_PASSWORD_CLOUD": "  "}
    assert read_role_passwords(env) == {"zogo_platform": "a"}


@pytest.mark.parametrize(
    ("url", "expected_user"),
    [
        (
            "postgresql://postgres.abcref:pw@aws-0.pooler.example:5432/postgres",
            "zogo_platform.abcref",
        ),
        ("postgresql://zogo_migrator:pw@localhost:5432/zogo", "zogo_platform"),
    ],
)
def test_derive_role_url(url: str, expected_user: str) -> None:
    derived = derive_role_url(url, "zogo_platform")
    assert f"//{expected_user}:<password>@" in derived.replace("%3Cpassword%3E", "<password>")
    assert "pw" not in derived.split("@")[0].split(":")[-1]
