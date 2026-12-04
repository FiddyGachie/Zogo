"""Offline checks of revision ``mission_engine_0003`` (no database, no .env).

The revision sits at the head after ``home_safety_0001`` so no applied revision is rewritten. It
makes ``platform.claim_dispatch`` and ``platform.due_missions`` return ``tenant_id`` and lets the
application roles execute ``platform.memberships_for_subject``. Behaviour on a real database is in
tests/integration/test_mission_worker_entrypoint_integration.py.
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
START = "Running upgrade home_safety_0001 -> mission_engine_0003"
CLAIM = "platform.claim_dispatch(uuid,text,integer)"
DUE = "platform.due_missions(integer)"
MEMBERSHIPS = "platform.memberships_for_subject(text, text)"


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
    return full[full.index(START) :]


@pytest.fixture(scope="module")
def downgrade_sql() -> str:
    return _alembic_sql("downgrade", "mission_engine_0003:home_safety_0001")


def _before(text: str, first: str, second: str) -> None:
    a, b = text.find(first), text.find(second)
    assert a != -1, f"missing: {first}"
    assert b != -1, f"missing: {second}"
    assert a < b, f"expected {first!r} before {second!r}"


def _function(sql: str, name: str) -> str:
    match = re.search(
        rf"CREATE OR REPLACE FUNCTION platform\.{name}.*?\$function\$;", sql, re.DOTALL
    )
    assert match is not None, name
    return match.group(0)


def test_revision_follows_home_safety_and_the_chain_has_one_head() -> None:
    from alembic.config import Config
    from alembic.script import ScriptDirectory

    config = Config(str(ROOT / "alembic.ini"))
    config.set_main_option("script_location", str(ROOT / "skeleton" / "migrations"))
    script = ScriptDirectory.from_config(config)
    assert len(script.get_heads()) == 1
    assert "mission_engine_0004" in [r.revision for r in script.walk_revisions()]
    revision = script.get_revision("mission_engine_0003")
    assert revision is not None and revision.down_revision == "home_safety_0001"


def test_functions_return_the_tenant_and_stay_definer_functions_scoped_to_the_app(sql: str) -> None:
    claim = _function(sql, "claim_dispatch")
    due = _function(sql, "due_missions")
    assert "tenant_id uuid" in claim and "d.tenant_id" in claim
    assert "tenant_id uuid" in due and "d.tenant_id" in due
    for body in (claim, due):
        assert "SECURITY DEFINER" in body
        assert "NULLIF(current_setting('zogo.app_id', true), '')" in body
        assert "zogo.tenant_id" not in body


def test_dispatcher_gets_select_on_tenant_id_only_as_a_new_column(sql: str) -> None:
    grants = re.findall(r"GRANT SELECT \(([^)]*)\) ON platform\.mission_dispatch", sql)
    assert grants == ["tenant_id"]


def test_old_functions_are_dropped_as_their_owner_before_the_new_ones_are_created(
    sql: str,
) -> None:
    _before(sql, "pg_has_role(current_user, 'zogo_dispatcher'", f"to_regprocedure('{CLAIM}')")
    _before(sql, f"DROP FUNCTION {CLAIM}", "CREATE OR REPLACE FUNCTION platform.claim_dispatch")
    _before(sql, f"DROP FUNCTION {DUE}", "CREATE OR REPLACE FUNCTION platform.due_missions")
    assert "EXECUTE format('SET LOCAL ROLE %I', owner_name)" in sql


@pytest.mark.parametrize("signature", [CLAIM, DUE])
def test_function_privileges_are_set_before_the_owner_changes(sql: str, signature: str) -> None:
    owner = f"ALTER FUNCTION {signature} OWNER TO zogo_dispatcher"
    _before(sql, f"REVOKE ALL ON FUNCTION {signature} FROM PUBLIC", owner)
    _before(sql, f"REVOKE ALL ON FUNCTION {signature} FROM %I", owner)
    for role in ("zogo_app_cloud", "zogo_app_home"):
        _before(sql, f"GRANT EXECUTE ON FUNCTION {signature} TO {role}", owner)
    _before(sql, "GRANT CREATE ON SCHEMA platform TO zogo_dispatcher", owner)
    _before(sql, owner, "REVOKE CREATE ON SCHEMA platform FROM zogo_dispatcher")


def test_memberships_grant_runs_as_the_owner_to_every_convention_role(sql: str) -> None:
    grant = sql[sql.index("zogo_identity_lookup") :]
    assert f"GRANT EXECUTE ON FUNCTION {MEMBERSHIPS} TO %I" in grant
    assert "LIKE 'zogo\\_app\\_%'" in grant
    assert "'zogo_app_cloud', 'zogo_app_home'" in grant
    _before(grant, "SET LOCAL ROLE %I", f"GRANT EXECUTE ON FUNCTION {MEMBERSHIPS}")
    _before(grant, f"GRANT EXECUTE ON FUNCTION {MEMBERSHIPS}", "RESET ROLE")
    assert "ALTER FUNCTION platform.memberships_for_subject" not in sql  # owner is unchanged


def test_catalog_values_are_cast_to_text_and_settings_are_empty_string_safe(sql: str) -> None:
    assert "pg_get_userbyid(p.proowner)::text" in sql
    assert "rolname::text" in sql
    assert "current_user::text" in sql
    assert "current_setting('zogo.app_id', true)" not in sql.replace(
        "NULLIF(current_setting('zogo.app_id', true), '')", ""
    )


def test_upgrade_is_idempotent_in_its_guards(sql: str) -> None:
    assert "IF owner_name IS NOT NULL THEN" in sql  # a missing function is skipped, not an error
    assert "IF NOT can_set THEN" in sql  # role membership is granted only when missing
    assert "CREATE OR REPLACE FUNCTION" in sql


def test_downgrade_restores_the_old_return_types_and_revokes_the_new_grants(
    downgrade_sql: str,
) -> None:
    assert "RETURNS TABLE(dispatch_id uuid, mission_id uuid, lease_epoch integer)" in downgrade_sql
    assert "RETURNS TABLE(dispatch_id uuid, mission_id uuid)" in downgrade_sql
    assert f"REVOKE EXECUTE ON FUNCTION {MEMBERSHIPS} FROM %I" in downgrade_sql
    assert "REVOKE SELECT (tenant_id) ON platform.mission_dispatch FROM zogo_dispatcher" in (
        downgrade_sql
    )
    _before(downgrade_sql, f"DROP FUNCTION {CLAIM}", "CREATE OR REPLACE FUNCTION platform.claim")
