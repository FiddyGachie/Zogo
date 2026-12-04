"""Offline checks of revisions ``home_safety_0001`` and ``home_safety_0002`` on
``alembic upgrade head --sql``.

No database and no .env: a dummy URL and ``ZOGO_SKIP_DOTENV=1``. The first regression guarded here
is statement order: a constraint trigger or function body referenced ``app_home.home_incident``
before the table was created, which failed on a real database with ``UndefinedTable``.

``home_safety_0001`` creates the tables, keys, CHECKs, triggers and indexes.
``home_safety_0002`` adds RLS, grants, the ``current_app`` helper and the app-seed hook.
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
START = "Running upgrade cloud_security_0001 -> home_safety_0001"
END = "Running upgrade home_safety_0001 -> mission_engine_0003"
START_RLS = "Running upgrade mission_engine_0004 -> home_safety_0002"

HOME_TABLES = (
    "home_household",
    "home_zone",
    "home_device",
    "home_sensor",
    "home_device_capability",
    "home_contact",
    "home_reading",
    "home_sensor_state",
    "home_rule_state",
    "home_incident",
    "home_incident_signal",
    "home_simulation",
    "home_sim_device_state",
    "home_sim_receipt",
    "home_containment",
    "home_rate_window",
)
SIMULATED_TABLES = (
    "home_device",
    "home_sensor",
    "home_reading",
    "home_incident",
    "home_incident_signal",
    "home_simulation",
    "home_sim_device_state",
    "home_sim_receipt",
    "home_containment",
)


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
    return _alembic_sql("downgrade", "home_safety_0001:cloud_security_0001")


@pytest.fixture(scope="module")
def rls_sql() -> str:
    """The SQL emitted by ``home_safety_0002`` only."""
    full = _alembic_sql("upgrade", "head")
    begin = full.index(START_RLS)
    return full[begin:]


def _table(sql: str, name: str) -> str:
    match = re.search(rf"CREATE TABLE app_home\.{name} \((.*?)\n\s*\);", sql, re.DOTALL)
    assert match is not None, f"CREATE TABLE app_home.{name} not found"
    return match.group(1)


def test_all_sixteen_tables_are_created_once(sql: str) -> None:
    created = re.findall(r"CREATE TABLE app_home\.(\w+)", sql)
    assert sorted(created) == sorted(HOME_TABLES)
    assert len(created) == 16


def test_every_app_home_table_reference_follows_its_create_table(sql: str) -> None:
    """The regression: nothing may mention a table before the statement that creates it."""
    for name in HOME_TABLES:
        created_at = sql.index(f"CREATE TABLE app_home.{name} (")
        for match in re.finditer(rf"app_home\.{name}\b", sql):
            assert match.start() >= created_at, f"app_home.{name} used before it is created"


def test_functions_and_triggers_follow_their_tables_and_functions(sql: str) -> None:
    incident = sql.index("CREATE TABLE app_home.home_incident (")
    signal = sql.index("CREATE TABLE app_home.home_incident_signal (")
    function = sql.index("CREATE OR REPLACE FUNCTION app_home.require_incident_signal()")
    assert function > max(incident, signal)
    for trigger, table in (
        ("home_incident_requires_signal", "home_incident"),
        ("home_signal_requires_incident_signal", "home_incident_signal"),
    ):
        at = sql.index(f"CREATE CONSTRAINT TRIGGER {trigger}")
        assert at > function
        assert f"ON app_home.{table}\n" in sql[at : at + 300]
    guard = sql.index("CREATE TRIGGER home_incident_simulated_guard")
    assert guard > sql.index("CREATE OR REPLACE FUNCTION app_home.reject_non_simulated_incident")
    assert guard > incident


def test_every_index_follows_its_table(sql: str) -> None:
    for match in re.finditer(r"CREATE (?:UNIQUE )?INDEX (\w+)\s+ON app_home\.(\w+)", sql):
        table_at = sql.index(f"CREATE TABLE app_home.{match.group(2)} (")
        assert match.start() > table_at, match.group(1)


def test_rls_enable_precedes_policy_in_0002(rls_sql: str) -> None:
    """home_safety_0002: ENABLE ROW LEVEL SECURITY must appear before the CREATE POLICY."""
    for name in HOME_TABLES:
        enable = rls_sql.index(f"ALTER TABLE app_home.{name} ENABLE ROW LEVEL SECURITY")
        policy = rls_sql.index(f"CREATE POLICY tenant_app_isolation ON app_home.{name}")
        assert enable < policy, f"{name}: ENABLE must precede CREATE POLICY"


def test_cross_schema_parent_key_exists_before_the_foreign_key(sql: str) -> None:
    key = sql.index("CREATE UNIQUE INDEX mission_tenant_app_scope_key")
    assert key < sql.index("REFERENCES platform.mission (tenant_id, app_id, mission_id)")


def test_tenant_app_columns_and_app_check_on_every_table(sql: str) -> None:
    for name in HOME_TABLES:
        body = _table(sql, name)
        assert "tenant_id uuid NOT NULL" in body, name
        assert "app_id text NOT NULL CHECK (app_id = 'home')" in body, name


def test_simulated_is_not_null_without_default(sql: str) -> None:
    for name in SIMULATED_TABLES:
        body = _table(sql, name)
        line = next(x for x in body.splitlines() if x.strip().startswith("simulated boolean"))
        assert "NOT NULL" in line, name
        assert "DEFAULT" not in line.upper(), name
    for name in HOME_TABLES:
        if name not in SIMULATED_TABLES:
            assert "simulated boolean" not in _table(sql, name).replace("last_simulated", "")


def test_reading_constraints(sql: str) -> None:
    body = _table(sql, "home_reading")
    assert "PRIMARY KEY (tenant_id, app_id, event_id)" in body
    assert "CHECK ((source = 'simulator') = simulated)" in body
    assert "source text NOT NULL CHECK (source IN ('simulator','device_adapter'))" in body


def test_composite_parent_keys(sql: str) -> None:
    zone = _table(sql, "home_zone")
    assert "REFERENCES app_home.home_household (tenant_id, app_id, household_id)" in zone
    incident = _table(sql, "home_incident")
    assert "REFERENCES app_home.home_zone (tenant_id, app_id, household_id, zone_id)" in incident
    signal = _table(sql, "home_incident_signal")
    assert "REFERENCES app_home.home_incident (tenant_id, app_id, incident_id)" in signal
    assert "REFERENCES app_home.home_reading (tenant_id, app_id, sensor_id, event_id)" in signal
    receipt = _table(sql, "home_sim_receipt")
    assert "PRIMARY KEY (tenant_id, app_id, idempotency_key)" in receipt


def test_partial_unique_indexes_and_query_indexes(sql: str) -> None:
    assert re.search(
        r"CREATE UNIQUE INDEX home_incident_one_active_idx\s+ON app_home\.home_incident "
        r"\(tenant_id, app_id, household_id, zone_id, hazard_type\)\s+"
        r"WHERE status IN \('open','acknowledged'\)",
        sql,
    )
    assert re.search(
        r"CREATE UNIQUE INDEX home_simulation_one_running_idx\s+ON app_home\.home_simulation "
        r"\(tenant_id, app_id, household_id\)\s+WHERE status = 'running'",
        sql,
    )
    for name in (
        "home_reading_sensor_effective_idx",
        "home_incident_household_opened_idx",
        "home_incident_signal_incident_idx",
        "home_containment_incident_idx",
    ):
        assert f"CREATE INDEX {name}" in sql


def test_signal_constraint_trigger_is_deferrable_and_incident_guard_present(sql: str) -> None:
    assert sql.count("DEFERRABLE INITIALLY DEFERRED") == 2
    assert "RAISE EXCEPTION 'home incident requires a signal'" in sql
    assert "NEW.simulated IS DISTINCT FROM true" in sql


def test_no_schema_wide_grants_or_role_attribute_changes(sql: str) -> None:
    assert not re.search(r"\b(?:ALL|SEQUENCES|FUNCTIONS)\s+\w*\s*IN SCHEMA", sql, re.I)
    assert "NOSUPERUSER" not in sql.upper()
    assert "ALTER ROLE" not in sql.upper()
    assert "ARRAY['home_household'" in sql  # revoke helper names this revision's tables
    assert "REVOKE ALL ON FUNCTION" in sql


def test_chain_has_one_head_and_expected_links() -> None:
    heads = subprocess.run(  # noqa: S603
        [sys.executable, "-m", "alembic", "heads"],
        cwd=ROOT,
        env={
            **os.environ,
            "ZOGO_SKIP_DOTENV": "1",
            "ZOGO_ENV": "test",
            "ZOGO_MIGRATION_DATABASE_URL": DUMMY_URL,
        },
        capture_output=True,
        text=True,
        check=False,
        timeout=120,
    )
    assert heads.returncode == 0, heads.stderr[-1000:]
    assert heads.stdout.count("(head)") == 1
    assert "cloud_security_0003" in heads.stdout  # head moved on from home_safety_0002
    from alembic.config import Config
    from alembic.script import ScriptDirectory

    config = Config(str(ROOT / "alembic.ini"))
    config.set_main_option("script_location", str(ROOT / "skeleton" / "migrations"))
    script = ScriptDirectory.from_config(config)
    chain = [r.revision for r in script.walk_revisions()]
    assert chain.index("home_safety_0002") == chain.index("cloud_security_0003") + 1
    revision = ROOT / "skeleton" / "migrations" / "versions" / "home_safety_0001.py"
    text = revision.read_text(encoding="utf-8")
    assert 'down_revision: str | None = "cloud_security_0001"' in text


def test_downgrade_drops_triggers_before_tables(downgrade_sql: str) -> None:
    trigger = downgrade_sql.index("DROP TRIGGER IF EXISTS home_incident_requires_signal")
    table = downgrade_sql.index("DROP TABLE IF EXISTS app_home.home_incident ")
    assert trigger < table
    assert "DROP SCHEMA" not in downgrade_sql  # app_home belongs to platform_0001
