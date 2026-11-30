# ZOGO — Kiro-First Developer Pack

ZOGO is a reusable, full-stack foundation for building agentic applications whose agents investigate, plan, execute permitted actions, verify outcomes, and preserve evidence.

ZOGO Home is a demonstration. It is not a replacement for smoke alarms, certified safety
systems, emergency services or human judgment.

## Reference applications

- **ZOGO Cloud** — software/infrastructure reliability, security posture investigation, attack-path risk analysis, and controlled recovery.
- **ZOGO Home** — household hazard detection, investigation, containment workflows, and verification using simulated devices first and real integrations later.

## Kiro is the development environment

This repository is designed to be built through Kiro IDE using committed steering, feature specs, custom agents, and hooks. Kiro is the primary development workflow; the runtime applications are ordinary deployable software and do not depend on Kiro being installed.

## Read in this order

1. `IDEA.md` — product and differentiation.
2. `SPEC.md` — full product and system requirements.
3. `DESIGN.md` — architecture and key contracts.
4. `CLAUDE.md` — coding-agent implementation rules (also useful as a human engineering guide).
5. `TASKS.md` — staged build roadmap.
6. `.kiro/steering/` — persistent Kiro project context.
7. `.kiro/specs/` — requirements, design and implementation tasks for each major workstream.

## Important implementation rules

- Do not introduce Docker or require containers for local development or deployment.
- Keep the initial architecture modular-monolith / small-service oriented, not microservice-heavy.
- Build Cloud and Home as distinct applications with separate deployments and data boundaries.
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
- Hosting: two independently hosted frontends and a small managed Python API/worker deployment. Provider and free-tier limits must be revalidated before launch.

Agent provider portability is currently claimed only at `contract_level`; no second real provider
has been verified live. Live portability will be claimed only with recorded evidence in
`docs/evidence/model-gateway-live.json`.

## Local setup

Prerequisites: Python 3.12 or newer, Node.js 24, PostgreSQL 15 or newer, `uv` 0.8.3, and
pnpm 10.33.0. Tested versions are recorded in [docs/compatibility.md](docs/compatibility.md).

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

Start the API and a reference frontend in separate terminals:

```text
uv run uvicorn zogo_api.main:create_app_from_env --factory --reload
pnpm dev:cloud
```

For ZOGO Home, run `pnpm dev:home` instead. Unit tests do not require a database:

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

`scripts/start_and_check.py` boots the API, the mission worker and both Vite apps from a
disposable local database, checks them over HTTP as the seeded users, prints a PASS/FAIL/SKIP
report and stops every process it started (including on Ctrl+C or failure). It refuses to run
unless `ZOGO_ENV` is `local` or `test`, forces `ZOGO_AUTH_MODE=local_test` for its children, and
prints only variable names, never values.

If PowerShell blocks the wrapper, run it as
`powershell -ExecutionPolicy Bypass -File scripts\start_and_check.ps1 <flags>` or call the Python
script directly with `uv run python scripts/start_and_check.py <flags>`.

```powershell
.\scripts\start_and_check.ps1                       # full run (needs the database variables in .env)
.\scripts\start_and_check.ps1 --no-db               # tool and auth-envelope checks only
.\scripts\start_and_check.ps1 --skip-frontend       # API and worker only
.\scripts\start_and_check.ps1 --keep-running        # leave services up afterwards
uv run python scripts/start_and_check.py --mission-type cloud=<registered_type>
```

Logs and the report are written to `build/start_and_check/` (`report.md`, `report.json`, `*.log`).
The exit code is 0 only when no check failed, 1 on a failed check and 2 when a precondition
(environment, tools, variable names, free ports) was not met. A SKIP means the behaviour was not
exercised. Mission launch is skipped until a domain registers a mission type and you pass it with
`--mission-type`. The approval check is skipped while no mission produces a pending approval.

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

## Demo credentials

No secret, password, token or key is committed. Demo accounts are listed by Identity_Key issuer and subject:
the local test issuer is `zogo-local`, with subjects such as `demo-owner` and `demo-member`. Passwords and
tokens are delivered outside the repository. Hosted demo account disable date: 2027-12-31.
The `test:<subject>` form works only with `ZOGO_ENV=local` or `ZOGO_ENV=test`.

## What ZOGO does not claim

ZOGO does not claim breach prediction, household safety, real-time protection,
live provider verification, or independently verified hosting uptime.

## Simulation boundaries

Simulated elements are `home_sensor_events`, `home_device_action`, the `fake` model profile in CI,
`local_test_auth` in CI, and provider stubs. Acceptance items Z-004, Z-007, Z-010 and Z-011 rely
on these boundaries where recorded.

## Provider quotas and free-tier caveats

No hosting provider is selected as verified. See [docs/hosting-matrix.md](docs/hosting-matrix.md).
Every provider figure must be reverified before a public demo.

## Model provider portability

The current `Portability_Claim_Level` is `contract_level`, matching `docs/compatibility.md`.
Live portability is not claimed.

## Evidence

Executed evidence is recorded under [docs/evidence/acceptance/](docs/evidence/acceptance/) and
[docs/evidence/RELEASE-STATUS.md](docs/evidence/RELEASE-STATUS.md). The release gate has not passed.

## Status

This pack is an implementation blueprint. It does not claim that code, integrations, hosted apps, predictive accuracy, security certification, or acceptance tests already exist. Kiro must implement and verify each stage.

ZOGO Cloud imports SARIF, `pip-audit` and `npm audit` result files; it does not execute security
scanners. GitHub is stub/fixture-only and is not verified against the live service. Cloud
remediation remains approval-gated and fails closed without configured policy and independent
verification. Seeded fixture metrics are recorded at
[docs/evidence/cloud-evaluation.json](docs/evidence/cloud-evaluation.json), not as live or
real-world performance evidence.
