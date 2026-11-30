"""Platform foundation: schemas, roles, tenant tables, forced RLS, identity lookup.

Revision ID: platform_0001
Revises:
Create Date: 2026-01-01

Ownership: every object is owned by the connecting migration role (``zogo_migrator`` in the
design; ``postgres`` on Supabase). That role is never created here and is never an app role.

Roles are cluster-level. Creation is idempotent: an existing role is read from pg_roles and
only attributes that differ from the wanted values (NOSUPERUSER NOBYPASSRLS NOCREATEDB
NOCREATEROLE NOINHERIT NOREPLICATION) are altered, because PostgreSQL 16+ rejects the
SUPERUSER, REPLICATION and BYPASSRLS keywords from a non-superuser even when
unchanged. An attribute that cannot be removed fails the migration.
Downgrade never drops or alters roles unless ``ZOGO_MIGRATION_DROP_ROLES=1``. No password is in
this file: passwords come from ``ZOGO_DB_PASSWORD_*`` through ``migrations/env.py``.
"""

from __future__ import annotations

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from platform_core.db.migrations_support import apply_role_passwords

revision: str = "platform_0001"
down_revision: str | None = None
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

_ROLES = "ARRAY['zogo_platform','zogo_app_cloud','zogo_app_home','zogo_identity_lookup']"

_CREATE_ROLES = """
DO $zogo$
DECLARE
  r text;
  rec pg_roles%ROWTYPE;
  attr text;
  fix text;
BEGIN
  FOREACH r IN ARRAY __ROLES__ LOOP
    SELECT * INTO rec FROM pg_roles WHERE rolname = r;
    IF NOT FOUND THEN
      EXECUTE format('CREATE ROLE %I NOLOGIN NOSUPERUSER NOBYPASSRLS NOCREATEDB NOCREATEROLE
        NOINHERIT NOREPLICATION', r);
    ELSE
      -- PostgreSQL 16+ forbids a non-superuser from naming SUPERUSER, REPLICATION or BYPASSRLS
      -- in a role change even when the value is unchanged. Change only attributes that differ.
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
          EXECUTE format('ALTER ROLE %I %s', r, fix);
        EXCEPTION WHEN insufficient_privilege THEN
          RAISE EXCEPTION
            'ZOGO role % has attribute % and the migration role cannot remove it; '
            'remove it as a privileged role and re-run',
            r, attr USING ERRCODE = 'insufficient_privilege';
        END;
      END LOOP;
    END IF;
  END LOOP;
END
$zogo$
"""

# Lets the migration role SET ROLE to each app role (needed to change the function owner and for
# privilege tests). No-op for superusers and for roles it can already SET to.
_GRANT_SET = """
DO $zogo$
DECLARE
  r text;
  can_set boolean;
BEGIN
  FOREACH r IN ARRAY __ROLES__ LOOP
    IF current_setting('server_version_num')::int >= 160000 THEN
      can_set := pg_has_role(current_user, r, 'SET');
    ELSE
      can_set := pg_has_role(current_user, r, 'MEMBER');
    END IF;
    IF NOT can_set THEN
      BEGIN
        IF current_setting('server_version_num')::int >= 160000 THEN
          EXECUTE format('GRANT %I TO %I WITH INHERIT FALSE, SET TRUE', r, current_user);
        ELSE
          EXECUTE format('GRANT %I TO %I', r, current_user);
        END IF;
      EXCEPTION WHEN insufficient_privilege THEN
        RAISE EXCEPTION
          'migration role % cannot be granted membership in existing ZOGO role %',
          current_user, r USING ERRCODE = 'insufficient_privilege';
      END;
    END IF;
  END LOOP;
END
$zogo$
"""

_SCHEMAS = """
CREATE SCHEMA platform;
CREATE SCHEMA app_cloud;
CREATE SCHEMA app_home;
REVOKE ALL ON SCHEMA platform, app_cloud, app_home FROM PUBLIC;
"""

_TABLES = """
CREATE TABLE platform.tenant (
  id uuid PRIMARY KEY,
  name text NOT NULL CHECK (length(name) BETWEEN 1 AND 200),
  is_demo boolean NOT NULL DEFAULT false,
  created_at timestamptz NOT NULL DEFAULT now()
);
CREATE TABLE platform.membership (
  id uuid PRIMARY KEY,
  tenant_id uuid NOT NULL REFERENCES platform.tenant (id) ON DELETE CASCADE,
  subject text NOT NULL,
  issuer text NOT NULL,
  role text NOT NULL CHECK (role IN ('owner', 'admin', 'member', 'viewer')),
  created_at timestamptz NOT NULL DEFAULT now(),
  CONSTRAINT membership_identity_key UNIQUE (tenant_id, issuer, subject)
);
CREATE INDEX membership_issuer_subject_idx ON platform.membership (issuer, subject);
CREATE TABLE platform.app_installation (
  id uuid PRIMARY KEY,
  tenant_id uuid NOT NULL REFERENCES platform.tenant (id) ON DELETE CASCADE,
  app_id text NOT NULL CHECK (app_id ~ '^[a-z][a-z0-9_]{2,31}$'),
  installed_at timestamptz NOT NULL DEFAULT now(),
  CONSTRAINT app_installation_tenant_app_key UNIQUE (tenant_id, app_id)
);
CREATE TABLE platform.audit_event (
  id uuid PRIMARY KEY,
  tenant_id uuid NOT NULL REFERENCES platform.tenant (id),
  actor_subject text NOT NULL,
  action text NOT NULL,
  target_id text NOT NULL,
  correlation_id text NOT NULL,
  occurred_at timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX audit_event_tenant_occurred_idx ON platform.audit_event (tenant_id, occurred_at);
"""

_CURRENT_TENANT = """
CREATE FUNCTION platform.current_tenant() RETURNS uuid
LANGUAGE sql STABLE PARALLEL SAFE
AS $fn$
  SELECT NULLIF(current_setting('zogo.tenant_id', true), '')::uuid
$fn$;
REVOKE ALL ON FUNCTION platform.current_tenant() FROM PUBLIC;
GRANT EXECUTE ON FUNCTION platform.current_tenant()
  TO zogo_platform, zogo_app_cloud, zogo_app_home, zogo_identity_lookup;
"""

_RLS = """
ALTER TABLE platform.tenant ENABLE ROW LEVEL SECURITY;
ALTER TABLE platform.tenant FORCE ROW LEVEL SECURITY;
CREATE POLICY tenant_isolation ON platform.tenant
  USING (id = platform.current_tenant())
  WITH CHECK (id = platform.current_tenant());

ALTER TABLE platform.membership ENABLE ROW LEVEL SECURITY;
ALTER TABLE platform.membership FORCE ROW LEVEL SECURITY;
CREATE POLICY tenant_isolation ON platform.membership
  USING (tenant_id = platform.current_tenant())
  WITH CHECK (tenant_id = platform.current_tenant());

ALTER TABLE platform.app_installation ENABLE ROW LEVEL SECURITY;
ALTER TABLE platform.app_installation FORCE ROW LEVEL SECURITY;
CREATE POLICY tenant_isolation ON platform.app_installation
  USING (tenant_id = platform.current_tenant())
  WITH CHECK (tenant_id = platform.current_tenant());

ALTER TABLE platform.audit_event ENABLE ROW LEVEL SECURITY;
ALTER TABLE platform.audit_event FORCE ROW LEVEL SECURITY;
CREATE POLICY tenant_isolation ON platform.audit_event
  USING (tenant_id = platform.current_tenant())
  WITH CHECK (tenant_id = platform.current_tenant());

CREATE POLICY identity_lookup_read ON platform.membership
  FOR SELECT TO zogo_identity_lookup USING (true);
CREATE POLICY identity_lookup_read ON platform.tenant
  FOR SELECT TO zogo_identity_lookup USING (true);
"""

_GRANTS = """
REVOKE ALL ON ALL TABLES IN SCHEMA platform, app_cloud, app_home FROM PUBLIC;

GRANT USAGE ON SCHEMA platform TO zogo_platform, zogo_app_cloud, zogo_app_home,
  zogo_identity_lookup;
GRANT SELECT, INSERT, UPDATE, DELETE
  ON platform.tenant, platform.membership, platform.app_installation TO zogo_platform;
GRANT SELECT, INSERT ON platform.audit_event TO zogo_platform;

GRANT SELECT ON platform.app_installation TO zogo_app_cloud, zogo_app_home;

GRANT USAGE ON SCHEMA app_cloud TO zogo_app_cloud;
GRANT USAGE ON SCHEMA app_home TO zogo_app_home;
ALTER DEFAULT PRIVILEGES FOR ROLE CURRENT_USER IN SCHEMA app_cloud
  GRANT SELECT, INSERT, UPDATE, DELETE ON TABLES TO zogo_app_cloud;
ALTER DEFAULT PRIVILEGES FOR ROLE CURRENT_USER IN SCHEMA app_cloud
  GRANT USAGE, SELECT ON SEQUENCES TO zogo_app_cloud;
ALTER DEFAULT PRIVILEGES FOR ROLE CURRENT_USER IN SCHEMA app_home
  GRANT SELECT, INSERT, UPDATE, DELETE ON TABLES TO zogo_app_home;
ALTER DEFAULT PRIVILEGES FOR ROLE CURRENT_USER IN SCHEMA app_home
  GRANT USAGE, SELECT ON SEQUENCES TO zogo_app_home;

GRANT SELECT (tenant_id, issuer, subject, role) ON platform.membership
  TO zogo_identity_lookup;
GRANT SELECT (id, name) ON platform.tenant TO zogo_identity_lookup;
"""

_LOOKUP_FUNCTION = """
CREATE FUNCTION platform.memberships_for_subject(p_issuer text, p_subject text)
RETURNS TABLE (tenant_id uuid, tenant_name text, role text)
LANGUAGE sql STABLE SECURITY DEFINER SET search_path = platform, pg_temp
AS $fn$
  SELECT m.tenant_id, t.name, m.role
  FROM platform.membership AS m
  JOIN platform.tenant AS t ON t.id = m.tenant_id
  WHERE m.issuer = p_issuer AND m.subject = p_subject
  ORDER BY m.tenant_id
$fn$;
REVOKE ALL ON FUNCTION platform.memberships_for_subject(text, text) FROM PUBLIC;
GRANT EXECUTE ON FUNCTION platform.memberships_for_subject(text, text) TO zogo_platform;
"""

# Runs only after every provider/PUBLIC revoke: once the owner changes, the migration role is
# neither owner nor grant-option holder on the function and could no longer REVOKE on it.
_CHANGE_LOOKUP_OWNER = """
GRANT CREATE ON SCHEMA platform TO zogo_identity_lookup;
ALTER FUNCTION platform.memberships_for_subject(text, text) OWNER TO zogo_identity_lookup;
REVOKE CREATE ON SCHEMA platform FROM zogo_identity_lookup;
"""

# Provider API roles (Supabase) must never reach these schemas. Only acts when they exist.
_REVOKE_PROVIDER_ROLES = """
DO $zogo$
DECLARE
  r text;
BEGIN
  FOREACH r IN ARRAY ARRAY['anon', 'authenticated', 'service_role'] LOOP
    IF EXISTS (SELECT 1 FROM pg_roles WHERE rolname = r) THEN
      EXECUTE format('REVOKE ALL ON SCHEMA platform, app_cloud, app_home FROM %I', r);
      EXECUTE format('REVOKE ALL ON ALL TABLES IN SCHEMA platform, app_cloud, app_home FROM %I', r);
      EXECUTE format('REVOKE ALL ON ALL SEQUENCES IN SCHEMA platform, app_cloud, app_home
        FROM %I', r);
      EXECUTE format('REVOKE ALL ON ALL FUNCTIONS IN SCHEMA platform, app_cloud, app_home
        FROM %I', r);
      -- Schema-scoped defaults only; never touches public or provider schemas.
      EXECUTE format('ALTER DEFAULT PRIVILEGES FOR ROLE %I
        IN SCHEMA platform, app_cloud, app_home REVOKE ALL ON TABLES FROM %I', current_user, r);
      EXECUTE format('ALTER DEFAULT PRIVILEGES FOR ROLE %I
        IN SCHEMA platform, app_cloud, app_home REVOKE ALL ON SEQUENCES FROM %I', current_user, r);
      EXECUTE format('ALTER DEFAULT PRIVILEGES FOR ROLE %I
        IN SCHEMA platform, app_cloud, app_home REVOKE ALL ON FUNCTIONS FROM %I', current_user, r);
    END IF;
  END LOOP;
END
$zogo$
"""

# The function is owned by zogo_identity_lookup after upgrade. Dropping needs its owner, so run the
# drop as that role (SET ROLE is granted in upgrade), then reset. Plain DROP when we still own it.
_DROP_LOOKUP_FUNCTION = """
DO $zogo$
DECLARE
  owner_name text;
BEGIN
  SELECT pg_get_userbyid(p.proowner) INTO owner_name
  FROM pg_proc AS p
  WHERE p.oid = to_regprocedure('platform.memberships_for_subject(text, text)');
  IF owner_name IS NULL THEN
    RETURN;
  END IF;
  IF owner_name <> current_user THEN
    EXECUTE format('SET LOCAL ROLE %I', owner_name);
  END IF;
  DROP FUNCTION platform.memberships_for_subject(text, text);
  RESET ROLE;
END
$zogo$
"""

_DROP_OBJECTS = """
DROP TABLE IF EXISTS platform.audit_event;
DROP TABLE IF EXISTS platform.app_installation;
DROP TABLE IF EXISTS platform.membership;
DROP TABLE IF EXISTS platform.tenant;
DROP FUNCTION IF EXISTS platform.current_tenant();
"""

# No CASCADE: anything still in a ZOGO schema after the drops above was left by a later revision
# or a failed run. Name it and stop, so the problem is visible instead of silently destroyed.
_ASSERT_SCHEMAS_EMPTY = """
DO $zogo$
DECLARE
  leftovers text;
BEGIN
  SELECT string_agg(item, ', ' ORDER BY item) INTO leftovers FROM (
    SELECT n.nspname::text || '.' || c.relname::text || ' (' ||
      CASE c.relkind WHEN 'r' THEN 'table' WHEN 'p' THEN 'table' WHEN 'v' THEN 'view'
        WHEN 'm' THEN 'materialized view' WHEN 'S' THEN 'sequence' WHEN 'f' THEN 'foreign table'
        WHEN 'c' THEN 'composite type' ELSE c.relkind::text END || ')' AS item
    FROM pg_class AS c JOIN pg_namespace AS n ON n.oid = c.relnamespace
    WHERE n.nspname IN ('app_home', 'app_cloud', 'platform')
      AND c.relkind IN ('r', 'p', 'v', 'm', 'S', 'f', 'c')
    UNION ALL
    SELECT n.nspname::text || '.' || p.proname::text || '(' ||
      pg_get_function_identity_arguments(p.oid) || ') (function)'
    FROM pg_proc AS p JOIN pg_namespace AS n ON n.oid = p.pronamespace
    WHERE n.nspname IN ('app_home', 'app_cloud', 'platform')
    UNION ALL
    SELECT n.nspname::text || '.' || t.typname::text || ' (type)'
    FROM pg_type AS t JOIN pg_namespace AS n ON n.oid = t.typnamespace
    WHERE n.nspname IN ('app_home', 'app_cloud', 'platform')
      AND t.typrelid = 0 AND t.typcategory <> 'A'
  ) AS found;
  IF leftovers IS NOT NULL THEN
    RAISE EXCEPTION
      'platform_0001 downgrade: objects remain in ZOGO schemas and will not be dropped: %. '
      'Drop them (or run scripts/reset_test_database.py on a test database) and retry.',
      leftovers USING ERRCODE = 'dependent_objects_still_exist';
  END IF;
END
$zogo$
"""

_DROP_SCHEMAS = """
DROP SCHEMA IF EXISTS app_home;
DROP SCHEMA IF EXISTS app_cloud;
DROP SCHEMA IF EXISTS platform;
"""


def _run(sql: str) -> None:
    for statement in _split(sql.replace("__ROLES__", _ROLES)):
        op.execute(sa.text(statement))


def _split(sql: str) -> list[str]:
    """Split on ';' at top level, keeping ``$tag$ ... $tag$`` bodies whole."""
    statements: list[str] = []
    buf: list[str] = []
    tag: str | None = None
    i = 0
    while i < len(sql):
        if sql[i] == "$":
            end = sql.find("$", i + 1)
            candidate = sql[i : end + 1] if end != -1 else ""
            if end != -1 and (candidate == "$$" or candidate[1:-1].replace("_", "a").isalnum()):
                if tag is None:
                    tag = candidate
                elif tag == candidate:
                    tag = None
                buf.append(candidate)
                i = end + 1
                continue
        if sql[i] == ";" and tag is None:
            text_ = "".join(buf).strip()
            if text_:
                statements.append(text_)
            buf = []
        else:
            buf.append(sql[i])
        i += 1
    tail = "".join(buf).strip()
    if tail:
        statements.append(tail)
    return statements


def upgrade() -> None:
    context = op.get_context()
    attrs = context.config.attributes if context.config is not None else {}

    _run(_CREATE_ROLES)
    _run(_GRANT_SET)

    passwords: dict[str, str] = attrs.get("zogo_role_passwords", {})
    if context.as_sql:
        op.execute(sa.text("-- role passwords are applied only by an online upgrade"))
    elif passwords:
        apply_role_passwords(op.get_bind(), passwords)

    _run(_SCHEMAS)
    _run(_TABLES)
    _run(_CURRENT_TENANT)
    _run(_RLS)
    _run(_GRANTS)
    _run(_LOOKUP_FUNCTION)
    _run(_REVOKE_PROVIDER_ROLES)
    _run(_CHANGE_LOOKUP_OWNER)


def downgrade() -> None:
    context = op.get_context()
    attrs = context.config.attributes if context.config is not None else {}

    _run(_DROP_LOOKUP_FUNCTION)
    _run(_DROP_OBJECTS)
    _run(_ASSERT_SCHEMAS_EMPTY)
    _run(_DROP_SCHEMAS)
    if attrs.get("zogo_drop_roles", False):
        op.execute(
            sa.text(
                "DROP ROLE IF EXISTS zogo_identity_lookup, zogo_platform, "
                "zogo_app_cloud, zogo_app_home"
            )
        )
