# ZOGO

ZOGO is a reusable, full-stack foundation for building agentic applications whose agents investigate, plan, execute permitted actions, verify outcomes, and preserve evidence.

ZOGO Home is a demonstration. It is not a replacement for smoke alarms, certified safety systems, emergency services or human judgment.

## Start here

- [QUICK_START.md](QUICK_START.md): from clone to a running, checked local stack.
- [DEVELOPERS.md](DEVELOPERS.md): architecture, repository conventions, security rules, and how to build your own app on the foundation.

## Repository layout: one skeleton, two applications

ZOGO is a skeleton with two separate applications built on it. Each application lives in its own folder under `apps/`, with its own frontend (`web/`) and backend domain (`domain/`), and neither one edits the skeleton.

```text
apps/
  zogo-cloud/      Application 1: ZOGO Cloud   (README.md, web/, domain/)
  zogo-home/       Application 2: ZOGO Home    (README.md, web/, domain/)
  status-desk/     Third app, proof of reuse   (README.md, web/, domain/)
  portal/          Static homepage             (README.md, web/)
skeleton/
  packages/        Python and TypeScript packages shared by every app
  api/             FastAPI HTTP application
  worker/          Mission worker
  migrations/      Root Alembic tree
  template/        Scaffold used by scripts/new_app.py
scripts/  tests/  docs/  config/  .kiro/  .github/
```

[skeleton/README.md](skeleton/README.md) describes the shared core. Each app README is linked in the table under [Applications](#applications).

| Part                      | Folders                                                                           | What it holds                                                                                                              |
| ------------------------- | --------------------------------------------------------------------------------- | -------------------------------------------------------------------------------------------------------------------------- |
| Skeleton (shared core)    | `skeleton/packages/`, `skeleton/api/`, `skeleton/worker/`, `skeleton/migrations/` | Platform, mission engine, agent runtime, model gateway, policy, evidence, observability, contracts and the shared UI shell |
| Skeleton template         | `skeleton/template/`, `scripts/new_app.py`                                        | The starting point for a new application                                                                                   |
| Application 1: ZOGO Cloud | `apps/zogo-cloud/web/` (frontend), `apps/zogo-cloud/domain/` (backend domain)     | Security observability for code repositories                                                                               |
| Application 2: ZOGO Home  | `apps/zogo-home/web/` (frontend), `apps/zogo-home/domain/` (backend domain)       | Simulated household hazard investigation                                                                                   |
| Extra proof of reuse      | `apps/status-desk/web/`, `apps/status-desk/domain/`                               | A small third app added without editing the skeleton                                                                       |
| Portal                    | `apps/portal/web/`                                                                | Static homepage linking the apps and docs                                                                                  |

Boundary checks in `scripts/validate_workspace.py` fail the build if skeleton code imports application code.

## Applications

| Application                     | Port | Purpose                                                                                                                                 | README                                                   |
| ------------------------------- | ---- | --------------------------------------------------------------------------------------------------------------------------------------- | -------------------------------------------------------- |
| ZOGO Cloud (`cloud-web`)        | 5173 | Software/infrastructure reliability, security posture investigation, attack-path risk analysis and controlled recovery.                 | [apps/zogo-cloud/README.md](apps/zogo-cloud/README.md)   |
| ZOGO Home (`home-web`)          | 5174 | Household hazard detection, investigation and containment workflows, verified with simulated devices first and real integrations later. | [apps/zogo-home/README.md](apps/zogo-home/README.md)     |
| Status Desk (`status-desk-web`) | 5175 | Third application built on the shared core without modifying it.                                                                        | [apps/status-desk/README.md](apps/status-desk/README.md) |

All three use the API on port 8001 and keep separate data boundaries.

## Build your own domain

Cloud, Home and Status Desk are domains on one reusable core. To add another without touching the
core, scaffold a domain package:

```text
uv run python scripts/new_app.py --app-id my_app --title "My App" --out apps/my-app/domain
```

The command prints `SCAFFOLD_OK` and generates a manifest, settings, models, an in-memory
repository, a service, routes, a read-only tool, a mission type with a required verification
rule, a verifier, a policy rule and tests. Follow
[docs/NEW-DOMAIN-GUIDE.md](docs/NEW-DOMAIN-GUIDE.md) for registration, the database pattern, the
frontend and the completion checklist.

## Kiro is the development environment

This repository is designed to be built through Kiro IDE using committed steering, feature specs, custom agents, and hooks. Kiro is the primary development workflow; the runtime applications are ordinary deployable software and do not depend on Kiro being installed.

## Read in this order

1. `IDEA.md` — product and differentiation.
2. `SPEC.md` — full product and system requirements.
3. `DESIGN.md` — architecture and key contracts.
4. `CLAUDE.md` — coding-agent implementation rules (also useful as a human engineering guide).
5. `TASKS.md` — staged build roadmap.
6. `MILESTONES.md` — current milestone status.
7. `.kiro/steering/` — persistent Kiro project context.
8. `.kiro/specs/` — requirements, design and implementation tasks for each major workstream.

## Important implementation rules

- Do not introduce Docker or require containers for local development or deployment.
- Keep the initial architecture modular-monolith / small-service oriented, not microservice-heavy.
- Build each application as a distinct deployment with its own data boundary.
- Share the ZOGO core through stable interfaces, not copied code.
- Use Strands Agents (Python) for runtime agent execution.
- Treat model providers, storage, observability and integrations as replaceable adapters.
- Default to read-only investigation. Any write, destructive, financial, physical or production-changing action requires explicit policy authorization and, where configured, human approval.
- Never claim an action succeeded unless its target system confirms it.
- Predictive security means risk forecasting and attack-path analysis, not claims about future breaches.

## Initial stack direction

- Web: React + TypeScript + Vite.
- API: Python + FastAPI + Pydantic.
- Agents: Strands Agents SDK for Python.
- Data: PostgreSQL; Supabase is the initial managed implementation, accessed through a repository boundary.
- Auth: managed OIDC provider; Supabase Auth is the initial reference adapter.
- Storage: S3-compatible object storage; Supabase Storage is the initial reference adapter.
- Model gateway: provider-neutral interface; Fireworks is an initial provider candidate, not a hard dependency.
- Observability: OpenTelemetry instrumentation; Grafana is an optional backend.
- Hosting: independently hosted frontends and a small managed Python API/worker deployment. Provider and free-tier limits must be revalidated before each release.

Agent provider portability is currently claimed only at `contract_level`; no second real provider
has been verified live. Live portability will be claimed only with recorded evidence in
`docs/evidence/model-gateway-live.json`.

## Local setup

Prerequisites: Python 3.12 or newer, Node.js 24, PostgreSQL 15 or newer, `uv` 0.8.3, and
pnpm 10.33.0. Tested versions are recorded in [docs/compatibility.md](docs/compatibility.md).

- Database setup (local PostgreSQL or Supabase): [docs/DATABASE-SETUP.md](docs/DATABASE-SETUP.md)
- App setup, from clone to running and checked: [docs/APP-SETUP.md](docs/APP-SETUP.md)

From the repository root:

```text
uv sync --locked --all-groups
pnpm install --frozen-lockfile
```

Install the Playwright browser when running the end-to-end accessibility checks:

```text
pnpm exec playwright install chromium
pnpm test:e2e
```

Create a local environment file from the placeholders:

```powershell
# Windows PowerShell
Copy-Item .env.example .env
```

```sh
# Linux or macOS
cp .env.example .env
```

Set the PostgreSQL URLs and migration-role credentials for your disposable local database in
`.env`; see [docs/DATABASE.md](docs/DATABASE.md). Do not use a production database for local
development or tests. Apply the current schema and validate the workspace:

```text
uv run alembic upgrade head
uv run python scripts/validate_workspace.py --fast
```

Start the API and one frontend in separate terminals (the API port is 8001, matching
`scripts/dev.py`):

```text
uv run uvicorn zogo_api.main:create_app_from_env --factory --reload --port 8001
pnpm dev:cloud
```

For ZOGO Home, run `pnpm dev:home` instead; for Status Desk, `pnpm dev:status-desk`. Unit tests do not require a database:

```text
uv run python -m pytest tests/unit
pnpm -r run typecheck
pnpm -r run test
```

Integration tests require a **disposable** PostgreSQL database configured by
`ZOGO_TEST_DATABASE_URL` and `ZOGO_TEST_ADMIN_DATABASE_URL`. The migration integration test
performs a downgrade and refuses to run unless `ZOGO_ALLOW_DESTRUCTIVE_TESTS=1` is set. See
[docs/DATABASE.md](docs/DATABASE.md) before running them.

## Run and check the app

`scripts/dev.py` drives the local stack. It needs no Docker and refuses `migrate`, `seed`, `start`
and `check` unless `ZOGO_ENV` is `local` or `test`. Children always get
`ZOGO_AUTH_MODE=local_test`. Only variable names are printed, never values. If a required name is
missing it stops and points at `scripts/derive_role_urls.py`.

```powershell
pnpm dev:setup                 # uv sync --all-packages, then pnpm install
pnpm dev:migrate               # alembic upgrade head, then the Status Desk tree (below)
pnpm dev:seed                  # idempotent local test tenants (alice, bob, carol, dave)
pnpm dev                       # API :8001, mission worker, cloud-web :5173, home-web :5174,
                               # status-desk-web :5175; waits up to 300 s per service
pnpm check                     # user-view smoke checks against the running stack
pnpm dev:stop                  # kill the recorded process trees (Ctrl+C in `pnpm dev` does too)
```

### Variables `pnpm dev` needs in the repo-root `.env`

Preflight reports names only. Required (it stops if any is missing or blank):

```text
ZOGO_ENV                                  (local or test)
ZOGO_MIGRATION_DATABASE_URL
ZOGO_DATABASE_URL, ZOGO_DATABASE_URL_CLOUD, _HOME, _STATUS_DESK   (derived by dev.py when unset)
ZOGO_STORAGE_ACCESS_KEY_CLOUD / _SECRET_KEY_CLOUD
ZOGO_STORAGE_ACCESS_KEY_HOME / _SECRET_KEY_HOME
ZOGO_STORAGE_ACCESS_KEY_STATUS_DESK / _SECRET_KEY_STATUS_DESK
```

For local dev, set `ZOGO_MIGRATION_DATABASE_URL` and the passwords `ZOGO_DB_PASSWORD_PLATFORM`,
`ZOGO_DB_PASSWORD_CLOUD`, `ZOGO_DB_PASSWORD_HOME`, `ZOGO_DB_PASSWORD_STATUS_DESK`, and leave the app
role URLs (`ZOGO_DATABASE_URL`, `ZOGO_DATABASE_URL_CLOUD`, `..._HOME`, `..._STATUS_DESK`) out of
`.env`. `dev.py` derives each unset URL in memory from the migration URL (scheme, host, port,
database, query), the role name and the percent-encoded password. On a Supabase pooler it keeps the
`<role>.<project-ref>` user convention. Without a password the role stays `NOLOGIN` and its URL
cannot be derived.

If you do set a role URL, its user and password must match the role and its `ZOGO_DB_PASSWORD_*`
value. `dev.py` fails with a message naming only the variables, for example `password in
ZOGO_DATABASE_URL does not match ZOGO_DB_PASSWORD_PLATFORM`. Quotes or spaces around a value also
fail. Before launching anything, `pnpm dev` connects once per role (`SELECT 1`, 5 s timeout) and
prints PASS or FAIL per role name with the server error, never the URL or password. Staging and
production never derive: the API and worker need explicit URLs there.

`uv run python scripts/derive_role_urls.py` still prints proposed URLs with a `<password>`
placeholder, for setups that must write the URLs out.

`pnpm dev:migrate` runs `alembic upgrade head` (root tree) and then
`alembic -c apps/status-desk/domain/alembic.ini upgrade head`. The Status Desk tree creates the role
`zogo_app_status_desk` and schema `app_status_desk`. Both trees connect with
`ZOGO_MIGRATION_DATABASE_URL` only, never with an app URL. Run the root tree first: the Status
Desk revision stops with a clear message if `platform.current_tenant()` is missing.

The same commands work without pnpm: `uv run python scripts/dev.py <command>` on any platform or
`.\scripts\dev.ps1 <command>` on Windows (if PowerShell blocks it, use
`powershell -ExecutionPolicy Bypass -File scripts\dev.ps1 <command>`). `pnpm build` builds all
three frontends. `pnpm check:boot` (`dev.py check --boot`) starts the stack for the run and stops it
afterwards.

`start` writes logs to `build/dev/*.log`, waits up to 300 s per service (`--ready-timeout`) for
`/api/v1/health`, `/api/v1/ready` and each Vite server, and kills the whole process tree on Ctrl+C (`taskkill /T /F` on Windows).
`check` signs in with local test tokens (`Bearer test:<subject>`) and writes
`build/dev/check-report.json` and `build/dev/check-report.md`. It exits 0 only when no check
failed, 1 on a failed check and 2 when a precondition (environment, tools, variable names, free
ports) was not met. A SKIP means the behaviour was not exercised and is not a pass:

- Mission create, replay and read are skipped until a domain registers a mission type and you pass
  it with `--mission-type APP=NAME`.
- The approval check is skipped while no mission produces a pending approval.
- The Playwright smoke test is skipped until `pnpm exec playwright install chromium` has run.
- With `--skip-frontend` the Vite servers and Playwright are skipped.

For production, see [docs/DEPLOYMENT.md](docs/DEPLOYMENT.md): `dev.py` is a local tool and never
runs with real OIDC.

## Limitations

- ZOGO Home actions are simulated by default; no real household actuation is implemented or claimed.
- ZOGO Cloud reads repositories with a read-only credential and runs no scanner of its own.
- Cloud forecasts are probabilistic and use seeded fixtures for evaluation.
- Storage isolation is recorded as `adapter_prefix_only` until a provider-prefix scoped implementation is verified.
- Provider quotas and free-tier availability may change; see `docs/hosting-matrix.md`.
- Advanced workflow, real device, multi-region and vector-search features are not in the MVP.

ZOGO Cloud produces probabilistic risk assessments; scenarios describe possible risks and do not assert future breach events.
Simulated ZOGO Home actions do not physically protect a real household.
ZOGO Home is not a replacement for smoke alarms, certified safety systems, emergency services or human judgment.

## Local test accounts

No secret, password, token or key is committed. `pnpm dev:seed` creates the local test subjects
`alice`, `bob`, `carol` and `dave` under the issuer `zogo-local`. Sign in locally with the
`test:<subject>` bearer form (for example `Bearer test:alice`). That form works only with
`ZOGO_ENV=local` or `ZOGO_ENV=test`; staging and production use a real OIDC provider.

## What ZOGO does not claim

ZOGO does not claim breach prediction, household safety, real-time protection,
live provider verification, or independently verified hosting uptime.

## Simulation boundaries

Simulated elements are `home_sensor_events`, `home_device_action`, the `fake` model profile in CI,
`local_test_auth` in CI, and provider stubs. Acceptance items Z-004, Z-007, Z-010 and Z-011 rely
on these boundaries where recorded.

## Provider quotas and free-tier caveats

No hosting provider is selected as verified. See [docs/hosting-matrix.md](docs/hosting-matrix.md).
Every provider figure must be reverified before relying on it for a release.

## Model provider portability

The current `Portability_Claim_Level` is `contract_level`, matching `docs/compatibility.md`.
Live portability is not claimed.

## Evidence

Executed evidence is recorded under [docs/evidence/acceptance/](docs/evidence/acceptance/) and
[docs/evidence/RELEASE-STATUS.md](docs/evidence/RELEASE-STATUS.md). The release gate has not passed.

## Status

ZOGO is under active development. Milestone status is tracked in [MILESTONES.md](MILESTONES.md),
and per-workstream reconciliation reports are in `docs/verification/*-reconciliation.md`
(see [docs/verification/](docs/verification/)). Those documents list what is verified and what is
still open; this README does not claim the work is complete. Nothing
here claims hosted availability, predictive accuracy or security certification; only items with
recorded execution evidence are treated as verified.

ZOGO Cloud imports SARIF, `pip-audit` and `npm audit` result files; it does not execute security
scanners. The `github` and `gitlab`
adapters can call the live services but are not verified against the live service. `local_fixture`
and `local_checkout` are development-only. Cloud
remediation remains approval-gated and fails closed without configured policy and independent
verification. Seeded fixture metrics are recorded at
[docs/evidence/cloud-evaluation.json](docs/evidence/cloud-evaluation.json), not as live or
real-world performance evidence.
