# Database migrations, roles and URLs

Applies to migration `platform_0001` (task 4.2). Works on a local PostgreSQL 15+ and on hosted
Supabase Postgres 17 (session pooler, port 5432).

## Roles

| Role                                                             | Created by migration      | Login                                      | Purpose                                             |
| ---------------------------------------------------------------- | ------------------------- | ------------------------------------------ | --------------------------------------------------- |
| migration role (`zogo_migrator` locally, `postgres` on Supabase) | no, it must already exist | yes                                        | runs Alembic, owns every object. Never an app role. |
| `zogo_platform`                                                  | yes                       | only if `ZOGO_DB_PASSWORD_PLATFORM` is set | API platform role                                   |
| `zogo_app_cloud`                                                 | yes                       | only if `ZOGO_DB_PASSWORD_CLOUD` is set    | Cloud app role                                      |
| `zogo_app_home`                                                  | yes                       | only if `ZOGO_DB_PASSWORD_HOME` is set     | Home app role                                       |
| `zogo_identity_lookup`                                           | yes                       | never (`NOLOGIN`)                          | owns `platform.memberships_for_subject` only        |
| `zogo_app_status_desk`                                           | yes, by the Status Desk tree | only if `ZOGO_DB_PASSWORD_STATUS_DESK` is non-blank | Status Desk app role (schema `app_status_desk`) |

All four are `NOSUPERUSER NOBYPASSRLS NOCREATEDB NOCREATEROLE NOINHERIT NOREPLICATION`.

The migration role also receives membership (`INHERIT FALSE, SET TRUE` on PG16+) in the four roles,
so it can `SET ROLE` to them for the function owner change and for privilege tests. Skipped for
superusers.

## Passwords

Set before `alembic upgrade head`, in the shell or in `.env` (never committed):

```text
ZOGO_DB_PASSWORD_PLATFORM, ZOGO_DB_PASSWORD_CLOUD, ZOGO_DB_PASSWORD_HOME
```

A role whose variable is set gets `LOGIN PASSWORD`. A role whose variable is unset keeps its
current login state (new roles are `NOLOGIN`). The password is a bound `set_config` parameter
consumed by a server-side `DO` block. It is not in migration files, generated SQL (`--sql` prints
a comment only) or error messages (`hide_parameters=True`). Passwords are applied only
when a revision runs. `upgrade head` at head does nothing, so to rotate a password use `ALTER ROLE`
directly (or a future revision).

## Role URLs

A role URL is the migration URL with the user swapped. On a Supabase session pooler the user is
usually `<role>.<project-ref>` (for example migration user `postgres.abcdref` gives
`zogo_platform.abcdref`). On local PostgreSQL it is just `<role>`. Do not assume: confirm by
connecting once. `uv run python scripts/derive_role_urls.py` prints proposals with a
`<password>` placeholder and never a real password.

Variables: `ZOGO_DATABASE_URL` (zogo_platform), `ZOGO_DATABASE_URL_CLOUD`,
`ZOGO_DATABASE_URL_HOME`, `ZOGO_DATABASE_URL_STATUS_DESK` (zogo_app_status_desk).

## Version table

The Alembic version table is `zogo_migrations.alembic_version`. The migration never writes to
`public`, `auth`, `extensions`, `graphql`, `graphql_public`, `pgbouncer`, `realtime`, `storage` or
`vault`. The schema `zogo_migrations` is intentionally not removed by `downgrade base`.

## Commands

```text
uv run alembic upgrade head
uv run alembic downgrade base
uv run alembic upgrade head --sql      # offline SQL, needs a dummy ZOGO_MIGRATION_DATABASE_URL
```

## Downgrade and shared roles

Roles are cluster-level and may serve other databases. `downgrade base` drops the three schemas
(restrict, so it fails if a later spec's objects remain), the tables and both functions. It does
not alter, de-login or drop any role, and it leaves the password in place. To also drop the
roles, set `ZOGO_MIGRATION_DROP_ROLES=1` for that command; it fails if the roles are still used
in another database of the cluster.

## Provider notes

If `anon`, `authenticated` or `service_role` exist, the migration revokes all their privileges on
the three new schemas (schemas, tables, sequences, functions). Supabase may auto-grant to these
roles through `ALTER DEFAULT PRIVILEGES` for objects created by `postgres`, so the revoke runs
after the objects exist.

Order matters: all PUBLIC and provider revokes on functions run while the migration role still
owns them, and only then is `platform.memberships_for_subject` re-owned by
`zogo_identity_lookup`. After the owner change the migration role holds no grant option on it, and
`REVOKE` fails with `permission denied for function`.

The migration also revokes schema-scoped default privileges (`IN SCHEMA platform, app_cloud,
app_home`) for these roles. Global defaults and the `public` and provider schemas are never
changed. A schema-scoped revoke cannot undo a global default, so a later migration that creates
objects in these schemas must repeat the post-creation revoke.

Downgrade drops the lookup function under `SET LOCAL ROLE <owner>` (the migration role is granted
`SET` on the app roles), then `RESET ROLE`.

## Integration tests

`tests/integration/test_migration_integration.py` runs `downgrade base`. It needs
`ZOGO_TEST_DATABASE_URL`, `ZOGO_TEST_ADMIN_DATABASE_URL` (migration role URL) and
`ZOGO_ALLOW_DESTRUCTIVE_TESTS=1`, and refuses to run when non-demo tenants exist.

## `ZOGO_SKIP_DOTENV` is ignored outside offline unit tests

`alembic`, everything in `scripts/` and `tests/integration` always load the repo-root `.env`
(never overriding variables already set). If `ZOGO_SKIP_DOTENV` is set in the shell, they ignore it
and print one stderr line naming the variable (never its value). Only a pytest run whose paths are
all under `tests/unit` honors it. Do not set it in a shared shell; scope it to one command, for
example `cmd /c "set ZOGO_SKIP_DOTENV=1&& uv run pytest tests/unit -q"`. If `ZOGO_MIGRATION_DATABASE_URL`
is reported as not set, run `Remove-Item Env:ZOGO_SKIP_DOTENV -ErrorAction SilentlyContinue`.

## Status Desk tree

Status Desk has its own Alembic tree (`apps/status-desk/domain/alembic.ini`, version table
`app_status_desk.alembic_version_status_desk`). Run it after the root tree:

```text
uv run alembic -c apps/status-desk/domain/alembic.ini upgrade head
```

`pnpm dev:migrate` runs both. It connects with `ZOGO_MIGRATION_DATABASE_URL` (never an app URL),
honours `ZOGO_MIGRATION_LOCK_TIMEOUT_MS` and `ZOGO_MIGRATION_STATEMENT_TIMEOUT_MS`, and creates
`zogo_app_status_desk` with the same attribute rules as the root roles. `LOGIN PASSWORD` is applied
only when `ZOGO_DB_PASSWORD_STATUS_DESK` is non-blank. The tables `component` and `notice` carry
`tenant_id` and `app_id = 'status_desk'`, with forced RLS (`tenant_app_isolation`). The role gets
`SELECT, INSERT` plus `UPDATE (name, status, updated_at)` on `component` and `SELECT, INSERT` on
`notice`, and Supabase roles are revoked. Downgrade drops the two tables and revokes the grants. It
keeps the schema and the role unless `ZOGO_MIGRATION_DROP_ROLES=1`.
