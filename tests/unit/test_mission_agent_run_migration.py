"""Offline checks of revision ``mission_engine_0002`` on ``alembic upgrade head --sql``.

No database and no .env: a dummy URL and ``ZOGO_SKIP_DOTENV=1``. They add to the statement-order
checks in test_mission_migration.py and assert the agent_run columns, the update-once trigger,
the column-level UPDATE grant, the ``tool_invocation`` columns and the empty-string-safe RLS
policy. Behaviour on a real database is in
tests/integration/test_mission_engine_agent_run_integration.py.
"""

from __future__ import annotations

import os
import re
import subprocess
import sys
from pathlib import Path

import pytest
from platform_core.db.migrations_support import ROLE_PASSWORD_VARIABLES

ROOT = Path(__file__).resolve().parents[2]
DUMMY_URL = "postgresql://offline:offline@localhost:5432/offline"
START = "Running upgrade mission_engine_0001 -> mission_engine_0002"
END = "Running upgrade mission_engine_0002 -> cloud_security_0001"
UPDATE_COLUMNS = "ended_at, outcome, tokens_in, tokens_out, usage, error_code"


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


@pytest.fixture(scope="module")
def sql() -> str:
    full = _alembic_sql("upgrade", "head")
    begin = full.index(START)
    return full[begin : full.index(END, begin)]


@pytest.fixture(scope="module")
def downgrade_sql() -> str:
    return _alembic_sql("downgrade", "mission_engine_0002:mission_engine_0001")


def _table(sql: str, name: str) -> str:
    match = re.search(rf"CREATE TABLE platform\.{name} \((.*?)\n\)", sql, re.DOTALL)
    assert match is not None, f"CREATE TABLE platform.{name} not found"
    return match.group(1)


def _before(text: str, first: str, second: str) -> None:
    a, b = text.find(first), text.find(second)
    assert a != -1, f"missing: {first}"
    assert b != -1, f"missing: {second}"
    assert a < b, f"expected {first!r} before {second!r}"


def test_agent_run_has_the_identity_parent_and_usage_columns(sql: str) -> None:
    body = _table(sql, "agent_run")
    for column in (
        r"agent_run_id UUID NOT NULL",
        r"mission_id UUID NOT NULL",
        r"tenant_id UUID NOT NULL",
        r"app_id TEXT NOT NULL",
        r"agent_id TEXT NOT NULL",
        r"parent_run_id UUID",
        r"usage JSON",
        r"error_code TEXT",
        r"ended_at TIMESTAMP WITH TIME ZONE",
        r"outcome TEXT",
        r"tokens_in INTEGER",
        r"tokens_out INTEGER",
    ):
        assert re.search(rf"^\s*{column}\b", body, re.MULTILINE), column
    assert "CONSTRAINT agent_run_agent_id_format CHECK (agent_id ~ " in body
    assert "^[a-zA-Z0-9_-]{1,64}$" in body


def test_parent_and_mission_keys_are_composite_and_backed_by_unique_keys(sql: str) -> None:
    body = _table(sql, "agent_run")
    assert (
        "CONSTRAINT agent_run_parent_scope FOREIGN KEY(parent_run_id, tenant_id, app_id, "
        "mission_id) REFERENCES platform.agent_run (agent_run_id, tenant_id, app_id, mission_id)"
        in body
    )
    assert (
        "CONSTRAINT agent_run_scope_unique UNIQUE (agent_run_id, tenant_id, app_id, mission_id)"
        in (body)
    )
    # The mission key that the composite foreign keys reference exists before any table uses it.
    _before(sql, "mission_scope_unique UNIQUE (mission_id, tenant_id, app_id)", "CREATE TABLE")
    assert "IF NOT EXISTS" in sql[: sql.index("CREATE TABLE")]


def test_update_once_trigger_function_precedes_the_trigger_and_blocks_a_second_end(
    sql: str,
) -> None:
    function = sql[sql.index("CREATE OR REPLACE FUNCTION platform.trg_agent_run_update_once") :]
    function = function[: function.index("$function$", function.index("$function$") + 1)]
    assert "IF OLD.ended_at IS NOT NULL THEN" in function
    assert "agent run can end only once" in function
    assert "IF NEW.ended_at IS NULL THEN" in function
    assert "RETURN NEW" in function
    _before(
        sql,
        "CREATE OR REPLACE FUNCTION platform.trg_agent_run_update_once",
        "CREATE TRIGGER trg_agent_run_update_once BEFORE UPDATE ON platform.agent_run "
        "FOR EACH ROW EXECUTE FUNCTION platform.trg_agent_run_update_once()",
    )


def test_update_grant_is_column_level_for_both_app_roles_and_nothing_wider(sql: str) -> None:
    for role in ("zogo_app_cloud", "zogo_app_home"):
        assert f"GRANT UPDATE ({UPDATE_COLUMNS}) ON platform.agent_run TO {role}" in sql
        assert f"GRANT SELECT, INSERT ON platform.agent_run TO {role}" in sql
    table_level = re.findall(r"GRANT [^;(]*ON platform\.agent_run TO \w+", sql)
    for grant in table_level:
        assert "UPDATE" not in grant and "DELETE" not in grant and "TRUNCATE" not in grant, grant
    column_grants = re.findall(r"GRANT UPDATE \(([^)]*)\) ON platform\.agent_run", sql)
    assert len(column_grants) == 2
    for columns in column_grants:
        assert {c.strip() for c in columns.split(",")} == set(UPDATE_COLUMNS.split(", "))
    assert "TO PUBLIC" not in sql


def test_tool_invocation_has_agent_run_id_and_error_code_with_a_scoped_key(sql: str) -> None:
    body = _table(sql, "tool_invocation")
    assert re.search(r"^\s*agent_run_id UUID,", body, re.MULTILINE)  # nullable
    assert re.search(r"^\s*error_code TEXT", body, re.MULTILINE)
    assert (
        "CONSTRAINT tool_invocation_agent_run_scope FOREIGN KEY(agent_run_id, tenant_id, "
        "app_id, mission_id) REFERENCES platform.agent_run (agent_run_id, tenant_id, app_id, "
        "mission_id)" in body
    )
    for role in ("zogo_app_cloud", "zogo_app_home"):
        assert f"GRANT SELECT, INSERT ON platform.tool_invocation TO {role}" in sql
    assert not re.search(r"GRANT [^;]*(UPDATE|DELETE)[^;]*ON platform\.tool_invocation", sql)


def test_rls_is_forced_and_the_policy_is_safe_for_an_empty_setting(sql: str) -> None:
    for table in ("agent_run", "tool_invocation"):
        assert f"ALTER TABLE platform.{table} ENABLE ROW LEVEL SECURITY" in sql
        assert f"ALTER TABLE platform.{table} FORCE ROW LEVEL SECURITY" in sql
        assert f"CREATE POLICY tenant_app_isolation ON platform.{table}" in sql
    assert "NULLIF(current_setting('zogo.tenant_id', true), '')::uuid" in sql
    assert "NULLIF(current_setting('zogo.app_id', true), '')" in sql
    for match in re.finditer(r"current_setting\('zogo\.[a-z_]+', true\)", sql):
        assert sql[max(0, match.start() - 7) : match.start()] == "NULLIF(", match.group(0)


def test_revision_creates_no_roles_and_changes_no_owner(sql: str) -> None:
    for forbidden in ("CREATE ROLE", "ALTER ROLE", "NOSUPERUSER", "OWNER TO", "SECURITY DEFINER"):
        assert forbidden not in sql, forbidden


def test_downgrade_drops_the_trigger_before_the_function_and_the_tables(
    downgrade_sql: str,
) -> None:
    _before(
        downgrade_sql,
        "DROP TRIGGER IF EXISTS trg_agent_run_update_once ON platform.agent_run",
        "DROP FUNCTION IF EXISTS platform.trg_agent_run_update_once()",
    )
    _before(
        downgrade_sql,
        "DROP TABLE IF EXISTS platform.tool_invocation",
        "DROP TABLE IF EXISTS platform.agent_run",
    )
    _before(
        downgrade_sql,
        "DROP TABLE IF EXISTS platform.agent_run",
        "DROP CONSTRAINT IF EXISTS mission_scope_unique",
    )
