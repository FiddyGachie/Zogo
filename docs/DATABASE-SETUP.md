# Database setup: local PostgreSQL and Supabase

This guide takes you from no database to a migrated, seeded database that the ZOGO API, worker and
tests can use. It covers two options: PostgreSQL on your own machine (Option A) and a hosted Supabase
project (Option B). Pick one.

It describes how to set things up. For the design (role grants, revision history, provider notes)
read [DATABASE.md](DATABASE.md). To run the apps after the database is ready, continue with
[APP-SETUP.md](APP-SETUP.md).

Every password, host and project reference below is a placeholder such as `<password>`. Never put a
real value in a document, a commit, a chat or a log.

## 1. How ZOGO uses PostgreSQL

ZOGO uses one database with several schemas and several roles.

**Schemas** (created by the migrations):

| Schema            | Holds                                                                                                        |
| ----------------- | ------------------------------------------------------------------------------------------------------------ |
| `platform`        | tenants, memberships, app installations, missions, approvals, audit events, dispatch functions               |
| `app_cloud`       | ZOGO Cloud tables                                                                                            |
| `app_home`        | ZOGO Home tables                                                                                             |
| `app_status_desk` | Status Desk tables (own migration tree)                                                                      |
| `zogo_migrations` | the Alembic version table `alembic_version` (Status Desk uses `app_status_desk.alembic_version_status_desk`) |

**Roles.** The migrations create these roles. All of them are `NOSUPERUSER NOBYPASSRLS NOCREATEDB
NOCREATEROLE NOINHERIT NOREPLICATION`.

| Role                   | Login                                            | Used by                                                                                                       |
| ---------------------- | ------------------------------------------------ | ------------------------------------------------------------------------------------------------------------- |
| `zogo_platform`        | when `ZOGO_DB_PASSWORD_PLATFORM` is set          | API and worker platform connection (`ZOGO_DATABASE_URL`). The seed also switches to it with `SET LOCAL ROLE`. |
| `zogo_app_cloud`       | when `ZOGO_DB_PASSWORD_CLOUD` is set             | API and worker, Cloud app connection (`ZOGO_DATABASE_URL_CLOUD`)                                              |
| `zogo_app_home`        | when `ZOGO_DB_PASSWORD_HOME` is set              | API and worker, Home app connection (`ZOGO_DATABASE_URL_HOME`)                                                |
| `zogo_app_status_desk` | when `ZOGO_DB_PASSWORD_STATUS_DESK` is non-blank | API and worker, Status Desk connection (`ZOGO_DATABASE_URL_STATUS_DESK`). Created by the Status Desk tree.    |
| `zogo_identity_lookup` | never (`NOLOGIN`)                                | owns the function `platform.memberships_for_subject`                                                          |
| `zogo_dispatcher`      | never (`NOLOGIN`)                                | owns the dispatch functions `platform.claim_dispatch` and `platform.due_missions`                             |

A role without a password variable stays `NOLOGIN`, and its URL cannot connect.

**The migration role** is a separate role that you create yourself (Option A) or that the provider
gives you (`postgres` on Supabase). It is not created by a migration. It runs Alembic, owns every
object, runs the seed (which then does `SET LOCAL ROLE zogo_platform`) and runs the test-database
reset script. Its URL is `ZOGO_MIGRATION_DATABASE_URL`.

**Which process uses which role**

| Process                                                                        | Connects as                                                                                  |
| ------------------------------------------------------------------------------ | -------------------------------------------------------------------------------------------- |
| API (`zogo_api.main:create_app_from_env`)                                      | `zogo_platform` plus one app role per installed app                                          |
| Mission worker (`zogo-mission-worker`)                                         | the same roles as the API                                                                    |
| Alembic, `pnpm dev:migrate`, `pnpm dev:seed`, `scripts/reset_test_database.py` | the migration role only                                                                      |
| Integration tests                                                              | `ZOGO_TEST_DATABASE_URL` (platform role) and `ZOGO_TEST_ADMIN_DATABASE_URL` (migration role) |

**Why the migration role must never be an app role.** The migration role has `BYPASSRLS` (and owns
the tables). Every tenant table uses `ENABLE` plus `FORCE ROW LEVEL SECURITY`, so ordinary owners are
filtered by the policies, but a role with `BYPASSRLS` or `SUPERUSER` ignores them, even when RLS is
forced. At startup the API and the worker check the connected role of every engine (`platform_core.db.guard`).
If the role is a superuser, has `BYPASSRLS`, or owns a relation in `platform` or any `app_*` schema,
the process logs `privileged_database_role: ...` and exits with status 1. Pointing
`ZOGO_DATABASE_URL` at the admin role therefore stops the API instead of silently disabling tenant
isolation.

**Forced RLS with transaction-local settings.** Tenant policies compare a row's `tenant_id` with
`platform.current_tenant()`, which reads the setting `zogo.tenant_id`. The code sets it inside each
transaction (`set_config(..., true)`, the transaction-local form), so the scope ends with the
transaction and cannot leak to the next user of a pooled connection.

## 2. Passwords and keys

Generate secrets locally. Do not reuse them across environments.

Role passwords. `token_urlsafe` uses only letters, digits, `-` and `_`, so the value never needs
percent-encoding in a URL.

```powershell
uv run python -c "import secrets; print(secrets.token_urlsafe(32))"
```

Run it once per variable and keep each result for step 4. The same command works on Linux and macOS.

Variables that take a generated password (check `.env.example` and `apps/*/domain/env.example` for the
current list):

| Variable                       | Role it sets the password of |
| ------------------------------ | ---------------------------- |
| `ZOGO_DB_PASSWORD_PLATFORM`    | `zogo_platform`              |
| `ZOGO_DB_PASSWORD_CLOUD`       | `zogo_app_cloud`             |
| `ZOGO_DB_PASSWORD_HOME`        | `zogo_app_home`              |
| `ZOGO_DB_PASSWORD_STATUS_DESK` | `zogo_app_status_desk`       |

For local dev, `scripts/dev.py` builds each app role URL from `ZOGO_MIGRATION_DATABASE_URL` and these
passwords, so leave the role URLs out of `.env`. If you set a role URL, its password must equal the
matching value here (`dev.py` fails otherwise). Never set one to an empty value.

The Cloud fingerprint key. Cloud refuses to start unless `ZOGO_CLOUD_SECRET_FINGERPRINT_KEY` is valid
base64 (validated in `apps/zogo-cloud/domain/zogo_cloud/settings.py`), and the template asks for at least 32 bytes.

```powershell
uv run python -c "import base64, secrets; print(base64.b64encode(secrets.token_bytes(32)).decode())"
```

## 3. Option A: local PostgreSQL 15 or newer

These steps use PostgreSQL 16 installed on Windows as the service `postgresql-x64-16`. Any version
15 or newer should work; the tested server versions are in [compatibility.md](compatibility.md).

1. Confirm the service is running.

   ```powershell
   Get-Service postgresql-x64-16
   ```

   If `Status` is not `Running`, start it from an elevated PowerShell:

   ```powershell
   Start-Service postgresql-x64-16
   ```

2. Open `psql` as the `postgres` superuser. The path below is the installer's default; adjust it if you
   installed elsewhere. Enter the password you chose during installation when asked.

   ```powershell
   & "C:\Program Files\PostgreSQL\16\bin\psql.exe" -U postgres -h localhost
   ```

   Linux:

   ```sh
   sudo -u postgres psql
   ```

   macOS with Homebrew (your superuser name may differ):

   ```sh
   psql postgres
   ```

3. In `psql`, create the migration role.

   ```sql
   CREATE ROLE zogo_admin LOGIN CREATEROLE BYPASSRLS NOSUPERUSER NOCREATEDB NOREPLICATION;
   ```

   | Attribute       | Why                                                                                                                                                                                                                 |
   | --------------- | ------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
   | `LOGIN`         | Alembic, the seed and the scripts connect as this role.                                                                                                                                                             |
   | `CREATEROLE`    | The migrations create and alter the `zogo_*` roles.                                                                                                                                                                 |
   | `BYPASSRLS`     | The migration role must read and write across tenants (for example the reset script's tenant count). Only a superuser can grant it, which is why you run this as `postgres`. It matches Supabase's `postgres` role. |
   | `NOSUPERUSER`   | The migration role does not need it, and the migrations are written and tested for a non-superuser.                                                                                                                 |
   | `NOCREATEDB`    | Not needed. You create the databases here, as `postgres`.                                                                                                                                                           |
   | `NOREPLICATION` | Not needed.                                                                                                                                                                                                         |

4. Set its password. `\password` prompts and does not echo or store the value in history.

   ```text
   \password zogo_admin
   ```

5. Create the database, owned by that role.

   ```sql
   CREATE DATABASE zogo OWNER zogo_admin;
   ```

   For the integration tests, create a second, disposable database. Do not run the tests against `zogo`.

   ```sql
   CREATE DATABASE zogo_test OWNER zogo_admin;
   ```

6. Leave `psql`.

   ```text
   \q
   ```

7. Continue with section 5 (`.env`). Your URLs will use host `localhost`, port `5432` and the plain
   role names (for example `zogo_platform`, with no `.<project-ref>` suffix).

The `zogo_*` roles are cluster-level: one set serves both `zogo` and `zogo_test`.

## 4. Option B: Supabase

1. Create a project used only for ZOGO. Do not reuse a project that holds other data. The reset script
   and the migration round-trip tests drop and recreate ZOGO's schemas.
2. Note the database password you set at creation. If it ever appeared in a chat, ticket, screenshot or
   commit, reset it in the dashboard now (Project Settings, Database) and use the new one.
3. In the dashboard, open **Connect** and copy the **Session pooler** connection string. Use port
   **5432**, not the transaction pooler on port 6543. The reasons:
   - The session pooler gives each client session a dedicated server connection, so session-level state
     behaves as it does on a direct connection. ZOGO's tests apply `SET statement_timeout` and other
     timeouts once per connection and rely on that (see `tests/integration_support.py`).
   - ZOGO does not configure the driver for transaction pooling (no `prepare_threshold` setting in
     `platform_core/db/engine.py`), and role switching (`SET LOCAL ROLE`) is part of the seed and the tests.
   - ZOGO's own tenant settings are transaction-local, so they would survive either pooler. That is not
     the reason to prefer session mode.
4. The user name has the form `postgres.<project-ref>`. The URL looks like this (copy the real host from
   the dashboard):

   ```text
   postgresql://postgres.<project-ref>:change-me@<pooler-host>:5432/postgres
   ```

   Here `change-me` stands for your database password.

   The `postgres` role on Supabase is not a superuser. It has `CREATEROLE` and `BYPASSRLS`, which is what
   the ZOGO migrations need from the migration role.

5. Percent-encode the password if it contains characters such as `@`, `:`, `/`, `#`, `?` or `%`. The
   command asks for the password without echoing it and prints the encoded form.

   ```powershell
   uv run python -c "import getpass, urllib.parse; print(urllib.parse.quote(getpass.getpass('Password: '), safe=''))"
   ```

   Linux and macOS use the same command. Generated passwords from section 2 need no encoding.

6. Put the encoded URL in `ZOGO_MIGRATION_DATABASE_URL` (section 5). For local dev that is all you
   need besides the `ZOGO_DB_PASSWORD_*` values: `dev.py` derives the app role URLs, keeping the
   `<role>.<project-ref>` user form on a pooler, and `pnpm dev` test-connects each role before it
   starts the API. To write the URLs out instead (staging, production), print proposals:

   ```powershell
   uv run python scripts/derive_role_urls.py
   ```

   It reads `ZOGO_MIGRATION_DATABASE_URL`, swaps the user to `<role>.<project-ref>` and prints one
   `ZOGO_DATABASE_URL...` line per role with the literal `<password>`. It also prints the matching password
   variable name. Replace `<password>` with the role's generated password. Confirm the form once by
   connecting, as the script says: it is a proposal.

7. Free-plan limits (rephrased, verify before relying on them): Supabase pauses free projects after about
   seven days of low activity, and an account can have two active free projects at a time. A paused project
   refuses connections until you restore it. See
   [Supabase: free project pausing](https://supabase.com/docs/guides/platform/free-project-pausing) and
   [Supabase pricing](https://supabase.com/pricing). _Content was rephrased for compliance with licensing restrictions._
   If the database pauses, follow [runbooks/database-paused.md](runbooks/database-paused.md).
8. Rotate any password that was ever shared. Change it in the dashboard, update `.env`, then update the
   role passwords (see the troubleshooting table for `ALTER ROLE`).

Supabase has one database per project. The integration tests and your dev data would share it, so give the
tests their own project, or leave the destructive round trips off (they are off by default, section 8).

## 5. The `.env` database section

Copy the template once, if you have not already.

```powershell
Copy-Item .env.example .env
```

```sh
cp .env.example .env
```

`.env` is read by Alembic, the scripts and the dev workflow. A variable already set in your shell wins over
`.env`, because the loader never overrides existing variables.

Variables for the database (names from `.env.example` and `apps/*/domain/env.example`):

| Variable                                                                                                       | Role / purpose                                                                    |
| -------------------------------------------------------------------------------------------------------------- | --------------------------------------------------------------------------------- |
| `ZOGO_MIGRATION_DATABASE_URL`                                                                                  | migration role. Alembic, seed, reset script. Required by `pnpm dev`.              |
| `ZOGO_DATABASE_URL`                                                                                            | `zogo_platform`. API and worker. Required.                                        |
| `ZOGO_DATABASE_URL_CLOUD`                                                                                      | `zogo_app_cloud`                                                                  |
| `ZOGO_DATABASE_URL_HOME`                                                                                       | `zogo_app_home`                                                                   |
| `ZOGO_DATABASE_URL_STATUS_DESK`                                                                                | `zogo_app_status_desk`                                                            |
| `ZOGO_DB_PASSWORD_PLATFORM`, `ZOGO_DB_PASSWORD_CLOUD`, `ZOGO_DB_PASSWORD_HOME`, `ZOGO_DB_PASSWORD_STATUS_DESK` | passwords the migrations set on the roles (section 2)                             |
| `ZOGO_TEST_DATABASE_URL`                                                                                       | platform role on the test database. Integration tests fail when it is unset.      |
| `ZOGO_TEST_ADMIN_DATABASE_URL`                                                                                 | migration role on the test database. Migration tests and DB-backed mission tests. |
| `ZOGO_ALLOW_DESTRUCTIVE_TESTS`                                                                                 | set to `1` to allow `downgrade base` and the reset script                         |
| `ZOGO_MIGRATION_LOCK_TIMEOUT_MS`, `ZOGO_MIGRATION_STATEMENT_TIMEOUT_MS`                                        | optional Alembic timeouts in whole milliseconds                                   |
| `ZOGO_MIGRATION_DROP_ROLES`                                                                                    | set to `1` so a downgrade also drops the `zogo_*` roles. Leave unset.             |

In the URL examples below, `change-me` stands for that role's password (the generated value from
section 2, percent-encoded if needed). Replace it and every `<...>` placeholder. Set the passwords before
the first migration.

Option A example:

```text
ZOGO_MIGRATION_DATABASE_URL=postgresql://zogo_admin:change-me@localhost:5432/zogo
ZOGO_DATABASE_URL=postgresql://zogo_platform:change-me@localhost:5432/zogo
ZOGO_DATABASE_URL_CLOUD=postgresql://zogo_app_cloud:change-me@localhost:5432/zogo
ZOGO_DATABASE_URL_HOME=postgresql://zogo_app_home:change-me@localhost:5432/zogo
ZOGO_DATABASE_URL_STATUS_DESK=postgresql://zogo_app_status_desk:change-me@localhost:5432/zogo
ZOGO_DB_PASSWORD_PLATFORM=<platform-password>
ZOGO_DB_PASSWORD_CLOUD=<cloud-password>
ZOGO_DB_PASSWORD_HOME=<home-password>
ZOGO_DB_PASSWORD_STATUS_DESK=<status-desk-password>
ZOGO_TEST_DATABASE_URL=postgresql://zogo_platform:change-me@localhost:5432/zogo_test
ZOGO_TEST_ADMIN_DATABASE_URL=postgresql://zogo_admin:change-me@localhost:5432/zogo_test
```

Option B example (`<role>.<project-ref>` user names, session pooler, port 5432):

```text
ZOGO_MIGRATION_DATABASE_URL=postgresql://postgres.<project-ref>:change-me@<pooler-host>:5432/postgres
ZOGO_DATABASE_URL=postgresql://zogo_platform.<project-ref>:change-me@<pooler-host>:5432/postgres
ZOGO_DATABASE_URL_CLOUD=postgresql://zogo_app_cloud.<project-ref>:change-me@<pooler-host>:5432/postgres
ZOGO_DATABASE_URL_HOME=postgresql://zogo_app_home.<project-ref>:change-me@<pooler-host>:5432/postgres
ZOGO_DATABASE_URL_STATUS_DESK=postgresql://zogo_app_status_desk.<project-ref>:change-me@<pooler-host>:5432/postgres
ZOGO_DB_PASSWORD_PLATFORM=<platform-password>
ZOGO_DB_PASSWORD_CLOUD=<cloud-password>
ZOGO_DB_PASSWORD_HOME=<home-password>
ZOGO_DB_PASSWORD_STATUS_DESK=<status-desk-password>
```

For tests on Supabase, set `ZOGO_TEST_DATABASE_URL` to the platform URL and `ZOGO_TEST_ADMIN_DATABASE_URL` to the
migration URL of the project you may reset.

`dev.py` also checks that each role URL's user name is the expected role (or `<role>.<anything>`), and
stops with the variable name if it is not.

## 6. Migrate and seed

Migrations connect with `ZOGO_MIGRATION_DATABASE_URL` only. `migrate`, `seed`, `start` and `check` in
`scripts/dev.py` refuse to run unless `ZOGO_ENV` is `local` or `test`.

1. Make sure `.env` has `ZOGO_ENV=local` and the passwords from section 2.
2. Run both migration trees. `pnpm dev:migrate` runs `alembic upgrade head` for the root tree, then
   `alembic -c <apps/*/domain/alembic.ini> upgrade head` for each domain tree (today, Status Desk).

   ```powershell
   pnpm dev:migrate
   ```

   Equivalent without pnpm:

   ```powershell
   uv run alembic upgrade head
   uv run alembic -c apps/status-desk/domain/alembic.ini upgrade head
   ```

   Logs: `build/dev/alembic.log` and `build/dev/alembic-status-desk.log`. Run the root tree first.

3. Check the revision. `current` connects to the database; `heads` reads the migration files only.

   ```powershell
   uv run alembic current
   uv run alembic heads
   uv run alembic -c apps/status-desk/domain/alembic.ini current
   uv run alembic -c apps/status-desk/domain/alembic.ini heads
   ```

   In the current code the root head is `mission_engine_0004` (chain: `platform_0001`, `platform_0002`,
   `mission_engine_0001`, `mission_engine_0002`, `cloud_security_0001`, `home_safety_0001`,
   `mission_engine_0003`, `mission_engine_0004`) and the Status Desk head is `0001_status_desk`. If you
   add a revision, these names change.

4. Seed the demo data. It is idempotent and refuses unless `ZOGO_ENV` is `local` or `test`.

   ```powershell
   pnpm dev:seed
   ```

   It creates:

   | Item                        | Values                                                                                      |
   | --------------------------- | ------------------------------------------------------------------------------------------- |
   | tenants                     | `tenant_alpha`, `tenant_beta` (both marked demo)                                            |
   | users (issuer `zogo-local`) | `alice` owner of alpha, `bob` member of alpha, `carol` owner of beta, `dave` member of both |
   | app installations           | `cloud` and `home` for each tenant (Status Desk is not installed by the seed)               |

   It prints `seed ok: created tenants=... memberships=... installations=...` with counts only. A second
   run prints zeros.

Passwords are applied only when a revision runs. If you add or change a `ZOGO_DB_PASSWORD_*` value after
the database is already at head, `upgrade head` does nothing. Set the password directly in `psql` as the
migration role:

```sql
ALTER ROLE zogo_platform LOGIN PASSWORD '<password>';
```

## 7. Resetting a test database

Use `scripts/reset_test_database.py` when `alembic downgrade base` cannot finish on a dirty test database.
It reads `ZOGO_MIGRATION_DATABASE_URL`, so point that variable at the test database for the session.

What it does: drops, with `CASCADE`, exactly these schemas: `platform`, `app_cloud`, `app_home`,
`app_status_desk`, `zogo_migrations`.

What it never does: touch Supabase schemas (`auth`, `storage`, `public` and the like), or drop or alter any
role. Roles are cluster-level and survive. Run `alembic upgrade head` afterwards.

It refuses unless all of these hold:

1. `ZOGO_ENV` is `test` or `local`.
2. `ZOGO_ALLOW_DESTRUCTIVE_TESTS=1`.
3. `platform.tenant`, if it exists, holds only demo tenants.
4. `ZOGO_MIGRATION_DATABASE_URL` is set.

It prints schema names and guard results only, never a URL or password.

PowerShell (the variables last for this window only). Paste your own test admin URL in place of the
placeholder:

```powershell
$env:ZOGO_ENV = "test"
$env:ZOGO_ALLOW_DESTRUCTIVE_TESTS = "1"
$env:ZOGO_MIGRATION_DATABASE_URL = "<test-admin-database-url>"
uv run python scripts/reset_test_database.py --dry-run
uv run python scripts/reset_test_database.py
uv run alembic upgrade head
uv run alembic -c apps/status-desk/domain/alembic.ini upgrade head
```

`--dry-run` runs the guards and drops nothing. Clear the overrides when you are done:

```powershell
Remove-Item Env:ZOGO_MIGRATION_DATABASE_URL
Remove-Item Env:ZOGO_ALLOW_DESTRUCTIVE_TESTS
Remove-Item Env:ZOGO_ENV
```

Linux or macOS:

```sh
export ZOGO_ENV=test
export ZOGO_ALLOW_DESTRUCTIVE_TESTS=1
export ZOGO_MIGRATION_DATABASE_URL='<test-admin-database-url>'
uv run python scripts/reset_test_database.py --dry-run
uv run python scripts/reset_test_database.py
unset ZOGO_MIGRATION_DATABASE_URL ZOGO_ALLOW_DESTRUCTIVE_TESTS ZOGO_ENV
```

Never point it at a database that holds data you want to keep.

## 8. Running the database integration tests

Needs `ZOGO_TEST_DATABASE_URL` and, for most DB tests, `ZOGO_TEST_ADMIN_DATABASE_URL`. The tests fail,
not skip, when `ZOGO_TEST_DATABASE_URL` is unset. Each module (except the migration module) migrates the
test database to head and re-seeds it before it runs.

1. Main run. The destructive round trips are deselected.

   ```powershell
   uv run python -m pytest tests/integration
   ```

2. Migration round trips (`alembic downgrade base` and back). They need explicit consent and a database
   you can reset.

   ```powershell
   $env:ZOGO_ALLOW_DESTRUCTIVE_TESTS = "1"
   uv run python -m pytest tests/integration -m migration_roundtrip
   ```

   Setting `ZOGO_RUN_MIGRATION_ROUNDTRIPS=1` includes the round trips in a normal run instead.

Timeouts built into the test harness (`tests/integration_support.py`, `tests/integration/conftest.py`):

| Limit                           | Value                                                                                                     |
| ------------------------------- | --------------------------------------------------------------------------------------------------------- |
| per test (thread timeout)       | 300 s, 1500 s for the migration module                                                                    |
| Alembic subprocess              | killed after 600 s                                                                                        |
| server-side on test connections | `statement_timeout` 60 s, `lock_timeout` 15 s, `idle_in_transaction_session_timeout` 120 s                |
| Alembic subprocess server-side  | `ZOGO_MIGRATION_LOCK_TIMEOUT_MS=20000`, `ZOGO_MIGRATION_STATEMENT_TIMEOUT_MS=300000` (set by the harness) |

For your own Alembic runs you can set `ZOGO_MIGRATION_LOCK_TIMEOUT_MS` and
`ZOGO_MIGRATION_STATEMENT_TIMEOUT_MS`, in whole milliseconds. A non-numeric value stops the run and names
the variable.

## 9. Troubleshooting

To list which `ZOGO_*` variables your shell has set, without printing values:

```powershell
Get-ChildItem Env:ZOGO_* | Select-Object -ExpandProperty Name
```

```sh
env | cut -d= -f1 | grep '^ZOGO_'
```

| Symptom                                                                              | Cause and fix                                                                                                                                                                                                                                                                                                                                                                                                                                                                               |
| ------------------------------------------------------------------------------------ | ------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| `ZOGO_MIGRATION_DATABASE_URL` is reported as not set                                 | `.env` did not supply it. Two causes. First, `ZOGO_SKIP_DOTENV` is set in your shell (or another variable already holds an empty value). Alembic, the scripts and the integration tests now ignore `ZOGO_SKIP_DOTENV` and print a one-line warning naming it; only pytest runs limited to `tests/unit` honor it. Remove it: `Remove-Item Env:ZOGO_SKIP_DOTENV -ErrorAction SilentlyContinue` (Linux: `unset ZOGO_SKIP_DOTENV`). Second, the variable is missing or blank in `.env`; add it. |
| `password authentication failed for user "d"` (a user name you never used)           | A placeholder URL from an earlier session (for example one set for an offline run) is still in your shell. Shell variables outrank `.env`. List `ZOGO_*` names as above and remove the stale one, for example `Remove-Item Env:ZOGO_MIGRATION_DATABASE_URL`. Open a new terminal if unsure.                                                                                                                                                                                                 |
| `password authentication failed for user "zogo_platform"` (or another app role)      | The role is `NOLOGIN`, or its password differs from the URL. Set the password as in section 6 (`ALTER ROLE ... LOGIN PASSWORD`). On Supabase, check the user is `<role>.<project-ref>`.                                                                                                                                                                                                                                                                                                     |
| `permission denied for function` while revoking                                      | Fixed. The revisions now revoke per named object, before the owner changes, instead of `ALL ... IN SCHEMA`. If you see it, you are running an older revision file; update the repository.                                                                                                                                                                                                                                                                                                   |
| `only roles with SUPERUSER may alter roles with SUPERUSER`                           | Fixed. The role setup only alters attributes that differ and never names `SUPERUSER`, `REPLICATION` or `BYPASSRLS`. If you see it, update the repository. If a `zogo_*` role really has one of those attributes, the migration stops with `zogo_role_attribute_forbidden`; fix the role as a privileged user.                                                                                                                                                                               |
| `schema "..." does not exist` after a downgrade                                      | A partial downgrade left the database inconsistent. Run the reset script (section 7), then upgrade again.                                                                                                                                                                                                                                                                                                                                                                                   |
| `mission version must equal old version + 1 (old N, new M)`                          | Trigger `platform.trg_version_bump`. An `UPDATE` on `platform.mission` must set `version` to exactly the old value plus one. This is a code or test error, not a setup error.                                                                                                                                                                                                                                                                                                               |
| `DependentObjectsStillExist` on downgrade                                            | Objects from a later or failed run still depend on the schema. Run the reset script (section 7), then upgrade. If both trees are applied, downgrade the Status Desk tree before the root tree (not verified here).                                                                                                                                                                                                                                                                          |
| `privileged_database_role: role has BYPASSRLS` (API or worker exits with status 1)   | `ZOGO_DATABASE_URL` or an app URL uses the admin role. Use the `zogo_platform` / `zogo_app_*` URLs.                                                                                                                                                                                                                                                                                                                                                                                         |
| `connection closed` or `server closed the connection unexpectedly` after a long idle | The pooler or server ended an idle connection. The API's pool uses `pool_pre_ping`, so retry the request. For a one-off script, run it again.                                                                                                                                                                                                                                                                                                                                               |
| Connections time out or are refused on Supabase                                      | The project may be paused. Restore it in the dashboard, then run `uv run python scripts/check_db_awake.py` (prints `DATABASE_AWAKE` or `DATABASE_NOT_AWAKE`). See [runbooks/database-paused.md](runbooks/database-paused.md).                                                                                                                                                                                                                                                               |
| `seed refused: ZOGO_ENV must be 'local' or 'test'`                                   | Set `ZOGO_ENV=local` in `.env`. The seed never runs in `staging` or `production`.                                                                                                                                                                                                                                                                                                                                                                                                           |
| `the connecting role cannot SET ROLE zogo_platform`                                  | The migrations have not run, or you are not connecting as the migration role. Run `pnpm dev:migrate` with the migration URL.                                                                                                                                                                                                                                                                                                                                                                |

## 10. Related documents

- [DATABASE.md](DATABASE.md): design notes, grants, provider notes, downgrade rules.
- [APP-SETUP.md](APP-SETUP.md): configure, run and check the apps.
- [DEPLOYMENT.md](DEPLOYMENT.md): migration job and secrets for staging and production.
