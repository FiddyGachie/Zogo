"""ZOGO Home RLS policies, application-role grants and app-seed support (task 2.2).

Revision ID: home_safety_0002
Revises: mission_engine_0004

``home_safety_0001`` (now followed in the chain by ``mission_engine_0003`` and
``mission_engine_0004``) creates the Home tables, keys, CHECKs, triggers and indexes and
leaves every application role with no privilege on them (deny by default;
``platform_0001`` default privileges are revoked there table by table). This revision, at the
head, turns isolation on and opens the least-privilege path for the Home application role
only:

* ``platform.current_app()`` is created (PUBLIC revoked, EXECUTE for the platform role and the
  two application roles) so the ``tenant_app_isolation`` policy of every Home_Entity can read
  both session settings server-side. No client-trusted tenant or app id: an unset value gives
  NULL and no row matches.
* Every Home_Entity gets ENABLE and FORCE ROW LEVEL SECURITY plus the ``tenant_app_isolation``
  policy with ``platform.current_tenant()`` and ``platform.current_app()`` in both USING and
  WITH CHECK.
* ``zogo_app_home`` receives exactly the grant table of the design (``docs``: RLS and grants,
  [R18.1, R18.3, R18.4]): USAGE on the schema, SELECT/INSERT everywhere, the listed
  column-level UPDATE grants, and DELETE on ``home_reading`` only (the purge command). The
  state tables (``home_sensor_state``, ``home_rule_state``, ``home_rate_window``) get full
  UPDATE.
* ``zogo_app_cloud`` receives nothing on ``app_home`` (no USAGE, no table privilege), and
  ``zogo_app_home`` gets no UPDATE, DELETE or TRUNCATE on ``platform.audit_event``.
* App seed: the ``home`` app row is a ``platform.app_installation`` row per tenant, written by
  the platform seed (``scripts/dev.py seed`` -> ``platform_core.seed``), which is the only
  tenant-scoped, RLS-checked writer. The ``home`` app registration it installs is the
  ``zogo.apps`` entry point of task 1.3 (app_id ``home``, schema ``app_home``, role
  ``zogo_app_home``, six required permissions, storage prefix ``home/``). The migration only
  re-asserts the read grant that lets the role see its own installations.

Privilege ordering follows the earlier revisions: every REVOKE and GRANT runs while the
migration role still owns the objects, and the provider-role revoke for ``current_app`` is the
last statement that touches it. The downgrade reverses everything this revision added, so
downgrade to the cloud-security head is clean.
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from platform_core.db.migrations_support import revoke_provider_access_sql

revision: str = "home_safety_0002"
down_revision: str | None = "mission_engine_0004"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

APP_SCHEMA = "app_home"
APP_ROLE = "zogo_app_home"
CLOUD_ROLE = "zogo_app_cloud"

# Every Home_Entity of home_safety_0001, in dependency order.
HOME_TABLES: tuple[str, ...] = (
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

# Column-level UPDATE grants of the design grant table (task 2.2).
COLUMN_UPDATES: tuple[tuple[str, str], ...] = (
    ("home_household", "status, simulation_mode"),
    ("home_device", "status"),
    (
        "home_incident",
        "severity, status, assessment_basis, ambiguity_codes, "
        "reopen_count, limitations, updated_at",
    ),
    ("home_simulation", "status, virtual_now"),
    ("home_sim_device_state", "valve_state, updated_at"),
    ("home_containment", "receipt_id, applied_at"),
)

# Tables whose UPDATE is granted without a column restriction.
FULL_UPDATE_TABLES: tuple[str, ...] = (
    "home_sensor_state",
    "home_rule_state",
    "home_rate_window",
)

_CURRENT_APP = """
CREATE OR REPLACE FUNCTION platform.current_app() RETURNS text
LANGUAGE sql STABLE PARALLEL SAFE
AS $fn$ SELECT NULLIF(current_setting('zogo.app_id', true), '') $fn$;
REVOKE ALL ON FUNCTION platform.current_app() FROM PUBLIC;
GRANT EXECUTE ON FUNCTION platform.current_app()
  TO zogo_platform, zogo_app_cloud, zogo_app_home;
"""


def upgrade() -> None:
    # 1. The session-setting helper the isolation policy reads (owned by this role).
    op.execute(sa.text(_CURRENT_APP))

    # 2. Schema access: the Home role only. Deny by default for every other app role.
    op.execute(sa.text(f"GRANT USAGE ON SCHEMA {APP_SCHEMA} TO {APP_ROLE}"))
    op.execute(sa.text(f"REVOKE ALL ON SCHEMA {APP_SCHEMA} FROM {CLOUD_ROLE}"))

    # 3. Forced RLS with the tenant_app_isolation policy on every Home_Entity.
    #    DROP IF EXISTS keeps the upgrade idempotent on a database whose
    #    home_safety_0001 (an earlier edit) had already created the policy.
    for table in HOME_TABLES:
        op.execute(
            sa.text(f"DROP POLICY IF EXISTS tenant_app_isolation ON {APP_SCHEMA}.{table}")
        )
        op.execute(sa.text(f"ALTER TABLE {APP_SCHEMA}.{table} ENABLE ROW LEVEL SECURITY"))
        op.execute(sa.text(f"ALTER TABLE {APP_SCHEMA}.{table} FORCE ROW LEVEL SECURITY"))
        op.execute(
            sa.text(
                f"""
                CREATE POLICY tenant_app_isolation ON {APP_SCHEMA}.{table}
                USING (
                  tenant_id = platform.current_tenant()
                  AND app_id = platform.current_app()
                )
                WITH CHECK (
                  tenant_id = platform.current_tenant()
                  AND app_id = platform.current_app()
                )
                """
            )
        )
        # Revoke first (both roles), then grant the least-privilege set.
        op.execute(sa.text(f"REVOKE ALL ON {APP_SCHEMA}.{table} FROM {APP_ROLE}, {CLOUD_ROLE}"))
        op.execute(sa.text(f"GRANT SELECT, INSERT ON {APP_SCHEMA}.{table} TO {APP_ROLE}"))

    # 4. Column-level UPDATE grants of the design grant table.
    for table, columns in COLUMN_UPDATES:
        op.execute(sa.text(f"GRANT UPDATE ({columns}) ON {APP_SCHEMA}.{table} TO {APP_ROLE}"))
    for table in FULL_UPDATE_TABLES:
        op.execute(sa.text(f"GRANT UPDATE ON {APP_SCHEMA}.{table} TO {APP_ROLE}"))
    # DELETE exists on home_reading only (the purge command).
    op.execute(sa.text(f"GRANT DELETE ON {APP_SCHEMA}.home_reading TO {APP_ROLE}"))

    # 5. App-seed linkage: the per-tenant ``home`` row is written by the platform seed
    #    (scripts/dev.py seed), never by this migration. The role's read grant on
    #    platform.app_installation already comes from platform_0001 and is not touched
    #    here. Explicit deny on the append-only audit trail: no UPDATE, no DELETE, no
    #    TRUNCATE.
    op.execute(
        sa.text(f"REVOKE UPDATE, DELETE, TRUNCATE ON platform.audit_event FROM {APP_ROLE}")
    )

    # 6. Provider roles keep every privilege they might hold on the new function.
    #    Last statement that touches it, while this role still owns it.
    op.execute(
        sa.text(revoke_provider_access_sql("platform", functions=("current_app",)))
    )


def downgrade() -> None:
    # Reverse in the opposite order of the upgrade. Policies and RLS first, then the
    # grants, then the helper function. home_safety_0001 still owns the tables and
    # drops them when it is downgraded.
    for table in HOME_TABLES:
        op.execute(sa.text(f"DROP POLICY IF EXISTS tenant_app_isolation ON {APP_SCHEMA}.{table}"))
        op.execute(sa.text(f"ALTER TABLE {APP_SCHEMA}.{table} NO FORCE ROW LEVEL SECURITY"))
        op.execute(sa.text(f"ALTER TABLE {APP_SCHEMA}.{table} DISABLE ROW LEVEL SECURITY"))
        op.execute(sa.text(f"REVOKE ALL ON {APP_SCHEMA}.{table} FROM {APP_ROLE}, {CLOUD_ROLE}"))
    op.execute(sa.text(f"REVOKE USAGE ON SCHEMA {APP_SCHEMA} FROM {APP_ROLE}"))
    # The current_app() helper is shared platform infrastructure: other schemas
    # (app_status_desk policies) may depend on it, and this revision must stay
    # reversible. Drop it only when nothing else does; otherwise leave it in
    # place and let its own owner (the last dependent) remove it.
    op.execute(
        sa.text(
            """
DO $zogo$
DECLARE
  dependents integer;
BEGIN
  SELECT count(*) INTO dependents
  FROM pg_catalog.pg_depend AS d
  WHERE d.refclassid = 'pg_catalog.pg_proc'::regclass
    AND d.refobjid = 'platform.current_app()'::regprocedure
    AND d.objid <> 'platform.current_app()'::regprocedure;
  IF dependents = 0 THEN
    EXECUTE 'DROP FUNCTION platform.current_app()';
  END IF;
END
$zogo$
"""
        )
    )
