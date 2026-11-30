"""Simulator-first ZOGO Home tables with tenant/app isolation.

Revision ID: home_safety_0001
Revises: cloud_security_0001
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from platform_core.db.migrations_support import revoke_provider_access_sql

revision: str = "home_safety_0001"
down_revision: str | None = "cloud_security_0001"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

_TABLES = (
    """
    CREATE TABLE app_home.home_household (
      household_id uuid PRIMARY KEY,
      tenant_id uuid NOT NULL,
      app_id text NOT NULL CHECK (app_id = 'home'),
      name text NOT NULL CHECK (length(name) BETWEEN 1 AND 60),
      timezone text NOT NULL CHECK (length(timezone) BETWEEN 1 AND 64),
      region_code text NOT NULL CHECK (region_code ~ '^[A-Z]{2}$'),
      simulation_mode boolean NOT NULL,
      status text NOT NULL DEFAULT 'active' CHECK (status IN ('active','disabled')),
      correlation_id text NOT NULL,
      created_at timestamptz NOT NULL DEFAULT now(),
      UNIQUE (tenant_id, app_id, household_id)
    );
    """,
    """
    CREATE TABLE app_home.home_zone (
      zone_id uuid PRIMARY KEY,
      tenant_id uuid NOT NULL,
      app_id text NOT NULL CHECK (app_id = 'home'),
      household_id uuid NOT NULL,
      label text NOT NULL CHECK (length(label) BETWEEN 1 AND 60),
      zone_type text NOT NULL CHECK (zone_type IN (
        'kitchen','bathroom','basement','utility','living','bedroom','garage','other'
      )),
      correlation_id text NOT NULL,
      created_at timestamptz NOT NULL DEFAULT now(),
      UNIQUE (tenant_id, app_id, household_id, zone_id),
      FOREIGN KEY (tenant_id, app_id, household_id)
        REFERENCES app_home.home_household (tenant_id, app_id, household_id) ON DELETE CASCADE
    );
    """,
    """
    CREATE TABLE app_home.home_device (
      device_id uuid PRIMARY KEY,
      tenant_id uuid NOT NULL,
      app_id text NOT NULL CHECK (app_id = 'home'),
      household_id uuid NOT NULL,
      device_type text NOT NULL CHECK
        (device_type IN ('water_shutoff_valve','gas_shutoff_valve','sensor_hub')),
      label text NOT NULL CHECK (length(label) BETWEEN 1 AND 60),
      note text CHECK (note IS NULL OR length(note) <= 200),
      serves_zone_ids uuid[] NOT NULL CHECK (cardinality(serves_zone_ids) BETWEEN 1 AND 10),
      status text NOT NULL CHECK (status IN ('active','disabled')),
      simulated boolean NOT NULL,
      correlation_id text NOT NULL,
      created_at timestamptz NOT NULL DEFAULT now(),
      UNIQUE (tenant_id, app_id, device_id),
      FOREIGN KEY (tenant_id, app_id, household_id)
        REFERENCES app_home.home_household (tenant_id, app_id, household_id) ON DELETE CASCADE
    );
    """,
    """
    CREATE TABLE app_home.home_sensor (
      sensor_id uuid PRIMARY KEY,
      tenant_id uuid NOT NULL,
      app_id text NOT NULL CHECK (app_id = 'home'),
      household_id uuid NOT NULL,
      zone_id uuid NOT NULL,
      device_id uuid,
      sensor_type text NOT NULL CHECK (sensor_type IN
        ('water_leak','flow_rate','gas_lel','gas_flow','smoke_obscuration','temperature','valve_position')),
      label text NOT NULL CHECK (length(label) BETWEEN 1 AND 60),
      status text NOT NULL CHECK (status IN ('active','disabled')),
      simulated boolean NOT NULL,
      correlation_id text NOT NULL,
      created_at timestamptz NOT NULL DEFAULT now(),
      UNIQUE (tenant_id, app_id, sensor_id),
      FOREIGN KEY (tenant_id, app_id, household_id, zone_id)
        REFERENCES app_home.home_zone (tenant_id, app_id, household_id, zone_id) ON DELETE CASCADE,
      FOREIGN KEY (tenant_id, app_id, device_id)
        REFERENCES app_home.home_device (tenant_id, app_id, device_id)
    );
    """,
    """
    CREATE TABLE app_home.home_device_capability (
      capability_id uuid PRIMARY KEY,
      tenant_id uuid NOT NULL,
      app_id text NOT NULL CHECK (app_id = 'home'),
      device_id uuid NOT NULL,
      capability text NOT NULL CHECK (capability = 'close_valve'),
      precondition_codes text[] NOT NULL,
      discovered_by text NOT NULL CHECK (discovered_by = 'simulator'),
      discovered_at timestamptz NOT NULL,
      correlation_id text NOT NULL,
      created_at timestamptz NOT NULL DEFAULT now(),
      UNIQUE (tenant_id, app_id, capability_id),
      UNIQUE (tenant_id, app_id, device_id, capability),
      FOREIGN KEY (tenant_id, app_id, device_id)
        REFERENCES app_home.home_device (tenant_id, app_id, device_id) ON DELETE CASCADE
    );
    """,
    """
    CREATE TABLE app_home.home_contact (
      contact_id uuid PRIMARY KEY,
      tenant_id uuid NOT NULL,
      app_id text NOT NULL CHECK (app_id = 'home'),
      household_id uuid NOT NULL,
      display_name text NOT NULL CHECK (length(display_name) BETWEEN 1 AND 40),
      contact_role text NOT NULL CHECK (contact_role IN ('occupant','emergency_contact')),
      notify_channel text NOT NULL CHECK (notify_channel IN ('none','in_app')),
      correlation_id text NOT NULL,
      created_at timestamptz NOT NULL DEFAULT now(),
      UNIQUE (tenant_id, app_id, contact_id),
      FOREIGN KEY (tenant_id, app_id, household_id)
        REFERENCES app_home.home_household (tenant_id, app_id, household_id) ON DELETE CASCADE
    );
    """,
    """
    CREATE TABLE app_home.home_reading (
      event_id uuid NOT NULL,
      tenant_id uuid NOT NULL,
      app_id text NOT NULL CHECK (app_id = 'home'),
      sensor_id uuid NOT NULL,
      device_id uuid,
      observed_at timestamptz NOT NULL,
      effective_at timestamptz NOT NULL,
      received_at timestamptz NOT NULL,
      value numeric(12,4) NOT NULL,
      unit text NOT NULL,
      quality text NOT NULL CHECK (quality IN ('good','degraded','bad')),
      source text NOT NULL CHECK (source IN ('simulator','device_adapter')),
      simulated boolean NOT NULL,
      clock_skew_adjusted boolean NOT NULL DEFAULT false,
      out_of_order boolean NOT NULL DEFAULT false,
      checksum text NOT NULL CHECK (checksum ~ '^[0-9a-f]{64}$'),
      correlation_id text NOT NULL,
      created_at timestamptz NOT NULL DEFAULT now(),
      PRIMARY KEY (tenant_id, app_id, event_id),
      UNIQUE (tenant_id, app_id, sensor_id, event_id),
      CHECK ((source = 'simulator') = simulated),
      FOREIGN KEY (tenant_id, app_id, sensor_id)
        REFERENCES app_home.home_sensor (tenant_id, app_id, sensor_id),
      FOREIGN KEY (tenant_id, app_id, device_id)
        REFERENCES app_home.home_device (tenant_id, app_id, device_id)
    );
    """,
    """
    CREATE TABLE app_home.home_sensor_state (
      sensor_id uuid NOT NULL,
      tenant_id uuid NOT NULL,
      app_id text NOT NULL CHECK (app_id = 'home'),
      last_seen_at timestamptz,
      last_value numeric(12,4),
      last_quality text CHECK (last_quality IS NULL OR last_quality IN ('good','degraded','bad')),
      last_source text CHECK (last_source IS NULL OR last_source IN ('simulator','device_adapter')),
      last_simulated boolean,
      last_event_id uuid,
      correlation_id text NOT NULL,
      created_at timestamptz NOT NULL DEFAULT now(),
      PRIMARY KEY (tenant_id, app_id, sensor_id),
      FOREIGN KEY (tenant_id, app_id, sensor_id)
        REFERENCES app_home.home_sensor (tenant_id, app_id, sensor_id) ON DELETE CASCADE,
      FOREIGN KEY (tenant_id, app_id, sensor_id, last_event_id)
        REFERENCES app_home.home_reading (tenant_id, app_id, sensor_id, event_id)
    );
    """,
    """
    CREATE TABLE app_home.home_rule_state (
      sensor_id uuid NOT NULL,
      tenant_id uuid NOT NULL,
      app_id text NOT NULL CHECK (app_id = 'home'),
      rule_id text NOT NULL,
      state text NOT NULL CHECK (state IN ('active','cleared')),
      since timestamptz NOT NULL,
      last_event_id uuid,
      correlation_id text NOT NULL,
      created_at timestamptz NOT NULL DEFAULT now(),
      PRIMARY KEY (tenant_id, app_id, sensor_id, rule_id),
      FOREIGN KEY (tenant_id, app_id, sensor_id)
        REFERENCES app_home.home_sensor (tenant_id, app_id, sensor_id) ON DELETE CASCADE,
      FOREIGN KEY (tenant_id, app_id, sensor_id, last_event_id)
        REFERENCES app_home.home_reading (tenant_id, app_id, sensor_id, event_id)
    );
    """,
    """
    CREATE TABLE app_home.home_incident (
      incident_id uuid PRIMARY KEY,
      tenant_id uuid NOT NULL,
      app_id text NOT NULL CHECK (app_id = 'home'),
      household_id uuid NOT NULL,
      zone_id uuid NOT NULL,
      hazard_type text NOT NULL CHECK (hazard_type IN ('water_leak','gas_leak','fire_smoke')),
      severity text NOT NULL CHECK (severity IN ('low','medium','high','critical')),
      status text NOT NULL CHECK (status IN ('open','acknowledged','resolved','dismissed')),
      assessment_basis text NOT NULL CHECK (assessment_basis IN ('deterministic','ambiguous')),
      ambiguity_codes text[] NOT NULL DEFAULT '{}',
      limitations jsonb NOT NULL,
      reopen_count integer NOT NULL DEFAULT 0 CHECK (reopen_count >= 0),
      catalog_version text NOT NULL,
      opened_at timestamptz NOT NULL,
      simulated boolean NOT NULL,
      updated_at timestamptz NOT NULL,
      correlation_id text NOT NULL,
      created_at timestamptz NOT NULL DEFAULT now(),
      UNIQUE (tenant_id, app_id, incident_id),
      FOREIGN KEY (tenant_id, app_id, household_id)
        REFERENCES app_home.home_household (tenant_id, app_id, household_id),
      FOREIGN KEY (tenant_id, app_id, household_id, zone_id)
        REFERENCES app_home.home_zone (tenant_id, app_id, household_id, zone_id),
      CHECK ((assessment_basis = 'ambiguous') = (cardinality(ambiguity_codes) >= 1))
    );
    """,
    """
    CREATE TABLE app_home.home_incident_signal (
      signal_id uuid PRIMARY KEY,
      tenant_id uuid NOT NULL,
      app_id text NOT NULL CHECK (app_id = 'home'),
      incident_id uuid NOT NULL,
      event_id uuid NOT NULL,
      sensor_id uuid NOT NULL,
      rule_id text,
      role text NOT NULL CHECK (role IN ('trigger','corroboration','conflict')),
      value numeric(12,4),
      unit text,
      observed_at timestamptz,
      checksum text,
      simulated boolean NOT NULL,
      correlation_id text NOT NULL,
      created_at timestamptz NOT NULL DEFAULT now(),
      UNIQUE (tenant_id, app_id, signal_id),
      FOREIGN KEY (tenant_id, app_id, incident_id)
        REFERENCES app_home.home_incident (tenant_id, app_id, incident_id) ON DELETE CASCADE,
      FOREIGN KEY (tenant_id, app_id, sensor_id, event_id)
        REFERENCES app_home.home_reading (tenant_id, app_id, sensor_id, event_id)
    );
    """,
    """
    CREATE TABLE app_home.home_simulation (
      simulation_id uuid PRIMARY KEY,
      tenant_id uuid NOT NULL,
      app_id text NOT NULL CHECK (app_id = 'home'),
      household_id uuid NOT NULL,
      scenario_id text NOT NULL,
      scenario_version integer NOT NULL CHECK (scenario_version > 0),
      seed bigint NOT NULL,
      failure_mode text NOT NULL CHECK
        (failure_mode IN ('none','valve_stuck_open','device_timeout','provider_error')),
      auto_advance boolean NOT NULL,
      status text NOT NULL CHECK (status IN ('running','stopped')),
      virtual_start timestamptz NOT NULL,
      virtual_now timestamptz NOT NULL,
      simulated boolean NOT NULL CHECK (simulated),
      correlation_id text NOT NULL,
      created_at timestamptz NOT NULL DEFAULT now(),
      UNIQUE (tenant_id, app_id, simulation_id),
      FOREIGN KEY (tenant_id, app_id, household_id)
        REFERENCES app_home.home_household (tenant_id, app_id, household_id) ON DELETE CASCADE
    );
    """,
    """
    CREATE TABLE app_home.home_sim_device_state (
      device_id uuid PRIMARY KEY,
      tenant_id uuid NOT NULL,
      app_id text NOT NULL CHECK (app_id = 'home'),
      valve_state text NOT NULL CHECK (valve_state IN ('open','closed')),
      updated_at timestamptz NOT NULL,
      simulated boolean NOT NULL CHECK (simulated),
      correlation_id text NOT NULL,
      created_at timestamptz NOT NULL DEFAULT now(),
      UNIQUE (tenant_id, app_id, device_id),
      FOREIGN KEY (tenant_id, app_id, device_id)
        REFERENCES app_home.home_device (tenant_id, app_id, device_id) ON DELETE CASCADE
    );
    """,
    """
    CREATE TABLE app_home.home_sim_receipt (
      tenant_id uuid NOT NULL,
      app_id text NOT NULL CHECK (app_id = 'home'),
      idempotency_key text NOT NULL,
      receipt_id uuid NOT NULL,
      device_id uuid NOT NULL,
      status text NOT NULL CHECK (status = 'accepted'),
      applied_at timestamptz NOT NULL,
      simulated boolean NOT NULL CHECK (simulated),
      correlation_id text NOT NULL,
      created_at timestamptz NOT NULL DEFAULT now(),
      PRIMARY KEY (tenant_id, app_id, idempotency_key),
      UNIQUE (tenant_id, app_id, receipt_id),
      FOREIGN KEY (tenant_id, app_id, device_id)
        REFERENCES app_home.home_device (tenant_id, app_id, device_id)
    );
    """,
    """
    CREATE TABLE app_home.home_containment (
      containment_id uuid PRIMARY KEY,
      tenant_id uuid NOT NULL,
      app_id text NOT NULL CHECK (app_id = 'home'),
      incident_id uuid NOT NULL,
      device_id uuid NOT NULL,
      mission_id uuid NOT NULL,
      idempotency_key text NOT NULL,
      applied_at timestamptz,
      receipt_id uuid,
      simulated boolean NOT NULL,
      correlation_id text NOT NULL,
      created_at timestamptz NOT NULL DEFAULT now(),
      UNIQUE (tenant_id, app_id, containment_id),
      UNIQUE (tenant_id, app_id, mission_id),
      UNIQUE (tenant_id, app_id, idempotency_key),
      FOREIGN KEY (tenant_id, app_id, incident_id)
        REFERENCES app_home.home_incident (tenant_id, app_id, incident_id),
      FOREIGN KEY (tenant_id, app_id, device_id)
        REFERENCES app_home.home_device (tenant_id, app_id, device_id),
      FOREIGN KEY (tenant_id, app_id, mission_id)
        REFERENCES platform.mission (tenant_id, app_id, mission_id),
      FOREIGN KEY (tenant_id, app_id, receipt_id)
        REFERENCES app_home.home_sim_receipt (tenant_id, app_id, receipt_id)
    );
    """,
    """
    CREATE TABLE app_home.home_rate_window (
      scope text NOT NULL CHECK (scope IN ('sensor','household')),
      scope_id uuid NOT NULL,
      window_start timestamptz NOT NULL,
      count integer NOT NULL CHECK (count >= 0),
      tenant_id uuid NOT NULL,
      app_id text NOT NULL CHECK (app_id = 'home'),
      correlation_id text NOT NULL,
      created_at timestamptz NOT NULL DEFAULT now(),
      PRIMARY KEY (tenant_id, app_id, scope, scope_id, window_start)
    );
    """,
)


_HOME_TABLES = (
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


def upgrade() -> None:
    op.execute(sa.text("CREATE SCHEMA IF NOT EXISTS app_home"))
    op.execute(sa.text("GRANT USAGE ON SCHEMA app_home TO zogo_app_home"))
    op.execute(sa.text("REVOKE ALL ON SCHEMA app_home FROM zogo_app_cloud"))
    op.create_index(
        "mission_tenant_app_scope_key",
        "mission",
        ["tenant_id", "app_id", "mission_id"],
        unique=True,
        schema="platform",
    )
    op.execute(
        sa.text(
            """
            CREATE OR REPLACE FUNCTION platform.current_app() RETURNS text
            LANGUAGE sql STABLE PARALLEL SAFE
            AS $fn$ SELECT NULLIF(current_setting('zogo.app_id', true), '') $fn$;
            REVOKE ALL ON FUNCTION platform.current_app() FROM PUBLIC;
            GRANT EXECUTE ON FUNCTION platform.current_app()
              TO zogo_platform, zogo_app_cloud, zogo_app_home;
            """
        )
    )
    # Tables first: CREATE CONSTRAINT TRIGGER ... ON app_home.home_incident needs the table.
    for statement in _TABLES:
        op.execute(sa.text(statement))

    op.execute(
        sa.text(
            """
            CREATE OR REPLACE FUNCTION app_home.require_incident_signal()
            RETURNS trigger LANGUAGE plpgsql AS $fn$
            DECLARE
              target_tenant uuid;
              target_app text;
              target_incident uuid;
              signal_count integer;
            BEGIN
              IF TG_TABLE_NAME = 'home_incident' THEN
                target_tenant := NEW.tenant_id;
                target_app := NEW.app_id;
                target_incident := NEW.incident_id;
              ELSE
                target_tenant := COALESCE(NEW.tenant_id, OLD.tenant_id);
                target_app := COALESCE(NEW.app_id, OLD.app_id);
                target_incident := COALESCE(NEW.incident_id, OLD.incident_id);
              END IF;
              IF EXISTS (
                SELECT 1 FROM app_home.home_incident i
                WHERE i.tenant_id = target_tenant AND i.app_id = target_app
                  AND i.incident_id = target_incident
              ) THEN
                SELECT count(*) INTO signal_count FROM app_home.home_incident_signal s
                WHERE s.tenant_id = target_tenant AND s.app_id = target_app
                  AND s.incident_id = target_incident;
                IF signal_count < 1 THEN
                  RAISE EXCEPTION 'home incident requires a signal';
                END IF;
              END IF;
              RETURN NULL;
            END
            $fn$;
            CREATE CONSTRAINT TRIGGER home_incident_requires_signal
              AFTER INSERT OR UPDATE ON app_home.home_incident
              DEFERRABLE INITIALLY DEFERRED FOR EACH ROW
              EXECUTE FUNCTION app_home.require_incident_signal();
            CREATE CONSTRAINT TRIGGER home_signal_requires_incident_signal
              AFTER INSERT OR UPDATE OR DELETE ON app_home.home_incident_signal
              DEFERRABLE INITIALLY DEFERRED FOR EACH ROW
              EXECUTE FUNCTION app_home.require_incident_signal();
            """
        )
    )

    op.execute(
        sa.text(
            """
            CREATE INDEX home_reading_sensor_effective_idx
              ON app_home.home_reading (tenant_id, app_id, sensor_id, effective_at DESC, event_id);
            CREATE INDEX home_reading_received_idx ON app_home.home_reading (received_at);
            CREATE INDEX home_incident_household_opened_idx
              ON app_home.home_incident (tenant_id, app_id, household_id, opened_at DESC);
            CREATE UNIQUE INDEX home_incident_one_active_idx
              ON app_home.home_incident (tenant_id, app_id, household_id, zone_id, hazard_type)
              WHERE status IN ('open','acknowledged');
            CREATE INDEX home_incident_signal_incident_idx
              ON app_home.home_incident_signal (tenant_id, app_id, incident_id);
            CREATE INDEX home_rule_state_sensor_idx
              ON app_home.home_rule_state (tenant_id, app_id, sensor_id);
            CREATE INDEX home_containment_incident_idx
              ON app_home.home_containment (tenant_id, app_id, incident_id);
            CREATE UNIQUE INDEX home_simulation_one_running_idx
              ON app_home.home_simulation (tenant_id, app_id, household_id)
              WHERE status = 'running';
            """
        )
    )
    for table in _HOME_TABLES:
        op.execute(sa.text(f"ALTER TABLE app_home.{table} ENABLE ROW LEVEL SECURITY"))
        op.execute(sa.text(f"ALTER TABLE app_home.{table} FORCE ROW LEVEL SECURITY"))
        op.execute(
            sa.text(
                f"""
                CREATE POLICY tenant_app_isolation ON app_home.{table}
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
        op.execute(sa.text(f"REVOKE ALL ON app_home.{table} FROM zogo_app_home, zogo_app_cloud"))
        op.execute(sa.text(f"GRANT SELECT, INSERT ON app_home.{table} TO zogo_app_home"))

    for table, columns in (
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
        (
            "home_sensor_state",
            "last_seen_at, last_value, last_quality, last_source, last_simulated, last_event_id",
        ),
        ("home_rule_state", "state, since, last_event_id"),
        ("home_rate_window", "count"),
    ):
        op.execute(sa.text(f"GRANT UPDATE ({columns}) ON app_home.{table} TO zogo_app_home"))
    op.execute(sa.text("GRANT DELETE ON app_home.home_reading TO zogo_app_home"))

    op.execute(
        sa.text(
            """
            CREATE OR REPLACE FUNCTION app_home.reject_non_simulated_incident()
            RETURNS trigger LANGUAGE plpgsql AS $fn$
            BEGIN
              IF NEW.simulated IS DISTINCT FROM true THEN
                RAISE EXCEPTION 'home incidents must be simulated';
              END IF;
              RETURN NEW;
            END
            $fn$;
            CREATE TRIGGER home_incident_simulated_guard
              BEFORE INSERT OR UPDATE OF simulated ON app_home.home_incident
              FOR EACH ROW EXECUTE FUNCTION app_home.reject_non_simulated_incident();
            """
        )
    )
    # Only this revision's own objects, still owned by the migration role.
    op.execute(
        sa.text(
            revoke_provider_access_sql(
                "app_home",
                tables=_HOME_TABLES,
                functions=("require_incident_signal", "reject_non_simulated_incident"),
            )
        )
    )
    op.execute(
        sa.text(
            revoke_provider_access_sql("platform", functions=("current_app",)),
        )
    )


def downgrade() -> None:
    op.execute(
        sa.text(
            """
            DROP TRIGGER IF EXISTS home_incident_simulated_guard ON app_home.home_incident;
            DROP FUNCTION IF EXISTS app_home.reject_non_simulated_incident();
            DROP TRIGGER IF EXISTS home_incident_requires_signal ON app_home.home_incident;
            DROP TRIGGER IF EXISTS home_signal_requires_incident_signal
              ON app_home.home_incident_signal;
            DROP FUNCTION IF EXISTS app_home.require_incident_signal();
            """
        )
    )
    for table in (
        "home_rate_window",
        "home_containment",
        "home_sim_receipt",
        "home_sim_device_state",
        "home_simulation",
        "home_incident_signal",
        "home_incident",
        "home_rule_state",
        "home_sensor_state",
        "home_reading",
        "home_contact",
        "home_device_capability",
        "home_sensor",
        "home_device",
        "home_zone",
        "home_household",
    ):
        op.execute(sa.text(f"DROP TABLE IF EXISTS app_home.{table} CASCADE"))
    # app_home is created by platform_0001, which also drops it. Only undo this revision's grants.
    op.execute(sa.text("REVOKE USAGE ON SCHEMA app_home FROM zogo_app_home"))
    op.execute(sa.text("DROP INDEX IF EXISTS platform.mission_tenant_app_scope_key"))
    op.execute(sa.text("DROP FUNCTION IF EXISTS platform.current_app()"))
