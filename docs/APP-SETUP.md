# ZOGO app setup: from clone to running and checked

> **Building a new domain app?** Start with [NEW-DOMAIN-GUIDE.md](NEW-DOMAIN-GUIDE.md). It covers
> the scaffold command, the registration contract, the manifest, settings, routes, tools, mission
> types, verifiers, database pattern, frontend and the completion checklist. This page covers
> running the stack that your domain joins.

This guide takes you from a fresh clone to a running local stack that you have checked. It covers
configuration, migration, start, checks, quality gates and a short section on building for deployment.

Companion documents:
[DATABASE-SETUP.md](DATABASE-SETUP.md) (database, roles, passwords, tests),
[DATABASE.md](DATABASE.md) (design notes),
[DEPLOYMENT.md](DEPLOYMENT.md) and [hosting-matrix.md](hosting-matrix.md) (hosting).

All values below are placeholders. Do not put a real secret in a document, a commit or a log.

## 1. What runs

| Part                   | What it is                                                                                                                                   | Local address                                       |
| ---------------------- | -------------------------------------------------------------------------------------------------------------------------------------------- | --------------------------------------------------- |
| API                    | FastAPI app, `zogo_api.main:create_app_from_env`, run by uvicorn                                                                             | `http://127.0.0.1:8001/api/v1` (OpenAPI at `/docs`) |
| Mission worker         | `zogo-mission-worker`, claims and runs missions with a lease                                                                                 | no port                                             |
| `apps/zogo-cloud/web`       | ZOGO Cloud frontend (Vite, React, TypeScript)                                                                                                | `http://127.0.0.1:5173`                             |
| `apps/zogo-home/web`        | ZOGO Home frontend (Vite)                                                                                                                    | `http://127.0.0.1:5174`                             |
| `apps/status-desk/web` | Status Desk frontend (Vite)                                                                                                                  | not started by `pnpm dev` (see section 6)           |
| shared packages        | `skeleton/packages/*` (Python: platform_core, mission-core, policy, agent-runtime, model-gateway, evidence, observability; TypeScript: contracts, ui) | libraries only                                      |

Sketch:

```text
cloud-web :5173 ─┐  (Vite dev proxy: /api -> 127.0.0.1:8001)
home-web  :5174 ─┴─> API :8001 ──> PostgreSQL (one database, roles per app)
                      ^
          mission worker ──────────> PostgreSQL
```

The domain code (`apps/zogo-cloud/domain`, `apps/zogo-home/domain`, `apps/status-desk/domain`) is loaded by the API and the
worker through the app registry. There is no Docker and no container in the local workflow.

## 2. Prerequisites

Versions below are the tested ones from [compatibility.md](compatibility.md). Newer patch versions
usually work; the repository requires Python 3.12 or newer.

| Tool       | Version                                       | Check                                      |
| ---------- | --------------------------------------------- | ------------------------------------------ |
| Python     | 3.12 or newer (tested 3.13.2)                 | `python --version`                         |
| uv         | 0.8.3                                         | `uv --version`                             |
| Node.js    | 24.18.0                                       | `node --version`                           |
| pnpm       | 10.33.0                                       | `pnpm --version`                           |
| PostgreSQL | 15 or newer (tested server 17.12 on Supabase) | see [DATABASE-SETUP.md](DATABASE-SETUP.md) |
| Git        | any recent version                            | `git --version`                            |

## 3. Clone and install

1. Clone and enter the repository.

   ```powershell
   git clone <repository-url> zogo
   Set-Location zogo
   ```

2. Install Python and Node dependencies. `pnpm dev:setup` runs `uv sync --all-packages` and then
   `pnpm install`. It needs no `.env` and no database.

   ```powershell
   pnpm dev:setup
   ```

   Equivalent:

   ```powershell
   uv sync --all-packages
   pnpm install
   ```

   Logs: `build/dev/setup-uv.log` and `build/dev/setup-pnpm.log`. CI uses the locked forms
   `uv sync --locked --all-groups` and `pnpm install --frozen-lockfile`.

## 4. Configure `.env`

1. Set up the database first: [DATABASE-SETUP.md](DATABASE-SETUP.md) (local PostgreSQL or Supabase).
2. Copy the template.

   ```powershell
   Copy-Item .env.example .env
   ```

   ```sh
   cp .env.example .env
   ```

3. Edit `.env`. The `.env` file is git-ignored; never commit it. A variable already set in your shell
   overrides `.env`.

Variables you must set for local development, grouped. `pnpm dev` checks the names marked required
and prints only names, never values.

```text
# --- Environment and authentication ---------------------------------------------
# local or test lets scripts/dev.py run. staging and production are refused by dev.py.
ZOGO_ENV=local
# local_test accepts "Bearer test:<subject>" for seeded users. No identity provider needed.
ZOGO_AUTH_MODE=local_test

# --- Database (see DATABASE-SETUP.md for how to create these) --------------------
ZOGO_MIGRATION_DATABASE_URL=<migration role URL>          # required, Alembic and seed only
ZOGO_DB_PASSWORD_PLATFORM=<password>                      # set before the first migration
ZOGO_DB_PASSWORD_CLOUD=<password>
ZOGO_DB_PASSWORD_HOME=<password>
ZOGO_DB_PASSWORD_STATUS_DESK=<password>
# Do NOT add ZOGO_DATABASE_URL, ZOGO_DATABASE_URL_CLOUD, _HOME or _STATUS_DESK for local dev:
# scripts/dev.py derives them from the migration URL and the passwords above. If you set one,
# its user and password must match the role and its ZOGO_DB_PASSWORD_* value, with no quotes.

# --- Storage ---------------------------------------------------------------------
# With ZOGO_STORAGE_BUCKET and ZOGO_STORAGE_REGION unset, local and test use an in-memory
# adapter, so the keys below only need to be non-empty. Do not use real keys locally.
ZOGO_STORAGE_ACCESS_KEY_CLOUD=local-access-key            # required, any non-empty text
ZOGO_STORAGE_SECRET_KEY_CLOUD=local-secret-key            # required
ZOGO_STORAGE_ACCESS_KEY_HOME=local-access-key             # required
ZOGO_STORAGE_SECRET_KEY_HOME=local-secret-key             # required
ZOGO_STORAGE_ACCESS_KEY_STATUS_DESK=local-access-key      # required
ZOGO_STORAGE_SECRET_KEY_STATUS_DESK=local-secret-key      # required

# --- ZOGO Cloud ------------------------------------------------------------------
# Required by Cloud at startup. Base64, at least 32 bytes. Generate it (see below).
ZOGO_CLOUD_SECRET_FINGERPRINT_KEY=<base64 key>

# --- ZOGO Home -------------------------------------------------------------------
# Simulator only. The defaults in apps/zogo-home/domain/env.example are fine.
ZOGO_HOME_ACTION_PROVIDER=simulator
ZOGO_HOME_ACCEPT_REAL_READINGS=false
ZOGO_APPROVAL_TTL_SECONDS_HOME=300
```

Generate the Cloud key (see also [DATABASE-SETUP.md](DATABASE-SETUP.md) section 2):

```powershell
uv run python -c "import base64, secrets; print(base64.b64encode(secrets.token_bytes(32)).decode())"
```

Everything else is optional and has a default. Each optional variable is documented in a comment line
in the templates; copy only the ones you want to change:

| Template                          | Contents                                                                                                         |
| --------------------------------- | ---------------------------------------------------------------------------------------------------------------- |
| `.env.example`                    | OIDC, storage, worker, mission engine, agent runtime, model gateway, Home simulator, Cloud limits, OpenTelemetry |
| `apps/zogo-cloud/domain/env.example`       | Cloud app variables (`ZOGO_CLOUD_*`)                                                                             |
| `apps/zogo-home/domain/env.example`        | Home app variables (`ZOGO_HOME_*`)                                                                               |
| `apps/status-desk/domain/env.example` | Status Desk app variables                                                                                        |

The model provider keys (`ZOGO_FIREWORKS_API_KEY`, `ZOGO_OPENAI_COMPAT_API_KEY`) are optional placeholders
in `.env.example`; leave them as they are unless you run a live provider.

### Frontend variables

Public values only. Everything with the `VITE_` prefix is embedded in the built bundle, so never put a
secret in it.

`pnpm dev` sets these for the Vite servers itself (app id, `/api/v1`, `local-test`, and a subject of
`cloud-test` or `home-test`). You only need `.env.local` files when you start a frontend on its own with
`pnpm dev:cloud` or `pnpm dev:home`.

```powershell
Copy-Item apps/zogo-cloud/web/.env.example apps/zogo-cloud/web/.env.local
Copy-Item apps/zogo-home/web/.env.example apps/zogo-home/web/.env.local
```

```sh
cp apps/zogo-cloud/web/.env.example apps/zogo-cloud/web/.env.local
cp apps/zogo-home/web/.env.example apps/zogo-home/web/.env.local
```

| Variable                       | Meaning                                                            |
| ------------------------------ | ------------------------------------------------------------------ |
| `VITE_ZOGO_APP_ID`             | `cloud` or `home`                                                  |
| `VITE_ZOGO_API_BASE_URL`       | `/api/v1` (the Vite dev server proxies `/api` to `127.0.0.1:8001`) |
| `VITE_ZOGO_AUTH_MODE`          | `local-test` locally; `oidc` for hosted builds                     |
| `VITE_ZOGO_LOCAL_TEST_SUBJECT` | the subject sent as `Bearer test:<subject>`                        |
| `VITE_ZOGO_OIDC_AUTHORIZE_URL` | public authorization endpoint, only with `oidc`                    |

`apps/status-desk/web/.env.example` contains `VITE_API_BASE_URL=http://localhost:8001`. The current
`src/main.tsx` of that app does not read it.

### Local test tokens

With `ZOGO_AUTH_MODE=local_test` the API accepts the header `Authorization: Bearer test:<subject>`.
`<subject>` must be a seeded user of the issuer `zogo-local`: `alice`, `bob`, `carol` or `dave`
(section 5). An unknown subject gets `401`. No JWT and no identity provider are involved.

Local test auth only works when `ZOGO_ENV` is `local` or `test`. In `staging` or `production` the API
refuses to start with `local_test` (`insecure_auth_mode`).

### OIDC (staging and production only)

Set `ZOGO_AUTH_MODE=oidc` and at least `ZOGO_OIDC_ISSUER` and `ZOGO_OIDC_AUDIENCE`. Optional:
`ZOGO_OIDC_JWKS_URL` (default `<issuer>/.well-known/jwks.json`), `ZOGO_OIDC_ALLOWED_ALGS` (default
`RS256,ES256`; `none` and `HS*` are rejected), `ZOGO_OIDC_JWKS_CACHE_SECONDS` (default 3600). The issuer
must not be `zogo-local`. `scripts/dev.py` is a local tool and always forces `local_test` for its child
processes, so do not use it to run a hosted environment.

## 5. Migrate and seed

Both commands need the database from [DATABASE-SETUP.md](DATABASE-SETUP.md) and refuse unless
`ZOGO_ENV` is `local` or `test`.

```powershell
pnpm dev:migrate
pnpm dev:seed
```

`pnpm dev:migrate` runs the root Alembic tree and then each `apps/*/domain/alembic.ini` tree.
`pnpm dev:seed` creates `tenant_alpha` and `tenant_beta` and the users `alice` (owner, alpha), `bob`
(member, alpha), `carol` (owner, beta) and `dave` (member of both). Details, expected revision names and
the verify commands are in [DATABASE-SETUP.md](DATABASE-SETUP.md) section 6.

## 6. Start the stack

```powershell
pnpm dev
```

`pnpm dev` runs `scripts/dev.py start`. Before it starts anything it checks `ZOGO_ENV`, the required
variable names, the role URL user names and that the ports are free. Then it starts the API, the worker,
cloud-web and home-web, and waits a bounded time (300 s per service by default) for `/api/v1/health` and
`/api/v1/ready`.

| Service   | URL                            |
| --------- | ------------------------------ |
| API       | `http://127.0.0.1:8001/api/v1` |
| API docs  | `http://127.0.0.1:8001/docs`   |
| cloud-web | `http://127.0.0.1:5173`        |
| home-web  | `http://127.0.0.1:5174`        |

Logs are written to `build/dev/`: `api.log`, `worker.log`, `cloud-web.log`, `home-web.log`. Read them
when something does not come up.

To run the API and worker only, use `uv run python scripts/dev.py start --skip-frontend`.

Stop with Ctrl+C in the terminal that runs `pnpm dev`; it kills each process tree. If the terminal was
closed and processes remain, run this from another terminal:

```powershell
pnpm dev:stop
```

It stops the processes recorded in `build/dev/pids.json`.

**Status Desk frontend.** `scripts/dev.py` does not start `apps/status-desk/web`. Run it on its own
(Vite picks the next free port and prints it):

```powershell
pnpm --filter @zogo/status-desk-web dev
```

**Browser sign-in subjects.** `pnpm dev` gives the frontends the subjects `cloud-test` and `home-test`,
which are not seeded users. The API answers `401` to a token for an unseeded subject, so authenticated
calls from those pages are expected to fail with that setup. To try a page as a seeded user, start the
frontend alone with `pnpm dev:cloud` (API already running) and set `VITE_ZOGO_LOCAL_TEST_SUBJECT=alice`
in `apps/zogo-cloud/web/.env.local`. I did not run this combination while writing the guide, so confirm it on
your machine.

## 7. Check it as a user would

Two commands, both documented in `scripts/dev.py`:

| Command           | What it does                                                                                    |
| ----------------- | ----------------------------------------------------------------------------------------------- |
| `pnpm check`      | Checks the stack that is already running (start it with `pnpm dev` in another terminal).        |
| `pnpm check:boot` | Starts the stack, runs the checks, and stops the stack afterwards. Use this on a clean machine. |

```powershell
pnpm check:boot
```

What the checks cover:

1. Preflight: Python, `uv`, `node` and `pnpm` versions, required variable names present, role URL user
   names, and whether the `ZOGO_DB_PASSWORD_*` names are set.
2. Services: API health and readiness, worker process alive (with `--boot`), frontends serve HTML.
3. Journey, over HTTP with `Bearer test:<subject>` tokens:
   - `/health` and `/ready` bodies contain no secret values.
   - `/me` without a token is `401` with a correlation id that matches the response header.
   - `alice` sees tenant alpha, role owner, and the apps installed there.
   - `dave` needs `X-Zogo-Tenant` (`400 tenant_selection_required`) and gets `200` for each of his tenants.
   - `carol` cannot select tenant alpha (`403 tenant_not_permitted`), and alpha resource ids answer `404`
     exactly like an unknown id.
   - A `tenant_id` in a query or body is rejected (`422 client_tenant_id_rejected`).
   - `GET /apps` returns only the apps installed for the caller's tenant.
   - Mission create, replay with the same `Idempotency-Key`, conflict on a changed request, foreign-tenant
     isolation, state follow-up, report, foreign cancel.
   - A member (`bob`) cannot decide an approval (`403`), and cancelling an unknown mission is `404`.
4. Frontend: cloud-web and home-web serve HTML, then the Playwright smoke test in `tests/e2e`.
5. Logs: `build/dev/*.log` contain none of the secret values from your environment.

Report: `build/dev/check-report.md` and `build/dev/check-report.json`. Each line is `PASS`, `FAIL` or
`SKIP`. A `SKIP` means the behavior was not exercised; it is not a pass. Exit codes: `0` no failure,
`1` at least one `FAIL`, `2` a precondition was not met and nothing was started.

Checks that skip today, and why:

| SKIP                                             | Reason                                                                                               | What to do                                                                                                                   |
| ------------------------------------------------ | ---------------------------------------------------------------------------------------------------- | ---------------------------------------------------------------------------------------------------------------------------- |
| mission create, replay, isolation, state, report | No mission type is registered for the app, so the API catalog is empty. The script will not fake it. | Register a mission type in a domain, then pass `--mission-type APP=NAME` (and optionally `--mission-inputs-json`).           |
| member cannot approve a pending approval         | No mission produced a pending approval, and the script never approves anything.                      | Needs a registered mission type that requires approval. The approval role gate is still checked with an unknown approval id. |
| Playwright smoke (`tests/e2e`)                   | Chromium is not installed.                                                                           | Run `pnpm exec playwright install chromium`, then check again.                                                               |
| worker running                                   | Only verified with `--boot`; a plain `pnpm check` does not start the worker.                         | Use `pnpm check:boot`.                                                                                                       |
| frontend checks                                  | You passed `--skip-frontend`.                                                                        | Omit the flag.                                                                                                               |

If the mission type is registered but the API answers `503`, the check reports that mission routes are not wired.

### Sample data

To test the apps with data in them, load the synthetic datasets in `config/sample-data/` into the running stack:

```powershell
pnpm dev:sample-data        # same as: uv run python scripts/load_sample_data.py
```

The loader goes through the HTTP API with the seeded users (`alice`, `bob`, `carol`, `dave`), so validation, authorization
and tenant isolation run as they do for a user. It refuses unless `ZOGO_ENV` is `local` or `test`, is safe to run
again (existing records are `SKIP`), and writes `build/dev/sample-data-report.md` and `.json`. Exit codes match
`dev.py`: `0` no `FAIL`, `1` a `FAIL`, `2` precondition not met.

It loads 5 Cloud repositories with scan files in SARIF, pip-audit and npm-audit format (including an empty scan
and a malformed one that must be rejected), 6 simulated Home households, one per hazard scenario, and checks that
`carol` (tenant_beta) cannot see tenant_alpha data. `carol` has no Home households, which gives an empty-state view.
Status Desk cannot be loaded yet and is reported as `SKIP`. The Cloud and Home stores are in-memory: restart the API
to clear them (`--reset` only stops running simulations). Dataset contents, user views and every known gap are in
[config/sample-data/README.md](../config/sample-data/README.md).

## 8. Try it by hand

PowerShell. `curl.exe` (not the `curl` alias) shows status lines and error bodies:

```powershell
curl.exe -i http://127.0.0.1:8001/api/v1/health
curl.exe -i http://127.0.0.1:8001/api/v1/ready
curl.exe -i -H "Authorization: Bearer test:alice" http://127.0.0.1:8001/api/v1/me
```

`Invoke-RestMethod` returns parsed JSON and throws on non-2xx responses:

```powershell
Invoke-RestMethod -Uri http://127.0.0.1:8001/api/v1/me -Headers @{ Authorization = "Bearer test:alice" }
```

`dave` belongs to two tenants and must say which one. The seed uses these fixed tenant ids:
`00000000-0000-4000-8000-00000000a001` (alpha) and `00000000-0000-4000-8000-00000000b001` (beta).

```powershell
curl.exe -i -H "Authorization: Bearer test:dave" http://127.0.0.1:8001/api/v1/me
curl.exe -i -H "Authorization: Bearer test:dave" -H "X-Zogo-Tenant: 00000000-0000-4000-8000-00000000a001" http://127.0.0.1:8001/api/v1/me
```

The first call returns `400` with `tenant_selection_required`. The second returns `200` for tenant alpha.

`carol` belongs only to beta, so selecting alpha is denied:

```powershell
curl.exe -i -H "Authorization: Bearer test:carol" -H "X-Zogo-Tenant: 00000000-0000-4000-8000-00000000a001" http://127.0.0.1:8001/api/v1/me
```

Expected: `403` with `tenant_not_permitted`. Linux and macOS use the same `curl` commands.

## 9. Quality gates

Run from the repository root. These are the commands CI uses (`.github/workflows/ci.yml`).

| Gate                            | Command                                                       |
| ------------------------------- | ------------------------------------------------------------- |
| Python unit tests (no database) | `uv run python -m pytest tests/unit`                          |
| Python lint                     | `uv run ruff check .`                                         |
| Python types                    | `uv run mypy`                                                 |
| Frontend and package types      | `pnpm -r run typecheck`                                       |
| Frontend and package unit tests | `pnpm -r run test`                                            |
| JavaScript lint                 | `pnpm lint`                                                   |
| Build                           | `pnpm build`                                                  |
| Frontend isolation              | `pnpm check:isolation -- zogo-cloud zogo-home`                  |
| Workspace validation            | `uv run python scripts/validate_workspace.py --fast`          |
| Secret scan, whole tree         | `uv run python scripts/secret_scan.py`                        |
| Database integration tests      | see [DATABASE-SETUP.md](DATABASE-SETUP.md) section 8          |
| End-to-end tests                | `pnpm exec playwright install chromium`, then `pnpm test:e2e` |

State of the gates, as recorded in [SHIPPING-CLEANUP.md](SHIPPING-CLEANUP.md): `ruff check` reported 0
findings, and `mypy` reported 67 errors in 21 files (mostly `apps/zogo-cloud/domain`, `skeleton/packages/agent-runtime`,
`skeleton/packages/model-gateway`, some tests and migrations). So `uv run mypy` is known to fail today. I did not
re-run `mypy` while writing this guide, so the count may have changed.

## 10. Build for deployment

`scripts/dev.py` is for local use only. Hosted processes are started directly by the host, from the same
Python environment (`uv sync --frozen --all-packages` in the build step). The authoritative steps,
environment tables and secrets rules are in [DEPLOYMENT.md](DEPLOYMENT.md). In short:

1. Frontends: one static build per app, each with its own `VITE_*` values.

   ```powershell
   pnpm --filter @zogo/cloud-web build
   pnpm --filter @zogo/home-web build
   pnpm --filter @zogo/status-desk-web build
   ```

   Output is in `apps/<app>/dist`. Do not set `VITE_ZOGO_AUTH_MODE=local-test` in a hosted build. The
   frontends call `/api/v1` on their own origin, and the API has no CORS middleware (I found none under
   `services/`), so host the API behind the same origin or add a rewrite rule for `/api`. Check this
   against your host before launch.

2. Migration job, once per release, before the API and worker: `alembic upgrade head` (and the Status Desk
   tree) with `ZOGO_ENV` and `ZOGO_MIGRATION_DATABASE_URL` only.
3. API, one long-running process:

   ```text
   uvicorn zogo_api.main:create_app_from_env --factory --host 0.0.0.0 --port $PORT
   ```

4. Worker, one long-running process: `zogo-mission-worker`. It serves no HTTP and needs no OIDC variables.
5. Set `ZOGO_ENV=staging` or `production` and `ZOGO_AUTH_MODE=oidc` for the API and worker. Provide the
   database, storage, model and OIDC variable names listed in [DEPLOYMENT.md](DEPLOYMENT.md). Inject
   secrets from the host's secret store; never commit them or put them in `VITE_*` values. The seed
   refuses in `staging` and `production`.

Recommended shape: static hosting for each frontend, long-running processes for the API and the worker,
managed PostgreSQL, S3-compatible object storage. No hosting provider is verified yet; see
[hosting-matrix.md](hosting-matrix.md) and check quotas, sleep behavior and worker support first.

Docker is not required for local work. The repository ships no Dockerfile or container setup today. If a
host needs one, it would be a deployment-only addition, not a prerequisite.

## 11. Troubleshooting

| Symptom                                                                                                 | Cause and fix                                                                                                                                                                                                                          |
| ------------------------------------------------------------------------------------------------------- | -------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| `ZOGO_ENV must be 'local' or 'test'; refusing to start anything`                                        | `dev.py` refuses other values, and an unset `ZOGO_ENV`. Set `ZOGO_ENV=local` in `.env`. Check for a stale value in your shell: `Get-ChildItem Env:ZOGO_ENV`.                                                                           |
| `required env variable names missing: ...`                                                              | Add exactly those names to the repo-root `.env` (blank counts as missing). The templates are `.env.example` and `apps/<app>/domain/env.example`. For role URLs run `uv run python scripts/derive_role_urls.py`.                            |
| `role URL user names ... user is not the expected role`                                                 | A role URL uses the wrong user. `ZOGO_DATABASE_URL` must use `zogo_platform`, and so on; on Supabase `<role>.<project-ref>`.                                                                                                           |
| API exits with `privileged_database_role: role has BYPASSRLS` (or `is a superuser`, or `owns relation`) | `ZOGO_DATABASE_URL` or an app URL points at the admin or migration role. Use the `zogo_platform` and `zogo_app_*` URLs. See [DATABASE-SETUP.md](DATABASE-SETUP.md) section 1.                                                          |
| API exits with `invalid configuration variable NAME [code]`                                             | `build/dev/api.log` lists each bad variable by name, without its value. Fix those variables.                                                                                                                                           |
| `insecure_auth_mode: local_test auth is not allowed in this environment`                                | `ZOGO_ENV` is `staging` or `production` with `ZOGO_AUTH_MODE=local_test`. Use `oidc` there, or `ZOGO_ENV=local` locally.                                                                                                               |
| `ports free ... already in use: 8000, 5173, 5174`                                                       | A previous run or another program holds the port. Run `pnpm dev:stop`. To find the owner: `Get-NetTCPConnection -LocalPort 8000` (Linux: `lsof -i :8000`). The Vite servers use `--strictPort`, so they will not move to another port. |
| `no 200 from /api/v1/ready within 300s`                                                                 | The API is up but the database or migrations are not ready. Read `build/dev/api.log`, then run `pnpm dev:migrate`.                                                                                                                     |
| Check reports `api reachable` as FAIL                                                                   | `pnpm check` does not start the stack. Run `pnpm dev` first, or use `pnpm check:boot`.                                                                                                                                                 |
| Frontend loads but shows an auth error                                                                  | With `pnpm dev` the subject is `cloud-test` or `home-test`, which is not seeded (section 6).                                                                                                                                           |
| Vite starts but the app has no config, or the API URL is empty                                          | `VITE_ZOGO_*` variables are missing. `pnpm dev` sets them. When starting alone with `pnpm dev:cloud` or `pnpm dev:home`, create `apps/<app>/.env.local` from `.env.example`.                                                           |
| `pnpm dev` seems to ignore a change in `.env`                                                           | A same-named variable is already set in your shell and wins. List names with `Get-ChildItem Env:ZOGO_* \| Select-Object -ExpandProperty Name` and remove the stale one with `Remove-Item Env:<NAME>`.                                  |
| `.\scripts\dev.ps1` is blocked                                                                          | Use `uv run python scripts/dev.py <command>`, or `powershell -ExecutionPolicy Bypass -File scripts\dev.ps1 <command>`.                                                                                                                 |
| Playwright says the browser is missing                                                                  | `pnpm exec playwright install chromium`.                                                                                                                                                                                               |
| Database errors during migrate or seed                                                                  | See the table in [DATABASE-SETUP.md](DATABASE-SETUP.md) section 9.                                                                                                                                                                     |
