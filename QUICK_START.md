# ZOGO quick start: from clone to a running, checked stack

This guide takes you from an empty folder to a local ZOGO stack that you have started, signed in to
and checked, in one sitting. Follow the steps in order. Every command is run from the **repository
root** (the folder that contains `package.json` and `pyproject.toml`) unless a step says otherwise.

Repository: <https://github.com/FiddyGachie/Zogo>

If you want to understand the architecture or build your own app on this foundation, read
[DEVELOPERS.md](DEVELOPERS.md) after this guide. Deeper reference material:
[docs/APP-SETUP.md](docs/APP-SETUP.md) (run and check), [docs/DATABASE-SETUP.md](docs/DATABASE-SETUP.md)
(roles, Supabase, tests) and [docs/compatibility.md](docs/compatibility.md) (tested versions).

> ZOGO Home is a simulator-first application. It is not a replacement for smoke alarms, certified
> safety systems, emergency services or human judgment. Simulated Home actions do not physically
> protect a real household.

## What you will have at the end

| Part               | Address                                    | Notes                                                       |
| ------------------ | ------------------------------------------ | ----------------------------------------------------------- |
| API                | `http://127.0.0.1:8001/api/v1`             | OpenAPI docs at `http://127.0.0.1:8001/docs`                |
| Mission worker     | no port                                    | Claims and runs missions                                    |
| `cloud-web`        | `http://127.0.0.1:5173`                    | ZOGO Cloud                                                  |
| `home-web`         | `http://127.0.0.1:5174`                    | ZOGO Home (simulator)                                       |
| `status-desk-web`  | `http://127.0.0.1:5175`                    | Status Desk                                                 |
| `portal-web`       | `http://127.0.0.1:5176`                    | Static portal, `@zogo/portal-web`                           |
| PostgreSQL         | `localhost:5432` (your own install)        | One database, one role per app, row-level security          |

The API uses port **8001**, not 8000. On the development machine VMware's `VMS_SMC` service holds
port 8000, so `scripts/dev.py` was fixed to 8001. If you see 8000 in an older document, use 8001.

The portal is started by `pnpm dev:portal` (portal only) and by `pnpm dev` (whole stack). The portal is a static page with no sign-in and no API calls; it links the apps, the guides and the GitHub repository.

No Docker is needed at any point.

---

## Step 1. Install the prerequisites

Check each tool with the command shown. Use the versions below; they are the ones recorded in
[docs/compatibility.md](docs/compatibility.md) and `package.json`.

| Tool       | Version                                  | Check                |
| ---------- | ---------------------------------------- | -------------------- |
| Git        | any recent version                       | `git --version`      |
| Python     | 3.12 or newer (tested 3.13.2)            | `python --version`   |
| uv         | 0.8.3                                    | `uv --version`       |
| Node.js    | 24 (tested 24.18.0)                      | `node --version`     |
| pnpm       | 10.33.0                                  | `pnpm --version`     |
| PostgreSQL | 15 or newer (tested server 17.12)        | `psql --version`     |

`uv` installs and manages the Python virtual environment for you, so you only need a Python 3.12+
interpreter on the machine. The repository's `package.json` pins `pnpm@10.33.0` in its
`packageManager` field.

### Windows (PowerShell)

```powershell
git --version
python --version
uv --version
node --version
pnpm --version
Get-Service postgresql*          # the PostgreSQL service should be Running
& "C:\Program Files\PostgreSQL\16\bin\psql.exe" --version
```

`psql.exe` is usually not on `PATH` after a default install. The path above is the installer default
for PostgreSQL 16; change `16` to your version. CI installs pnpm with
`npm install --global pnpm@10.33.0`; you can do the same if your pnpm version differs.

If `pnpm` or `uv` is missing, install them with the method you prefer (npm, winget, the vendor
installers). I did not verify a specific install command for either tool on a clean machine, so
confirm the version afterwards with the checks above.

### macOS and Linux

```sh
git --version
python3 --version
uv --version
node --version
pnpm --version
psql --version
pg_isready                         # should print "accepting connections"
```

On Linux the `postgres` operating-system account usually owns the superuser role
(`sudo -u postgres psql`). On macOS with Homebrew, `psql postgres` connects as your own account.

---

## Step 2. Clone and install dependencies

```powershell
git clone https://github.com/FiddyGachie/Zogo.git
Set-Location Zogo
pnpm dev:setup
```

```sh
git clone https://github.com/FiddyGachie/Zogo.git
cd Zogo
pnpm dev:setup
```

`pnpm dev:setup` runs `uv run --no-project python scripts/dev.py setup`. That command runs
`uv sync --all-packages` and then `pnpm install`. It needs no `.env` and no database.

What you should see: step lines such as `[PASS] setup: ...` for the Python and Node installs, then
`setup finished` and a line that starts with `Next: copy .env.example to .env`. Logs are
`build/dev/setup-uv.log` and `build/dev/setup-pnpm.log`.

To install the browser used by the end-to-end smoke test (needed for a full `pnpm check`):

```powershell
pnpm exec playwright install chromium
```

---

## Step 3. Create the local database and the migration role

ZOGO uses one database with several schemas and several roles. You create two things by hand: a
**migration role** named `zogo_admin` and a database that it owns. The migrations then create
the restricted roles that the API and worker use (`zogo_platform`, `zogo_app_cloud`,
`zogo_app_home`, `zogo_app_status_desk`).

The migration role must never be used by the API or worker. It has `BYPASSRLS`, so it ignores
tenant isolation. At startup the API refuses (`privileged_database_role`) to run as such a role.

### 3.1 Open `psql` as the PostgreSQL superuser

Windows (enter the superuser password you chose when you installed PostgreSQL):

```powershell
& "C:\Program Files\PostgreSQL\16\bin\psql.exe" -U postgres -h localhost
```

Linux:

```sh
sudo -u postgres psql
```

macOS (Homebrew; your superuser name may differ):

```sh
psql postgres
```

### 3.2 Create the role, set its password, create the database

Run these inside `psql`. Only a superuser can grant `BYPASSRLS`, which is why you use the superuser
here.

```sql
CREATE ROLE zogo_admin LOGIN CREATEROLE BYPASSRLS NOSUPERUSER NOCREATEDB NOREPLICATION;
```

```text
\password zogo_admin
```

`\password` prompts for the new password and does not echo it. Use a generated value (see Step 4)
or any password you will copy into `.env`. If you pick a password with characters such as `@`,
`:`, `/`, `#`, `?` or `%`, you must percent-encode it in the URL (see Troubleshooting).

```sql
CREATE DATABASE zogo;
ALTER DATABASE zogo OWNER TO zogo_admin;
```

Leave `psql`:

```text
\q
```

What you should see: `CREATE ROLE`, `CREATE DATABASE` and `ALTER DATABASE` after each statement.

Why these attributes: `LOGIN` lets Alembic and the seed connect. `CREATEROLE` lets the migrations
create the `zogo_*` roles. `BYPASSRLS` lets the migration role work across tenants. `NOSUPERUSER`
keeps it unprivileged otherwise, and the migrations are written and tested for a non-superuser.

Using Supabase instead of a local server is possible; follow
[docs/DATABASE-SETUP.md](docs/DATABASE-SETUP.md) section 4 (use the session pooler on port 5432).
This guide covers the local route.

---

## Step 4. Create `.env`

```powershell
Copy-Item .env.example .env
```

```sh
cp .env.example .env
```

`.env` is git-ignored. Never commit it. A variable that is already set in your shell wins over
`.env`.

### 4.1 Generate the secrets

Generate one password per database role (run the command four times, keep each result):

```powershell
uv run python -c "import secrets; print(secrets.token_urlsafe(32))"
```

`token_urlsafe` produces only letters, digits, `-` and `_`, so the value needs no percent-encoding
in a URL.

Generate the Cloud fingerprint key (base64 of 32 random bytes):

```powershell
uv run python -c "import base64, secrets; print(base64.b64encode(secrets.token_bytes(32)).decode())"
```

The same two commands work on macOS and Linux.

### 4.2 Fill these variables

Open `.env` in your editor. `.env.example` carries every variable for the platform. The per-app
extras (`ZOGO_DB_PASSWORD_CLOUD`, `ZOGO_DB_PASSWORD_HOME`, `ZOGO_DB_PASSWORD_STATUS_DESK`, the Home and
Status Desk storage keys) live in `apps/<app>/domain/env.example`, so copy those lines into `.env` too.

Variable names only; choose the values yourself:

| Variable                                                           | What to put                                                                                 |
| ------------------------------------------------------------------ | ------------------------------------------------------------------------------------------- |
| `ZOGO_ENV`                                                         | `local` (already the default). `dev.py` refuses anything but `local` or `test`.            |
| `ZOGO_AUTH_MODE`                                                   | `local_test` (already the default)                                                          |
| `ZOGO_MIGRATION_DATABASE_URL`                                      | `postgresql://zogo_admin:change-me@localhost:5432/zogo`. The template says `zogo_migrator`; change the user to `zogo_admin`. |
| `ZOGO_DB_PASSWORD_PLATFORM`                                        | a generated password                                                                        |
| `ZOGO_DB_PASSWORD_CLOUD`                                           | a generated password (line is in `apps/zogo-cloud/domain/env.example`)                               |
| `ZOGO_DB_PASSWORD_HOME`                                            | a generated password (line is in `apps/zogo-home/domain/env.example`)                                |
| `ZOGO_DB_PASSWORD_STATUS_DESK`                                     | a generated password (line is in `apps/status-desk/domain/env.example`)                         |
| `ZOGO_CLOUD_SECRET_FINGERPRINT_KEY`                                | the base64 value from 4.1                                                                   |
| `ZOGO_STORAGE_ACCESS_KEY_CLOUD`, `ZOGO_STORAGE_SECRET_KEY_CLOUD`   | any non-empty text (in-memory storage locally; do not use real keys)                        |
| `ZOGO_STORAGE_ACCESS_KEY_HOME`, `ZOGO_STORAGE_SECRET_KEY_HOME`     | any non-empty text                                                                          |
| `ZOGO_STORAGE_ACCESS_KEY_STATUS_DESK`, `ZOGO_STORAGE_SECRET_KEY_STATUS_DESK` | any non-empty text                                                                |

### 4.3 Remove the role URLs

`.env.example` ships example values for `ZOGO_DATABASE_URL`, `ZOGO_DATABASE_URL_CLOUD`,
`ZOGO_DATABASE_URL_HOME` and `ZOGO_DATABASE_URL_STATUS_DESK` with `change-me` passwords. **Delete or
comment out every one of those lines** for local development. `scripts/dev.py` derives each role URL
in memory from `ZOGO_MIGRATION_DATABASE_URL`, the role name and its `ZOGO_DB_PASSWORD_*` value. If you
leave an example URL in place, its `change-me` password does not match the `ZOGO_DB_PASSWORD_*`
value and `dev.py` stops with a message naming the variables.

Do not wrap values in quotes. Quotes or spaces around a value also make `dev.py` fail.

Also leave `ZOGO_STORAGE_BUCKET` and `ZOGO_STORAGE_REGION` empty. With them unset, local mode uses an
in-memory storage adapter.

### 4.4 Point `.env` at the local database, not at a remote one

Every URL in `.env` must use `localhost`. If your `.env` contains a Supabase pooler host, migrate,
seed and start will run against that remote project. See Troubleshooting if you copied `.env` from
another machine.

---

## Step 5. Migrate

```powershell
pnpm dev:migrate
```

This runs `alembic upgrade head` for the root migration tree and then
`alembic -c apps/status-desk/domain/alembic.ini upgrade head`. Both connect with
`ZOGO_MIGRATION_DATABASE_URL` only. The migration also creates the `zogo_*` roles and sets their
passwords from the `ZOGO_DB_PASSWORD_*` values.

What you should see:

```text
[PASS] gate: environment - ZOGO_ENV=local; ZOGO_AUTH_MODE forced to local_test for children
[PASS] preflight: ...
[PASS] database: alembic upgrade head - exit 0; log build\dev\alembic.log
[PASS] database: alembic upgrade head (status-desk) - exit 0; log build\dev\alembic-status-desk.log
```

Role password lines (`login password applied` with role names, never values) are echoed under each
step. Verify the revision if you wish:

```powershell
uv run alembic current
uv run alembic -c apps/status-desk/domain/alembic.ini current
```

At the time of writing the root head is `mission_engine_0004` according to
[docs/DATABASE-SETUP.md](docs/DATABASE-SETUP.md), but the migration directory now also contains
`home_safety_0002`, so the printed head may be newer. Trust `uv run alembic heads`.

Passwords are applied only when a revision runs. If you change a `ZOGO_DB_PASSWORD_*` value after
the database is already at head, `upgrade head` does nothing. Fix the role in `psql` as the
migration role: `ALTER ROLE zogo_platform LOGIN PASSWORD '<password>';`.

---

## Step 6. Seed the local users

```powershell
pnpm dev:seed
```

The seed is idempotent and refuses unless `ZOGO_ENV` is `local` or `test`. It creates two tenants
and four users under the issuer `zogo-local`:

| User  | tenant_alpha | tenant_beta                       |
| ----- | ------------ | --------------------------------- |
| alice | owner        | none                              |
| bob   | member       | none                              |
| carol | none         | owner                             |
| dave  | member       | member (must choose a workspace)  |

`cloud` and `home` are installed for both tenants. Status Desk is not installed by the seed.

What you should see: `[PASS] database: idempotent seed - exit 0; log build\dev\seed.log`. The seed's
own output, `seed ok: created tenants=... memberships=... installations=...`, is in
`build/dev/seed.log`. A second run reports zero created items.

Local sign-in uses the header `Authorization: Bearer test:<subject>`, for example `test:alice`. That
form is accepted only when `ZOGO_ENV` is `local` or `test`. Staging and production use a real OIDC
provider and refuse it.

---

## Step 7. Start the stack

```powershell
pnpm dev
```

Before starting anything, `dev.py` checks: `ZOGO_ENV`, the required variable names, the role URL user
names, that the ports (8001, 5173, 5174, 5175, and 5176 once the portal is wired in) are free, and then
it connects once per database role (`SELECT 1`, 5 second timeout). It then starts the API, the
worker and the Vite servers, and waits **up to 300 seconds per service** for `/api/v1/health`,
`/api/v1/ready` and each Vite server. The first start can be slow while Vite and Python compile.
You can change the wait with `uv run python scripts/dev.py start --ready-timeout 600`.

What you should see (PASS lines, then the address list):

```text
[PASS] gate: environment - ...
[PASS] preflight: ports free - 8001, 5173, 5174, 5175
[PASS] database login zogo_platform - connected, SELECT 1 ok
[PASS] database login zogo_app_cloud - connected, SELECT 1 ok
[PASS] database login zogo_app_home - connected, SELECT 1 ok
[PASS] database login zogo_app_status_desk - connected, SELECT 1 ok
[PASS] services: api health - GET /api/v1/health 200
[PASS] services: api ready - GET /api/v1/ready 200
[PASS] services: cloud-web dev server ...

API        http://127.0.0.1:8001/api/v1  (docs: http://127.0.0.1:8001/docs)
cloud-web  http://127.0.0.1:5173
home-web   http://127.0.0.1:5174
status-desk-web http://127.0.0.1:5175
Logs: build/dev/*.log. Press Ctrl+C to stop everything.
```

The exact wording of each line differs slightly; what matters is that every line is `[PASS]` and that
the address list prints. With the portal wired in you will also see a line for port 5176.

Leave this terminal open. Open a **second terminal** at the repository root for the next steps.

Logs are in `build/dev/` (`api.log`, `worker.log`, `cloud-web.log`, `home-web.log`, and so on). Read
them first when something fails.

To run the API and worker only: `uv run python scripts/dev.py start --skip-frontend`.

---

## Step 8. Load sample data

In the second terminal:

```powershell
pnpm dev:sample-data
```

The loader sends `Bearer test:<subject>` requests through the normal API as alice, bob, carol and
dave, so validation, authorization and tenant isolation all run. It loads synthetic data only: five
Cloud repositories with SARIF, pip-audit and npm-audit files (including an empty scan and a
malformed one that must be rejected), six simulated Home households, and a Status Desk probe. It
refuses unless `ZOGO_ENV` is `local` or `test`. It is safe to run again.

What you should see: one PASS, FAIL or SKIP line per step, a final tally, and the reports
`build/dev/sample-data-report.md` and `build/dev/sample-data-report.json`. Exit code `0` means no
FAIL. A SKIP is not a pass. Known SKIPs (for example Status Desk, which the API does not serve under
`/api/v1` yet) are listed in [config/sample-data/README.md](config/sample-data/README.md).

The Cloud and Home stores are in memory. Restart the API to clear them.

---

## Step 9. Open each app and sign in

All local apps use the local-test sign-in. Pick a seeded user on the sign-in page.

| App             | URL                       | Try this                                                                                         |
| --------------- | ------------------------- | ------------------------------------------------------------------------------------------------ |
| ZOGO Cloud      | `http://127.0.0.1:5173`   | Sign in as `alice`. Open Repositories, Findings and Risk report.                                 |
| ZOGO Home       | `http://127.0.0.1:5174`   | Sign in as `alice`. Open a household. Every simulated reading and action is labelled `SIMULATED`. |
| Status Desk     | `http://127.0.0.1:5175`   | Sign in as `alice`. The Components page currently shows an error state; see the note below.     |
| Portal          | `http://127.0.0.1:5176`   | Static page that links the apps (once the portal change has landed).                             |

Notes:

- `pnpm dev` suggests the subjects `cloud-test`, `home-test` and `status-desk-test`. These are not seeded
  users. Choose `alice`, `bob`, `carol` or `dave` from the list on the sign-in page.
- `dave` belongs to two tenants and must pick a workspace. `carol` sees tenant_beta only and has no Home
  households, which gives an empty-state view. Nothing is shared across tenants.
- Status Desk has no backend data on the current local stack. The seed does not install it for a tenant,
  and its routes answer 404 under `/api/v1`, so its Components page shows an error. See
  [apps/status-desk/README.md](apps/status-desk/README.md).
- Cloud reads imported scan files; it does not run scanners and produces probabilistic risk
  assessments, not claims about future breach events.

You can also call the API by hand:

```powershell
curl.exe -i http://127.0.0.1:8001/api/v1/health
curl.exe -i -H "Authorization: Bearer test:alice" http://127.0.0.1:8001/api/v1/me
```

The second call returns `200` for tenant alpha. Without the header it returns `401`.

---

## Step 10. Run the checks

With the stack still running, in the second terminal:

```powershell
pnpm check
```

`pnpm check` is `uv run python scripts/dev.py check`. It checks the stack that is already running
(use `pnpm check:boot` on a clean machine to start the stack, check it and stop it again). It
verifies preflight, API health and readiness, the unauthenticated 401 response, tenant isolation
(for example carol cannot select tenant alpha and gets `403 tenant_not_permitted`), that a client
supplied `tenant_id` is rejected with `422 client_tenant_id_rejected`, that the frontends serve
HTML, the Playwright smoke test, and that logs contain none of your secret values.

What you should see: a list of `[PASS]`, `[FAIL]` and `[SKIP]` lines and a final line like:

```text
PASS 28  FAIL 0  SKIP 5  -> PASS
Report: build/dev/check-report.md and build/dev/check-report.json
```

(The counts above are an example of the format, not a promised number.) Exit codes: `0` no FAIL, `1`
at least one FAIL, `2` a precondition was not met and nothing was started.

Expected SKIPs, which are not passes:

- Mission create, replay and read are skipped until a domain registers a mission type and you pass it
  with `--mission-type APP=NAME`.
- The approval check is skipped while no mission produces a pending approval.
- The Playwright smoke test is skipped until `pnpm exec playwright install chromium` has run.
- Worker-running is skipped without `--boot`.

---

## Step 11. Stop

Press **Ctrl+C** in the terminal that runs `pnpm dev`. It kills every child process tree. If the
terminal was closed and processes remain:

```powershell
pnpm dev:stop
```

`dev:stop` stops the processes recorded in `build/dev/pids.json`. It prints
`nothing to stop: build/dev/pids.json does not exist` if there is nothing to stop.

---

## Without pnpm

Every `pnpm dev:*` script is a thin wrapper. These work on any platform:

```text
uv run python scripts/dev.py setup | migrate | seed | start | check | stop
uv run python scripts/load_sample_data.py
```

On Windows you can also use `.\scripts\dev.ps1 <command>`. If PowerShell blocks it:
`powershell -ExecutionPolicy Bypass -File scripts\dev.ps1 <command>`.

Always run these from the repository root. `scripts/dev.py` resolves paths relative to its own
location, but `pnpm`, `alembic` and `uv run` locate `package.json`, `alembic.ini` and `pyproject.toml`
from the current directory.

---

## Troubleshooting

Run `uv run python scripts/dev.py <command>` output through the table below. `dev.py` prints variable
**names**, never values.

| Symptom                                                                                                  | Cause and fix                                                                                                                                                                                                                                                                                      |
| -------------------------------------------------------------------------------------------------------- | -------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| `password authentication failed for user "zogo_admin"` during `pnpm dev:migrate` or `pnpm dev:seed`      | The role does not exist yet, or the password in `ZOGO_MIGRATION_DATABASE_URL` differs from the one you set with `\password zogo_admin`. Re-run Step 3, or reset it in `psql` as the superuser: `\password zogo_admin`. If the password contains `@ : / # ? %`, percent-encode it: `uv run python -c "import getpass, urllib.parse; print(urllib.parse.quote(getpass.getpass('Password: '), safe=''))"`. Generated passwords from `token_urlsafe` need no encoding. |
| `password authentication failed for user "d"` (a user you never typed)                                   | A stale placeholder URL set earlier in your shell is overriding `.env`. List names: `Get-ChildItem Env:ZOGO_* \| Select-Object -ExpandProperty Name` (Linux/macOS: `env \| cut -d= -f1 \| grep '^ZOGO_'`). Remove the stale one with `Remove-Item Env:<NAME>` or open a new terminal.                 |
| `pnpm dev` stops before starting: `[FAIL] database login zogo_platform` (or `zogo_app_cloud`, `zogo_app_home`, `zogo_app_status_desk`) | The app-role logins fail because the migration has not run, or the role has no password. Run `pnpm dev:migrate` with the `ZOGO_DB_PASSWORD_*` values set. Roles whose password variable is unset stay `NOLOGIN`. If the database was already at head when you added the password, set it in `psql` as `zogo_admin`: `ALTER ROLE zogo_platform LOGIN PASSWORD '<password>';`. |
| `password in ZOGO_DATABASE_URL does not match ZOGO_DB_PASSWORD_PLATFORM` (or a `_CLOUD` / `_HOME` / `_STATUS_DESK` variant) | You left the example role URLs in `.env`. Delete or comment them out (Step 4.3).                                                                                                                                                                                                                 |
| `required env variable names missing: ...`                                                               | Add exactly those names to the repo-root `.env`. A blank value counts as missing. Templates: `.env.example` and `apps/<app>/domain/env.example`.                                                                                                                                                       |
| `ZOGO_ENV must be 'local' or 'test'; refusing to start anything`                                         | Set `ZOGO_ENV=local`. A stale shell value wins over `.env`: `Get-ChildItem Env:ZOGO_ENV`.                                                                                                                                                                                                          |
| `ports free ... already in use: 8000` / `8001`                                                           | The API port is **8001**. If 8001 is busy, run `pnpm dev:stop`, then find the owner: `Get-NetTCPConnection -LocalPort 8001` (Linux/macOS: `lsof -i :8001`). Port 8000 is held by VMware's `VMS_SMC` on the development machine, which is why ZOGO does not use it; do not start the API there. The Vite servers use strict ports and will not move to another port. |
| `no 200 from /api/v1/ready within 300s`, or the API is slow to start                                     | `dev.py` waits 300 s per service by default. Read `build/dev/api.log`. If the machine is just slow, use `uv run python scripts/dev.py start --ready-timeout 600`. If the log shows database errors, run `pnpm dev:migrate`.                                                                       |
| API exits with an error naming `ZOGO_CLOUD_SECRET_FINGERPRINT_KEY`                                       | Cloud requires valid base64 of at least 32 bytes. Regenerate it with the uv one-liner in Step 4.1 and paste it without quotes or spaces. `change-me` is not valid base64 of that length.                                                                                                         |
| API exits with `privileged_database_role: role has BYPASSRLS`                                            | A role URL points at `zogo_admin`. Remove role URLs from `.env` so `dev.py` derives the correct ones.                                                                                                                                                                                             |
| `can't open file ... scripts\dev.py` or `Could not find package.json` / `alembic.ini`                    | You are in the wrong folder. Run all commands from the repository root: `Set-Location <path>\Zogo`.                                                                                                                                                                                                |
| Vitest hangs or says the worker timed out (forks pool)                                                   | Run with one worker on threads: `pnpm --filter @zogo/cloud-web test -- --pool=threads --maxWorkers=1`. The same flags work for any `@zogo/*` package (see [docs/verification/ui-auth-security-review.md](docs/verification/ui-auth-security-review.md)). |
| `pnpm dev` stops with `ports free - already in use: 5176` | Another process holds the portal port. Run `pnpm dev:stop`, or find the owner with `Get-NetTCPConnection -LocalPort 5176` (Windows) or `lsof -i :5176` (macOS/Linux) and stop it. |
| `migrate`, `seed` or the API connect to a remote database (Supabase host in error messages)              | Your `.env` still points at a remote Supabase instance. For local work, all URLs must use `localhost:5432` with the `zogo_admin` user (Step 4). Never run `reset_test_database.py`, tests or the seed against a database whose data you want to keep.                                           |
| Sign-in page lists users but a request returns 401                                                       | The subject is not seeded (`cloud-test`, `home-test`). Choose `alice`, `bob`, `carol` or `dave`. Seeded users exist only if `pnpm dev:seed` ran on this database.                                                                                                                                  |
| `.\scripts\dev.ps1` is blocked                                                                           | `powershell -ExecutionPolicy Bypass -File scripts\dev.ps1 <command>`, or call `uv run python scripts/dev.py <command>`.                                                                                                                                                                            |
| `pnpm check` reports `api reachable` as FAIL                                                             | `pnpm check` does not start the stack. Run `pnpm dev` first, or use `pnpm check:boot`.                                                                                                                                                                                                             |
| Playwright says the browser is missing                                                                   | `pnpm exec playwright install chromium`.                                                                                                                                                                                                                                                           |
| Cloud/Home data is gone after a restart                                                                  | The Cloud and Home stores are in memory. Run `pnpm dev:sample-data` again.                                                                                                                                                                                                                         |

More database fixes: the table in [docs/DATABASE-SETUP.md](docs/DATABASE-SETUP.md) section 9.

## Next steps

- Understand the structure and build your own app: [DEVELOPERS.md](DEVELOPERS.md).
- Run the quality gates (lint, types, unit tests): the "Daily workflow" section of DEVELOPERS.md.
- Hosting and production: [docs/DEPLOYMENT.md](docs/DEPLOYMENT.md). `scripts/dev.py` is a local tool and never
  runs with real OIDC.
