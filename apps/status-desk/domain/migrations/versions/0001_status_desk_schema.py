"""Status Desk schema, role and tenant/app-isolated tables.

Revision ID: 0001_status_desk
Revises:

Runs in the Status Desk tree (``apps/status-desk/domain/alembic.ini``) AFTER the root tree, as the
migration role (``ZOGO_MIGRATION_DATABASE_URL``). Every object is owned by that role. The
application role ``zogo_app_status_desk`` owns nothing.

Role rules (same as ``platform_0001``):

* created ``NOLOGIN NOSUPERUSER NOBYPASSRLS NOCREATEDB NOCREATEROLE NOINHERIT NOREPLICATION``;
* an existing role is read from ``pg_roles`` and only attributes that differ are altered, because
  PostgreSQL 16+ rejects the SUPERUSER, REPLICATION and BYPASSRLS keywords from a non-superuser
  even when unchanged. If an attribute cannot be removed, or one is still set afterwards, the
  migration fails;
* ``LOGIN PASSWORD`` is applied only when ``ZOGO_DB_PASSWORD_STATUS_DESK`` is non-blank, as a bound
  ``set_config`` value read by a server-side ``DO`` block. An empty password is never applied and
  the server-side block refuses one too. No password is in this file, in rendered SQL or in logs.

Downgrade drops only the two tables and revokes this revision's grants. The schema stays (it holds
the version table). The role is dropped only when ``ZOGO_MIGRATION_DROP_ROLES=1``.
"""

from __future__ import annotations

import sys

import sqlalchemy as sa
from alembic import op
from platform_core.db.migrations_support import revoke_provider_access_sql

revision = "0001_status_desk"
down_revision = None
branch_labels = None
depends_on = None

SCHEMA = "app_status_desk"
ROLE = "zogo_app_status_desk"
VERSION_TABLE = "alembic_version_status_desk"
_PASSWORD_SETTING = "zogo.status_desk_password"  # noqa: S105  (setting name, not a secret)
TABLES = ("component", "notice")

_REQUIRE_PLATFORM = """
DO $zogo$
BEGIN
  IF to_regprocedure('platform.current_tenant()') IS NULL
     OR to_regprocedure('platform.current_app()') IS NULL
     OR to_regclass('platform.app_installation') IS NULL THEN
    RAISE EXCEPTION
      'platform.current_tenant(), platform.current_app() or platform.app_installation is missing; '
      'run the root migrations first (alembic upgrade head)'
      USING ERRCODE = 'undefined_function';
  END IF;
END
$zogo$
"""

# Catalog values are cast to text. Attributes are changed one at a time and only when they differ.
_CREATE_ROLE = f"""
DO $zogo$
DECLARE
  rec pg_roles%ROWTYPE;
  attr text;
  fix text;
BEGIN
  SELECT * INTO rec FROM pg_roles WHERE rolname::text = '{ROLE}';
  IF NOT FOUND THEN
    EXECUTE format('CREATE ROLE %I NOLOGIN NOSUPERUSER NOBYPASSRLS NOCREATEDB NOCREATEROLE
      NOINHERIT NOREPLICATION', '{ROLE}');
  ELSE
    FOR attr, fix IN
      SELECT a, f FROM (VALUES
        ('SUPERUSER', rec.rolsuper, 'NOSUPERUSER'),
        ('BYPASSRLS', rec.rolbypassrls, 'NOBYPASSRLS'),
        ('REPLICATION', rec.rolreplication, 'NOREPLICATION'),
        ('CREATEDB', rec.rolcreatedb, 'NOCREATEDB'),
        ('CREATEROLE', rec.rolcreaterole, 'NOCREATEROLE'),
        ('INHERIT', rec.rolinherit, 'NOINHERIT')
      ) AS t(a, v, f) WHERE v
    LOOP
      BEGIN
        EXECUTE format('ALTER ROLE %I %s', '{ROLE}', fix);
      EXCEPTION WHEN insufficient_privilege THEN
        RAISE EXCEPTION
          'ZOGO role % has attribute % and the migration role cannot remove it; '
          'remove it as a privileged role and re-run',
          '{ROLE}', attr USING ERRCODE = 'insufficient_privilege';
      END;
    END LOOP;
  END IF;
  -- Fail closed: re-read the catalog and refuse to continue with any forbidden attribute.
  SELECT * INTO rec FROM pg_roles WHERE rolname::text = '{ROLE}';
  IF rec.rolsuper OR rec.rolbypassrls OR rec.rolreplication OR rec.rolcreatedb
     OR rec.rolcreaterole OR rec.rolinherit THEN
    RAISE EXCEPTION 'ZOGO role % still holds a forbidden attribute', '{ROLE}'
      USING ERRCODE = 'insufficient_privilege';
  END IF;
END
$zogo$
"""  # noqa: S608

# Lets the migration role SET ROLE to the app role (privilege tests). No-op when it already can.
_GRANT_SET = f"""
DO $zogo$
DECLARE
  can_set boolean;
BEGIN
  IF current_setting('server_version_num')::int >= 160000 THEN
    can_set := pg_has_role(current_user, '{ROLE}', 'SET');
  ELSE
    can_set := pg_has_role(current_user, '{ROLE}', 'MEMBER');
  END IF;
  IF NOT can_set THEN
    BEGIN
      IF current_setting('server_version_num')::int >= 160000 THEN
        EXECUTE format('GRANT %I TO %I WITH INHERIT FALSE, SET TRUE', '{ROLE}', current_user);
      ELSE
        EXECUTE format('GRANT %I TO %I', '{ROLE}', current_user);
      END IF;
    EXCEPTION WHEN insufficient_privilege THEN
      RAISE EXCEPTION 'migration role % cannot be granted membership in existing ZOGO role %',
        current_user, '{ROLE}' USING ERRCODE = 'insufficient_privilege';
    END;
  END IF;
END
$zogo$
"""

# The password is read server-side from a transaction-local setting. Refuses a blank value.
_APPLY_PASSWORD = f"""
DO $zogo$
DECLARE
  pw text := current_setting('{_PASSWORD_SETTING}', true);
BEGIN
  IF pw IS NULL OR btrim(pw) = '' THEN
    RAISE EXCEPTION 'refusing to give role % an empty password', '{ROLE}';
  END IF;
  EXECUTE format('ALTER ROLE %I LOGIN PASSWORD %L', '{ROLE}', pw);
END
$zogo$
"""

# Literal schema and app id on purpose: tests/tenant_registry.py scans this text for tenant tables.
_COMPONENT = """
CREATE TABLE app_status_desk.component (
  component_id uuid PRIMARY KEY,
  tenant_id uuid NOT NULL,
  app_id text NOT NULL CHECK (app_id = 'status_desk'),
  name text NOT NULL CHECK (length(name) BETWEEN 1 AND 120),
  status text NOT NULL CHECK (status IN ('operational','degraded','outage')),
  updated_at timestamptz NOT NULL,
  UNIQUE (tenant_id, app_id, component_id)
);
"""

_NOTICE = """
CREATE TABLE app_status_desk.notice (
  notice_id uuid PRIMARY KEY,
  tenant_id uuid NOT NULL,
  app_id text NOT NULL CHECK (app_id = 'status_desk'),
  mission_id uuid NOT NULL,
  idempotency_key text NOT NULL CHECK (length(idempotency_key) BETWEEN 1 AND 200),
  title text NOT NULL CHECK (length(title) BETWEEN 1 AND 200),
  body text NOT NULL CHECK (length(body) BETWEEN 1 AND 20000),
  body_sha256 text NOT NULL CHECK (body_sha256 ~ '^[0-9a-f]{64}$'),
  published_at timestamptz NOT NULL,
  UNIQUE (tenant_id, app_id, notice_id),
  CONSTRAINT uq_status_desk_notice_idempotency UNIQUE (tenant_id, app_id, idempotency_key)
);
"""

# Provider API roles (Supabase) must never reach this schema. Acts only on roles that exist and
# only on this revision's own new schema, so the ALL ... IN SCHEMA forms below are safe.
_REVOKE_PROVIDER_SCHEMA = f"""
DO $zogo$
DECLARE
  r text;
BEGIN
  EXECUTE 'REVOKE ALL ON SCHEMA {SCHEMA} FROM PUBLIC';
  FOREACH r IN ARRAY ARRAY['anon', 'authenticated', 'service_role'] LOOP
    IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname::text = r) THEN
      EXECUTE format('REVOKE ALL ON SCHEMA {SCHEMA} FROM %I', r);
      EXECUTE format('REVOKE ALL ON ALL TABLES IN SCHEMA {SCHEMA} FROM %I', r);
      EXECUTE format('REVOKE ALL ON ALL SEQUENCES IN SCHEMA {SCHEMA} FROM %I', r);
      EXECUTE format('REVOKE ALL ON ALL FUNCTIONS IN SCHEMA {SCHEMA} FROM %I', r);
      EXECUTE format('ALTER DEFAULT PRIVILEGES FOR ROLE %I IN SCHEMA {SCHEMA}
        REVOKE ALL ON TABLES FROM %I', current_user, r);
      EXECUTE format('ALTER DEFAULT PRIVILEGES FOR ROLE %I IN SCHEMA {SCHEMA}
        REVOKE ALL ON SEQUENCES FROM %I', current_user, r);
      EXECUTE format('ALTER DEFAULT PRIVILEGES FOR ROLE %I IN SCHEMA {SCHEMA}
        REVOKE ALL ON FUNCTIONS FROM %I', current_user, r);
    END IF;
  END LOOP;
END
$zogo$
"""  # noqa: S608

# Undo the grants on platform objects. Guarded so a missing role or object does not fail.
_REVOKE_PLATFORM_GRANTS = f"""
DO $zogo$
BEGIN
  IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname::text = '{ROLE}') THEN
    RETURN;
  END IF;
  IF to_regnamespace('{SCHEMA}') IS NOT NULL THEN
    EXECUTE 'REVOKE ALL ON SCHEMA {SCHEMA} FROM {ROLE}';
  END IF;
  IF to_regclass('platform.app_installation') IS NOT NULL THEN
    EXECUTE 'REVOKE ALL ON platform.app_installation FROM {ROLE}';
  END IF;
  IF to_regprocedure('platform.current_tenant()') IS NOT NULL THEN
    EXECUTE 'REVOKE ALL ON FUNCTION platform.current_tenant() FROM {ROLE}';
  END IF;
  IF to_regprocedure('platform.current_app()') IS NOT NULL THEN
    EXECUTE 'REVOKE ALL ON FUNCTION platform.current_app() FROM {ROLE}';
  END IF;
  IF to_regnamespace('platform') IS NOT NULL THEN
    EXECUTE 'REVOKE ALL ON SCHEMA platform FROM {ROLE}';
  END IF;
END
$zogo$
"""  # noqa: S608


def _x(statement: str) -> None:
    op.execute(sa.text(statement))


def upgrade() -> None:
    context = op.get_context()
    attrs = context.config.attributes if context.config is not None else {}

    _x(_REQUIRE_PLATFORM)
    _x(f"CREATE SCHEMA IF NOT EXISTS {SCHEMA}")
    _x(_CREATE_ROLE)
    _x(_GRANT_SET)

    password = str(attrs.get("zogo_status_desk_password", ""))
    if context.as_sql:
        _x("-- the role password is applied only by an online upgrade")
    elif password.strip():
        bind = op.get_bind()
        bind.execute(
            sa.text("SELECT set_config(:name, :value, true)"),
            {"name": _PASSWORD_SETTING, "value": password},
        )
        _x(_APPLY_PASSWORD)
        bind.execute(sa.text("SELECT set_config(:name, '', true)"), {"name": _PASSWORD_SETTING})
    else:
        print(
            f"alembic (status-desk): ZOGO_DB_PASSWORD_STATUS_DESK is not set; "
            f"{ROLE} keeps its current login state (NOLOGIN if new)",
            file=sys.stderr,
        )

    _x(_COMPONENT)
    _x(_NOTICE)
    _x(f"CREATE INDEX component_tenant_app_idx ON {SCHEMA}.component (tenant_id, app_id)")
    _x(
        f"CREATE INDEX notice_tenant_app_published_idx "
        f"ON {SCHEMA}.notice (tenant_id, app_id, published_at DESC)"
    )

    for table in TABLES:
        _x(f"ALTER TABLE {SCHEMA}.{table} ENABLE ROW LEVEL SECURITY")
        _x(f"ALTER TABLE {SCHEMA}.{table} FORCE ROW LEVEL SECURITY")
        _x(
            f"""
            CREATE POLICY tenant_app_isolation ON {SCHEMA}.{table}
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
        _x(f"REVOKE ALL ON {SCHEMA}.{table} FROM PUBLIC, {ROLE}")

    # Least privilege for the app role only: components are mutable status rows, notices are
    # append-only evidence of what was published.
    _x(f"GRANT USAGE ON SCHEMA {SCHEMA} TO {ROLE}")
    _x(f"GRANT SELECT, INSERT ON {SCHEMA}.component TO {ROLE}")
    _x(f"GRANT UPDATE (name, status, updated_at) ON {SCHEMA}.component TO {ROLE}")
    _x(f"GRANT SELECT, INSERT ON {SCHEMA}.notice TO {ROLE}")

    # What the RLS policies and the installation check need, as for Cloud and Home.
    _x(f"GRANT USAGE ON SCHEMA platform TO {ROLE}")
    _x(f"GRANT EXECUTE ON FUNCTION platform.current_tenant() TO {ROLE}")
    _x(f"GRANT EXECUTE ON FUNCTION platform.current_app() TO {ROLE}")
    _x(f"GRANT SELECT ON platform.app_installation TO {ROLE}")

    _x(_REVOKE_PROVIDER_SCHEMA)
    # Named tables owned by the migration role only (no ALL ... IN SCHEMA outside the new one).
    _x(revoke_provider_access_sql(SCHEMA, tables=(*TABLES, VERSION_TABLE)))


def downgrade() -> None:
    context = op.get_context()
    attrs = context.config.attributes if context.config is not None else {}

    for table in reversed(TABLES):
        _x(f"DROP TABLE IF EXISTS {SCHEMA}.{table}")
    _x(_REVOKE_PLATFORM_GRANTS)
    # The schema stays: it holds the version table. Roles are cluster-level and shared.
    if attrs.get("zogo_drop_roles", False):
        _x(f"DROP ROLE IF EXISTS {ROLE}")
