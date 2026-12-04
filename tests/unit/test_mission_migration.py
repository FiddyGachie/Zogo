"""Offline checks of the mission-engine revisions (no database, no .env).

The checks run ``alembic upgrade head --sql`` and ``alembic downgrade ... --sql`` with a dummy
URL and ``ZOGO_SKIP_DOTENV=1`` and assert statement ORDER and content in the generated SQL.
Behaviour on a real database is covered by tests/integration/test_mission_engine_db_integration.py.
"""

from __future__ import annotations

import importlib.util
import os
import re
import subprocess
import sys
from pathlib import Path
from types import ModuleType

import pytest
from platform_core.db.migrations_support import (
    ROLE_PASSWORD_VARIABLES,
    revoke_provider_access_sql,
)

ROOT = Path(__file__).resolve().parents[2]
VERSIONS = ROOT / "skeleton" / "migrations" / "versions"
DUMMY_URL = "postgresql://offline:offline@localhost:5432/offline"

CHAIN = [
    ("platform_0001", None),
    ("platform_0002", "platform_0001"),
    ("mission_engine_0001", "platform_0002"),
    ("mission_engine_0002", "mission_engine_0001"),
    ("cloud_security_0001", "mission_engine_0002"),
    ("home_safety_0001", "cloud_security_0001"),
    ("mission_engine_0003", "home_safety_0001"),
    ("mission_engine_0004", "mission_engine_0003"),
]

CLAIM = "platform.claim_dispatch(uuid,text,integer)"
DUE = "platform.due_missions(integer)"


def _alembic_sql(*args: str) -> str:
    env = dict(os.environ)
    env["ZOGO_SKIP_DOTENV"] = "1"
    env["ZOGO_ENV"] = "test"
    env["ZOGO_MIGRATION_DATABASE_URL"] = DUMMY_URL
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


def _segment(sql: str, start: str, end: str | None) -> str:
    begin = sql.index(start)
    stop = sql.index(end, begin) if end is not None else len(sql)
    return sql[begin:stop]


@pytest.fixture(scope="module")
def upgrade_sql() -> str:
    return _alembic_sql("upgrade", "head")


@pytest.fixture(scope="module")
def engine_upgrade(upgrade_sql: str) -> str:
    return _segment(
        upgrade_sql,
        "Running upgrade platform_0002 -> mission_engine_0001",
        "Running upgrade mission_engine_0001 -> mission_engine_0002",
    )


@pytest.fixture(scope="module")
def agent_run_upgrade(upgrade_sql: str) -> str:
    return _segment(
        upgrade_sql,
        "Running upgrade mission_engine_0001 -> mission_engine_0002",
        "Running upgrade mission_engine_0002 -> cloud_security_0001",
    )


@pytest.fixture(scope="module")
def engine_downgrade() -> str:
    return _alembic_sql("downgrade", "mission_engine_0001:platform_0002")


def _load(name: str) -> ModuleType:
    (path,) = VERSIONS.glob(f"{name}*.py")
    spec = importlib.util.spec_from_file_location(name, path)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def _before(text: str, first: str, second: str) -> None:
    a, b = text.find(first), text.find(second)
    assert a != -1, f"missing: {first}"
    assert b != -1, f"missing: {second}"
    assert a < b, f"expected {first!r} before {second!r}"


def test_revision_chain_is_unchanged_and_single_headed() -> None:
    for revision_id, parent in CHAIN:
        module = _load(revision_id)
        assert module.revision == revision_id
        assert module.down_revision == parent
    children = {parent for _, parent in CHAIN if parent}
    assert [r for r, _ in CHAIN if r not in children] == ["mission_engine_0004"]


def test_function_privileges_are_set_before_the_owner_changes(engine_upgrade: str) -> None:
    owner_claim = f"ALTER FUNCTION {CLAIM} OWNER TO zogo_dispatcher"
    owner_due = f"ALTER FUNCTION {DUE} OWNER TO zogo_dispatcher"
    for signature in (CLAIM, DUE):
        _before(engine_upgrade, f"REVOKE ALL ON FUNCTION {signature} FROM PUBLIC", owner_claim)
        _before(
            engine_upgrade, f"GRANT EXECUTE ON FUNCTION {signature} TO zogo_app_cloud", owner_claim
        )
        _before(
            engine_upgrade, f"GRANT EXECUTE ON FUNCTION {signature} TO zogo_app_home", owner_claim
        )
    first_owner_change = engine_upgrade.index("OWNER TO zogo_dispatcher")
    after = engine_upgrade[first_owner_change:]
    assert owner_claim in engine_upgrade and owner_due in engine_upgrade
    assert not re.search(r"\b(REVOKE|GRANT)\b[^;]*ON FUNCTION platform\.", after)
    # The two owner changes are the last statements that touch the functions.
    assert engine_upgrade.rindex("ALTER FUNCTION") > engine_upgrade.rindex("GRANT EXECUTE")


def test_provider_roles_are_revoked_in_zogo_schemas_before_the_grants(engine_upgrade: str) -> None:
    block_start = engine_upgrade.index("ARRAY['anon', 'authenticated', 'service_role']")
    block = engine_upgrade[block_start : engine_upgrade.index("$zogo$", block_start)]
    assert "IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = r)" in block
    assert "SCHEMA platform" in block
    assert "app_cloud" not in block and "app_home" not in block  # created by later revisions
    assert "public" not in block.lower().replace("pg_roles", "")
    assert "ALL FUNCTIONS IN SCHEMA" not in block
    _before(
        engine_upgrade,
        "ARRAY['anon', 'authenticated', 'service_role']",
        f"GRANT EXECUTE ON FUNCTION {CLAIM} TO zogo_app_cloud",
    )


def test_provider_object_revokes_are_per_object_and_owner_scoped(engine_upgrade: str) -> None:
    marker = "REVOKE ALL ON TABLE %s FROM %I"
    assert marker in engine_upgrade
    # Per-object revokes run before the app grants and before any owner change.
    _before(engine_upgrade, marker, f"GRANT EXECUTE ON FUNCTION {CLAIM} TO zogo_app_cloud")
    _before(engine_upgrade, marker, f"ALTER FUNCTION {CLAIM} OWNER TO zogo_dispatcher")
    assert "pg_get_userbyid(p.proowner)::text = current_user::text" in engine_upgrade
    assert "pg_get_userbyid(c.relowner)::text = current_user::text" in engine_upgrade
    assert "'memberships_for_subject'" not in engine_upgrade


def test_no_revision_after_platform_0001_uses_all_in_schema_privileges() -> None:
    pattern = re.compile(r"ON\s+ALL\s+(FUNCTIONS|TABLES|SEQUENCES)\s+IN\s+SCHEMA", re.IGNORECASE)
    later = [p for p in sorted(VERSIONS.glob("*.py")) if not p.name.startswith("platform_0001")]
    assert later, "no later revisions found"
    for path in later:
        assert not pattern.search(path.read_text("utf-8")), path.name
    assert not pattern.search(revoke_provider_access_sql("platform", tables=("t",)))


def test_later_revision_sql_never_uses_all_in_schema_privileges(upgrade_sql: str) -> None:
    pattern = re.compile(r"ON\s+ALL\s+(FUNCTIONS|TABLES|SEQUENCES)\s+IN\s+SCHEMA", re.IGNORECASE)
    start = upgrade_sql.index("Running upgrade platform_0001 -> platform_0002")
    assert not pattern.search(upgrade_sql[start:])


def test_per_object_revoke_helper_is_safe_and_scoped() -> None:
    sql = revoke_provider_access_sql("app_home", tables=("t_a",), functions=("f_a",))
    assert "ARRAY['t_a']" in sql and "ARRAY['f_a']" in sql
    assert "n.nspname = 'app_home'" in sql
    assert "REVOKE ALL ON FUNCTION %s FROM PUBLIC" in sql
    assert "IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = r)" in sql
    with pytest.raises(ValueError):
        revoke_provider_access_sql("platform", tables=("x'; DROP TABLE y; --",))
    with pytest.raises(ValueError):
        revoke_provider_access_sql("platform; DROP")


@pytest.mark.parametrize(
    ("revision_id", "needle"),
    [
        ("mission_engine_0002", "'tool_invocation'"),
        ("cloud_security_0001", "'trg_graph_edge_snapshot_fn'"),
        ("home_safety_0001", "'reject_non_simulated_incident'"),
    ],
)
def test_each_table_revision_revokes_provider_roles_on_its_own_objects(
    upgrade_sql: str, revision_id: str, needle: str
) -> None:
    parent = dict(CHAIN)[revision_id]
    start = upgrade_sql.index(f"Running upgrade {parent} -> {revision_id}")
    stop = upgrade_sql.find("Running upgrade", start + 10)
    segment = upgrade_sql[start : stop if stop != -1 else len(upgrade_sql)]
    assert needle in segment
    assert "REVOKE ALL ON TABLE %s FROM %I" in segment
    assert "memberships_for_subject" not in segment


def test_dispatcher_role_is_created_idempotently_and_fails_closed(engine_upgrade: str) -> None:
    for keyword in ("NOSUPERUSER", "NOREPLICATION", "NOBYPASSRLS"):
        assert keyword not in engine_upgrade
    _before(
        engine_upgrade,
        "zogo_role_attribute_forbidden: role % has SUPERUSER",
        "CREATE ROLE zogo_dispatcher",
    )
    _before(
        engine_upgrade,
        "SELECT * INTO rec FROM pg_roles WHERE rolname = 'zogo_dispatcher'",
        "CREATE ROLE zogo_dispatcher",
    )
    _before(engine_upgrade, "IF NOT FOUND THEN\n    CREATE ROLE zogo_dispatcher", "ELSE")
    assert engine_upgrade.count("CREATE ROLE zogo_dispatcher") == 1
    assert "rec.rolsuper OR rec.rolreplication OR rec.rolbypassrls" in engine_upgrade
    assert "ALTER ROLE zogo_dispatcher %s" in engine_upgrade


def test_catalog_values_are_never_concatenated_without_a_cast(engine_upgrade: str) -> None:
    assert " || " not in engine_upgrade
    for match in re.finditer(
        r"RAISE EXCEPTION\s+'[^']*'(?:\s+'[^']*')*,([^;]*?)USING", engine_upgrade
    ):
        for argument in match.group(1).split(","):
            argument = argument.strip()
            if argument:
                assert argument.endswith("::text"), argument


def test_claim_dispatch_uses_skip_locked_and_the_dispatcher_is_least_privileged(
    engine_upgrade: str,
) -> None:
    claim = _segment(
        engine_upgrade,
        "CREATE OR REPLACE FUNCTION platform.claim_dispatch",
        "CREATE OR REPLACE FUNCTION platform.due_missions",
    )
    assert "FOR UPDATE SKIP LOCKED" in claim
    assert "SECURITY DEFINER" in claim and "SET search_path = platform, pg_temp" in claim
    assert "lease_epoch = d.lease_epoch + 1" in claim
    assert "c.lease_expires_at <= now()" in claim
    assert (
        "GRANT SELECT (dispatch_id, mission_id, app_id, lease_epoch, lease_expires_at, "
        in engine_upgrade
    )
    assert "tenant_id" not in re.search(
        r"GRANT SELECT \(([^)]*)\) ON platform.mission_dispatch TO zogo_dispatcher", engine_upgrade
    ).group(1)  # type: ignore[union-attr]
    assert "GRANT UPDATE (lease_owner, lease_epoch, lease_expires_at, attempts)" in engine_upgrade
    grants = re.findall(r"GRANT [^;]*TO zogo_dispatcher", engine_upgrade)
    assert not any("INSERT" in g or "DELETE" in g or "TRUNCATE" in g for g in grants)
    assert not any(" ON platform.mission " in g for g in grants)


def test_triggers_exist_including_version_bump_and_truncate(engine_upgrade: str) -> None:
    assert "CREATE TRIGGER trg_version_bump BEFORE UPDATE ON platform.mission" in engine_upgrade
    for table in ("mission_event", "audit_event"):
        assert f"BEFORE UPDATE OR DELETE ON platform.{table} FOR EACH ROW" in engine_upgrade
        assert f"BEFORE TRUNCATE ON platform.{table} FOR EACH STATEMENT" in engine_upgrade
    for name in (
        "trg_mission_succeeded_guard",
        "trg_mission_terminal_final",
        "trg_approval_immutable",
    ):
        assert f"CREATE TRIGGER {name}" in engine_upgrade
    assert "NEW.version IS DISTINCT FROM OLD.version + 1" in engine_upgrade
    _before(
        engine_upgrade,
        "CREATE FUNCTION platform.trg_event_append_only"
        if "CREATE FUNCTION platform.trg_event_append_only" in engine_upgrade
        else "CREATE OR REPLACE FUNCTION platform.trg_event_append_only",
        "CREATE TRIGGER trg_event_append_only BEFORE UPDATE OR DELETE",
    )


def test_application_grants_are_minimal(engine_upgrade: str) -> None:
    grants = re.findall(r"GRANT ([A-Z, ]+) ON platform\.(\w+) TO (zogo_app_\w+)", engine_upgrade)
    by_table: dict[str, set[str]] = {}
    for privileges, table, _role in grants:
        by_table.setdefault(table, set()).add(privileges.strip())
    assert by_table["mission_event"] == {"SELECT, INSERT"}
    assert by_table["evidence_item"] == {"SELECT, INSERT"}
    assert by_table["policy_rule"] == {"SELECT"}
    assert by_table["mission"] == {"SELECT, INSERT, UPDATE"}
    for privileges in (p for ps in by_table.values() for p in ps):
        assert "DELETE" not in privileges and "TRUNCATE" not in privileges
    assert by_table["audit_event"] == {"SELECT, INSERT"}
    assert "CREATE POLICY audit_event_app_scope ON platform.audit_event AS RESTRICTIVE" in (
        engine_upgrade
    )


def test_downgrade_switches_to_the_owner_before_dropping_functions(engine_downgrade: str) -> None:
    _before(engine_downgrade, "SET LOCAL ROLE %I", "DROP FUNCTION %s")
    _before(
        engine_downgrade,
        "DROP FUNCTION %s",
        "DROP FUNCTION IF EXISTS platform.trg_event_append_only()",
    )
    _before(engine_downgrade, "RESET ROLE", "DROP TABLE IF EXISTS platform.mission CASCADE")
    for table in ("mission_event", "audit_event"):
        _before(
            engine_downgrade,
            f"DROP TRIGGER IF EXISTS trg_event_append_only ON platform.{table}",
            "DROP FUNCTION IF EXISTS platform.trg_event_append_only()",
        )
    assert "DROP ROLE" not in engine_downgrade  # only with ZOGO_MIGRATION_DROP_ROLES=1


def test_agent_run_revision_orders_revoke_before_grant_and_adds_the_guard(
    agent_run_upgrade: str,
) -> None:
    _before(
        agent_run_upgrade,
        "REVOKE ALL ON platform.agent_run FROM zogo_app_cloud",
        "GRANT SELECT, INSERT ON platform.agent_run TO zogo_app_cloud",
    )
    _before(
        agent_run_upgrade,
        "GRANT SELECT, INSERT ON platform.agent_run TO zogo_app_cloud",
        "GRANT UPDATE (ended_at, outcome, tokens_in, tokens_out, usage, error_code)",
    )
    assert "CREATE TRIGGER trg_agent_run_update_once BEFORE UPDATE" in agent_run_upgrade
    assert "agent_run_agent_id_format" in agent_run_upgrade
