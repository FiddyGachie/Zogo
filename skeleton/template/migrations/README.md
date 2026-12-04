# {{app_title}} migrations

The in-memory repository works with no database. Add this tree when you need persistence.
The reference implementation is `apps/status-desk/domain/` (`alembic.ini`, `migrations/env.py`,
`migrations/versions/0001_status_desk_schema.py`). Read it before writing your own.

## Rules

- A separate Alembic tree with its own version table `alembic_version_{{app_id}}` in schema
  `app_{{app_id}}`. It runs after the root tree (`alembic upgrade head` at the repo root).
- The tree connects with `ZOGO_MIGRATION_DATABASE_URL` only. Never use
  `ZOGO_DATABASE_URL_{{APP_ID}}`: that is the runtime URL of the restricted role
  `zogo_app_{{app_id}}`, which owns nothing.
- Do not edit the root tree or another app's tree.

## Create the first revision

1. Copy `apps/status-desk/domain/migrations/env.py` to `migrations/env.py` here. Replace the
   schema, version table, password variable (`ZOGO_DB_PASSWORD_{{APP_ID}}`) and log label. The
   password helpers in `platform_core.db.migrations_support` are specific to Status Desk, so
   adapt or drop that part.
2. Create `migrations/versions/0001_{{app_id}}_schema.py` with `revision = "0001_{{app_id}}"` and
   `down_revision = None`. Name later revisions `0002_{{app_id}}_<what>`; keep the id under 32
   characters (the version table column is `varchar(32)`).
3. In `upgrade()`, in this order:
   1. Check that `platform.current_tenant()`, `platform.current_app()` and
      `platform.app_installation` exist; fail with a clear message if not.
   2. `CREATE SCHEMA IF NOT EXISTS app_{{app_id}}`.
   3. Create role `zogo_app_{{app_id}}` as `NOLOGIN NOSUPERUSER NOBYPASSRLS NOCREATEDB
NOCREATEROLE NOINHERIT NOREPLICATION`. If it exists, alter only attributes that differ,
      and fail if a forbidden one stays set. Copy `_CREATE_ROLE` from Status Desk.
   4. Create the tables, then enable RLS, then grant.
4. Preview without a database:
   `alembic -c apps/<app>/domain/migrations/alembic.ini upgrade head --sql`
   (set `ZOGO_MIGRATION_DATABASE_URL` to a dummy URL first).

## Row-level security pattern

Every tenant-owned table carries `tenant_id uuid NOT NULL` and `app_id text NOT NULL CHECK
(app_id = '{{app_id}}')`. Enable and force RLS, then add one policy that uses the platform
helper functions, not a session setting you invent:

```sql
CREATE TABLE app_{{app_id}}.item (
  item_id uuid PRIMARY KEY,
  tenant_id uuid NOT NULL,
  app_id text NOT NULL CHECK (app_id = '{{app_id}}'),
  name text NOT NULL CHECK (length(name) BETWEEN 1 AND 200),
  created_at timestamptz NOT NULL,
  UNIQUE (tenant_id, app_id, name)
);
ALTER TABLE app_{{app_id}}.item ENABLE ROW LEVEL SECURITY;
ALTER TABLE app_{{app_id}}.item FORCE ROW LEVEL SECURITY;
CREATE POLICY tenant_app_isolation ON app_{{app_id}}.item
  USING (tenant_id = platform.current_tenant() AND app_id = platform.current_app())
  WITH CHECK (tenant_id = platform.current_tenant() AND app_id = platform.current_app());
```

`platform.current_tenant()` and `platform.current_app()` are set by the platform for each
scoped transaction. Do not read `current_setting(...)` in a policy. Write a literal
`app_{{app_id}}.<table>` in each `CREATE TABLE`: the tenant-table registry check scans for it.

## Grants pattern

Grant the app role the least it needs, per table and per column. Start from nothing:

```sql
REVOKE ALL ON app_{{app_id}}.item FROM PUBLIC, zogo_app_{{app_id}};
GRANT USAGE ON SCHEMA app_{{app_id}} TO zogo_app_{{app_id}};
GRANT SELECT, INSERT ON app_{{app_id}}.item TO zogo_app_{{app_id}};
-- GRANT UPDATE (name) ON app_{{app_id}}.item TO zogo_app_{{app_id}};   -- column-level, only if needed
-- Never grant DELETE or TRUNCATE without a written reason.

-- What RLS and the installation check need:
GRANT USAGE ON SCHEMA platform TO zogo_app_{{app_id}};
GRANT EXECUTE ON FUNCTION platform.current_tenant() TO zogo_app_{{app_id}};
GRANT EXECUTE ON FUNCTION platform.current_app() TO zogo_app_{{app_id}};
GRANT SELECT ON platform.app_installation TO zogo_app_{{app_id}};
```

Finish with `revoke_provider_access_sql(...)` from `platform_core.db.migrations_support` so
Supabase API roles (`anon`, `authenticated`, `service_role`) cannot reach the schema.

## Installing the app for a tenant (seed)

There is no `apps` table. An app is available to a tenant when a row exists in
`platform.app_installation (id, tenant_id, app_id)`; the API only serves an app the tenant has
installed. Insert it idempotently and only in `local` and `test` for demo data:

```sql
INSERT INTO platform.app_installation (id, tenant_id, app_id)
VALUES (:id, :tenant_id, '{{app_id}}') ON CONFLICT DO NOTHING;
```

Run it under the `zogo_platform` role scoped to the tenant, as
`platform_core.seed.runner` does. The platform demo seed lists only `cloud` and `home`; do not
edit it. Keep your own seed step in your domain.

## Downgrade requirements

Every revision must be reversible and tested with `downgrade --sql`:

- Drop the tables this revision created, in reverse order.
- Revoke the grants this revision added; guard each `REVOKE` so a missing role or object does
  not fail.
- Keep the schema (it holds the version table). Drop the role only when
  `ZOGO_MIGRATION_DROP_ROLES=1`.
- Never drop or alter objects another revision, the root tree or another app owns.
