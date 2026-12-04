# ZOGO developer guide

This guide explains how the ZOGO repository is organised, what the platform gives every
application, the rules contributors follow, and how to build your own application on the
foundation. It assumes you have completed [QUICK_START.md](QUICK_START.md) and have a running
local stack.

Repository: <https://github.com/FiddyGachie/Zogo>

Where this guide is short, it links to the detailed document instead of copying it:

| Topic                                     | Document                                                               |
| ----------------------------------------- | ---------------------------------------------------------------------- |
| Clone to running                          | [QUICK_START.md](QUICK_START.md)                                       |
| Configure, run, check, build for hosting  | [docs/APP-SETUP.md](docs/APP-SETUP.md)                                 |
| Database roles, Supabase, test databases  | [docs/DATABASE-SETUP.md](docs/DATABASE-SETUP.md)                       |
| Building a new domain (full reference)    | [docs/NEW-DOMAIN-GUIDE.md](docs/NEW-DOMAIN-GUIDE.md)                   |
| Hosting and deployment                    | [docs/DEPLOYMENT.md](docs/DEPLOYMENT.md)                               |
| Tested versions                           | [docs/compatibility.md](docs/compatibility.md)                         |
| Shared UI shell design                    | [docs/design/cloud-ux-rationale.md](docs/design/cloud-ux-rationale.md) |
| Sample data                               | [config/sample-data/README.md](config/sample-data/README.md)           |
| Error codes                               | [docs/API-ERRORS.md](docs/API-ERRORS.md)                               |
| Product, system design, engineering rules | [SPEC.md](SPEC.md), [DESIGN.md](DESIGN.md), [CLAUDE.md](CLAUDE.md)     |

ZOGO Home is a simulator-first application. It is not a replacement for smoke alarms, certified
safety systems, emergency services or human judgment. Simulated Home actions do not physically
protect a real household.

---

## 1. Architecture overview

ZOGO is a **modular monolith with a bounded worker**. The API, mission engine, policy engine,
evidence store and app registry are Python packages in one workspace. The API and the mission worker
are two processes started from the same codebase. Frontends are separate Vite applications that share
a UI package. There is no Docker requirement, no Kubernetes and no microservice per module.

### 1.1 The core abstraction: a mission

A **mission** is a durable, permission-bounded unit of work. It moves through planning, running,
approval, verification and a truthful terminal state:
`queued`, `planning`, `running`, `awaiting_approval`, `verifying`, `succeeded`, `failed`,
`cancelled`, `needs_attention`. A mission cannot reach `succeeded` unless every required verification
rule has a persisted `passed` check backed by observed evidence. A model saying "done" is not proof.

### 1.2 Diagram

```text
 apps/<app>/web (separately deployable frontends, React + TypeScript + Vite)
 ┌────────────────┐ ┌────────────────┐ ┌──────────────────┐ ┌────────────┐
 │ zogo-cloud/web │ │ zogo-home/web  │ │ status-desk/web  │ │ portal/web │
 │ :5173          │ │ :5174          │ │ :5175            │ │ :5176      │
 └───────┬────────┘ └───────┬────────┘ └────────┬─────────┘ └────────────┘
       │  all use skeleton/packages/ui (@zogo/ui) and skeleton/packages/contracts
       │  Vite dev proxy:  /api  ->  127.0.0.1:8001
       ▼
 skeleton/api  (FastAPI, zogo_api.main:create_app_from_env)        :8001
   authentication ► tenant resolution ► app check ► route handler
       │  finds apps through the `zogo.apps` entry point group
       ▼
 apps/<app>/domain   zogo-cloud   zogo-home   status-desk
   (skeleton/template = scaffold source)
   manifest, settings, routes, tools, mission types, verifiers, policies
       │ register into
       ▼
 skeleton/packages/  platform_core · mission-core · policy · agent-runtime ·
            model-gateway · evidence · observability · contracts · ui
       │
       ▼
 PostgreSQL (one database)            skeleton/worker
   schemas: platform, app_cloud,        (zogo-mission-worker) claims missions
   app_home, app_status_desk,           with a lease, runs tasks, verifies
   zogo_migrations                      │
   one login role per app + RLS         └── same domain registrations as the API
```

### 1.3 Directory map

| Path                               | Contents                                                                                                                                                |
| ---------------------------------- | ------------------------------------------------------------------------------------------------------------------------------------------------------- |
| `apps/<app>/`             | One folder per application: `zogo-cloud`, `zogo-home`, `status-desk`, `portal`. Each has a `README.md`, a `web/` frontend (own `package.json`, `@zogo/<name>-web`) and, except the portal, a `domain/` Python package. |
| `apps/<app>/web/`         | The app's separately deployable frontend.                                                                                                                         |
| `skeleton/api/`                    | The HTTP application: `zogo_api` package and the composition root `app_modules.py`.                                                                     |
| `skeleton/worker/`                 | The mission execution entry point (`zogo_worker`, console script `zogo-mission-worker`).                                                                |
| `skeleton/packages/platform_core/` | Auth adapter, request context, tenant resolution, database engine and guards, app registry and manifest validation, settings, seed.                     |
| `skeleton/packages/mission-core/`  | Mission state machine, task graph, scheduler, approvals, action receipts, evidence service, verification engine, tool registry.                         |
| `skeleton/packages/policy/`        | Deterministic, deny-by-default policy evaluation.                                                                                                       |
| `skeleton/packages/evidence/`      | Evidence ingestion and provenance helpers.                                                                                                              |
| `skeleton/packages/agent-runtime/` | `AgentRuntime` interface, tool broker, structured output validation, and the Strands adapter. Strands is imported only inside the adapter directory.    |
| `skeleton/packages/model-gateway/` | Provider-neutral `ModelGateway` interface, fake gateway, retry and rate limiting, provider adapters.                                                    |
| `skeleton/packages/observability/` | Correlation ids, redaction, OpenTelemetry hooks.                                                                                                        |
| `skeleton/packages/contracts/`     | TypeScript contracts (Zod) shared by frontends.                                                                                                         |
| `skeleton/packages/ui/`            | `@zogo/ui`: `ZogoApp`, `AppShell`, navigation, bento grid, `RemoteView`, auth session, tokens and styles.                                               |
| `apps/zogo-cloud/domain/`          | ZOGO Cloud: repository and scan-file evidence, risk scoring, forecasts, approval-gated remediation.                                                     |
| `apps/zogo-home/domain/`           | ZOGO Home: simulated sensors, rules, incidents, simulated containment.                                                                                  |
| `apps/status-desk/domain/`         | Status Desk: the third app, with its own Alembic tree.                                                                                                  |
| `skeleton/template/`               | Unrendered scaffold used by `scripts/new_app.py`. Excluded from the workspace, ruff and mypy.                                                           |
| `skeleton/migrations/`             | The root Alembic tree (`platform`, mission engine, Cloud and Home revisions).                                                                           |
| `tests/`                           | `unit/`, `integration/`, `contract/`, `compat/`, `e2e/`, `fixtures/`.                                                                                   |
| `scripts/`                         | `dev.py` (local stack), `new_app.py` (scaffold), `load_sample_data.py`, `validate_workspace.py`, boundary and release checks.                           |
| `config/`                          | Sample data and model-profile configuration.                                                                                                            |
| `docs/`                            | Setup, deployment, threat model, evidence, verification and reconciliation reports.                                                                     |
| `.kiro/`                           | Steering, specs, hooks and custom agents for Kiro IDE.                                                                                                  |

The Python workspace members are listed in the root `pyproject.toml` (`apps/*/domain`,
`skeleton/api`, `skeleton/worker`, and the Python packages; `skeleton/template` is excluded). The
JavaScript workspace is `pnpm-workspace.yaml`: `apps/*/web`, `skeleton/packages/contracts` and
`skeleton/packages/ui`, so a new `apps/<app>/web` and `apps/<app>/domain` join automatically.

### 1.4 What the platform gives every app

You do not rebuild any of the following.

| Capability                                        | How it works                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                    |
| ------------------------------------------------- | --------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| **Auth adapter**                                  | OIDC-compatible adapter in `platform_core`. In `ZOGO_AUTH_MODE=local_test` the API accepts `Bearer test:<subject>` for the seeded users of issuer `zogo-local`. That mode is refused in staging and production (`insecure_auth_mode`). OIDC needs `ZOGO_OIDC_ISSUER` and `ZOGO_OIDC_AUDIENCE`.                                                                                                                                                                                                                  |
| **Tenant isolation**                              | The tenant is resolved server-side from the caller's membership (`X-Zogo-Tenant` only selects among tenants the caller belongs to). A `tenant_id` in a query or body is rejected (`422 client_tenant_id_rejected`). A tenant you do not belong to is `403 tenant_not_permitted`; a foreign resource id is `404`, the same as an unknown id.                                                                                                                                                                     |
| **Row-level security and per-app database roles** | Every tenant table has `ENABLE` and `FORCE ROW LEVEL SECURITY` and a policy on `platform.current_tenant()` and `platform.current_app()`. The API and worker connect as restricted roles (`zogo_platform`, `zogo_app_<app>`), never as the migration role. At startup each connection's role is checked and the process exits with `privileged_database_role` if it is a superuser, has `BYPASSRLS`, or owns a relation. The tenant setting is transaction-local, so it cannot leak through a pooled connection. |
| **Mission engine with proof-carrying evidence**   | Durable missions, a task graph, leases and heartbeats, bounded retries, deadlines, cancellation, idempotency keys, action receipts, an append-only audit trail, and an evidence register with provenance labels (`observed`, `reported`, `inferred`, `assumed`, `disputed`). An uncertain side effect is never retried blindly; the mission moves to `needs_attention`.                                                                                                                                         |
| **Policy and approvals**                          | Deny by default for write-capable tools. Sensitive operations require approval bound to an immutable action hash, with an expiry. Policy is revalidated immediately before execution. Denied or expired approvals cannot execute. Self-approval is disallowed by default.                                                                                                                                                                                                                                       |
| **Verification**                                  | Each mission type declares required verification rules. The engine records `passed`, `failed` or `skipped` per check from a persisted verifier result. A mission with no required rule can never succeed.                                                                                                                                                                                                                                                                                                       |
| **Observability**                                 | Correlation ids on requests and missions, structured logs with redaction, OpenTelemetry hooks (export only when `OTEL_EXPORTER_OTLP_ENDPOINT` is set). Grafana is optional.                                                                                                                                                                                                                                                                                                                                     |
| **Agent runtime and model gateway**               | Optional agents behind `AgentRuntime` with a tool allowlist, step, time, retry and token budgets, and schema-validated output. Provider and model are selected by server-side configuration.                                                                                                                                                                                                                                                                                                                    |
| **Shared UI shell**                               | `@zogo/ui`: sign-in, tenant picker, app switcher, responsive shell (rail, icon rail, bottom bar), glass tokens, 12-column bento grid, loading/empty/error/success regions.                                                                                                                                                                                                                                                                                                                                      |

---

## 2. Repository conventions and steering rules

The steering files in [.kiro/steering/](.kiro/steering/) are always on for Kiro and are the
contributor rules for humans too. The committed files are `tech.md`, `structure.md`, `security.md`,
`quality.md`, `product.md`, `agents-and-missions.md`, `cloud-security.md` and `home-safety.md`.
[CLAUDE.md](CLAUDE.md) is the long form.

**Technology** ([tech.md](.kiro/steering/tech.md))

- Frontend React + TypeScript + Vite. API Python + FastAPI + Pydantic v2. Agents: Strands Agents
  Python SDK behind an internal runtime interface. Data: PostgreSQL + Alembic.
- Package managers: **pnpm** for JavaScript, **uv** for Python. Tests: pytest, Vitest, Playwright.
- Constraints: no Docker prerequisite, no Kubernetes, no microservice per module, no unrestricted
  agent tools, no client-trusted tenant ids, no success state without verification. Pin versions only
  after compatibility is tested and record them in [docs/compatibility.md](docs/compatibility.md).

**Structure** ([structure.md](.kiro/steering/structure.md))

- `apps/` frontends, `skeleton/api/` HTTP, `skeleton/worker/` execution entry points, `skeleton/packages/` reusable
  capabilities, `apps/<app>/domain/` domain policies, agents, tools, workflows and verifiers,
  `skeleton/migrations/`, `tests/`, `.kiro/`.
- Keep business logic out of UI components and route handlers. Use service/domain functions and
  repository interfaces. Do not duplicate core code between applications. A domain must not import
  another domain, and the platform must never import a domain.

**Security** ([security.md](.kiro/steering/security.md)): see section 8.

**Quality** ([quality.md](.kiro/steering/quality.md))

- Strict TypeScript and typed Python public interfaces. Validate external input and model output with
  schemas. Tests accompany implementation, including negative tests for authorization and tenant
  isolation. Deterministic code for policy, calculations, state transitions and verification.
- Explicit loading, empty, error and success UI states. Accessible keyboard and semantic UI.
- Every mission has correlation ids and durable audit events.
- Update specs and tasks when implementation changes. Do not mark work complete without executed test
  evidence.

**Product** ([product.md](.kiro/steering/product.md)): the core is domain-neutral; domain logic lives
in `apps/<app>/domain/` and app manifests. Do not claim guaranteed prediction of future breaches. Do not claim
simulated Home actions physically protect a real household.

**Code style that tooling enforces**

- Python: ruff (`E, F, I, B, UP, S`, line length 100) and mypy in strict mode. Type hints on public
  functions. Explicit timeouts on network calls. No swallowed exceptions. No global mutable state.
  Dependency injection for providers and adapters.
- TypeScript: strict mode, no `any` unless documented, runtime validation at API boundaries.

---

## 3. Daily workflow

Run from the repository root.

### 3.1 Start, stop and check the stack

| Command                                                                      | What it does                                                                                                                        |
| ---------------------------------------------------------------------------- | ----------------------------------------------------------------------------------------------------------------------------------- |
| `pnpm dev:setup`                                                             | `uv sync --all-packages` then `pnpm install`.                                                                                       |
| `pnpm dev:migrate`                                                           | `alembic upgrade head` for the root tree, then each `apps/*/domain/alembic.ini` tree.                                               |
| `pnpm dev:seed`                                                              | Idempotent local tenants and users: alice, bob, carol, dave (issuer `zogo-local`).                                                  |
| `pnpm dev`                                                                   | API :8001, mission worker, cloud-web :5173, home-web :5174, status-desk-web :5175, portal-web :5176. Waits up to 300 s per service. |
| `pnpm dev:cloud`, `pnpm dev:home`, `pnpm dev:status-desk`, `pnpm dev:portal` | One frontend alone (API must already be running).                                                                                   |
| `pnpm dev:sample-data`                                                       | Loads synthetic sample data through the HTTP API.                                                                                   |
| `pnpm check`                                                                 | User-view smoke checks against the running stack. `pnpm check:boot` starts and stops the stack itself.                              |
| `pnpm dev:stop`                                                              | Kills the process trees recorded in `build/dev/pids.json`.                                                                          |

The portal (`apps/portal/web`, `@zogo/portal-web`, port 5176) is a static page with no sign-in and no API calls. `pnpm dev:portal` runs it alone; `pnpm dev` starts it with the rest of the stack (it is an entry in `FRONTENDS` in `scripts/dev.py`, so the port preflight and readiness checks cover it).

`dev.py` refuses `migrate`, `seed`, `start` and `check` unless `ZOGO_ENV` is `local` or `test`, forces
`ZOGO_AUTH_MODE=local_test` on its children, and prints variable names only. Logs go to
`build/dev/*.log`.

### 3.2 Lint, types and tests

| Language / scope    | Lint                                   | Types                                     | Tests                                                                                 |
| ------------------- | -------------------------------------- | ----------------------------------------- | ------------------------------------------------------------------------------------- |
| Python              | `uv run ruff check .`                  | `uv run mypy` (no args)                   | `uv run python -m pytest tests/unit` (no database needed)                             |
| Python, one domain  | `uv run ruff check apps/my-app/domain` | `uv run mypy`                             | `uv run python -m pytest apps/my-app/domain/tests`                                    |
| Python, database    | n/a                                    | n/a                                       | `uv run python -m pytest tests/integration` (needs `ZOGO_TEST_DATABASE_URL`, see 7.3) |
| TypeScript          | `pnpm lint` (ESLint over JS and MJS)   | `pnpm -r run typecheck`                   | `pnpm -r run test` (Vitest)                                                           |
| TypeScript, one app | n/a                                    | `pnpm --filter @zogo/cloud-web typecheck` | `pnpm --filter @zogo/cloud-web test`                                                  |
| Browser             | n/a                                    | n/a                                       | `pnpm exec playwright install chromium`, then `pnpm test:e2e`                         |
| Build               | n/a                                    | n/a                                       | `pnpm build` (all frontends)                                                          |

If Vitest times out starting its workers on a loaded machine, run one worker on threads:
`pnpm --filter @zogo/cloud-web test -- --pool=threads --maxWorkers=1`.

Other gates, as used by CI (`.github/workflows/ci.yml`):

| Gate                     | Command                                                           |
| ------------------------ | ----------------------------------------------------------------- |
| Workspace validation     | `uv run python scripts/validate_workspace.py --fast`              |
| Import boundaries        | `uv run python scripts/check_import_boundaries.py`                |
| Frontend isolation       | `pnpm check:isolation -- zogo-cloud zogo-home`                    |
| Secret scan              | `uv run python scripts/secret_scan.py`                            |
| Third-app reuse boundary | `uv run python scripts/check_reuse_boundary.py --app status_desk` |

At the time of writing, [docs/SHIPPING-CLEANUP.md](docs/SHIPPING-CLEANUP.md) records that
`uv run mypy` reported errors (67 in 21 files). That count was not re-measured for this guide; run
the command to see the current state before you rely on it.

### 3.3 Before you commit

1. Run the focused tests for what you changed, then the unit suite.
2. Run `uv run ruff check .`, `uv run mypy` and `pnpm -r run typecheck`.
3. Run `uv run python scripts/validate_workspace.py --fast`.
4. Never commit `.env`, tokens, passwords or keys. `pre-commit` and `scripts/secret_scan.py` look for
   them.
5. Update the relevant spec `tasks.md` only according to section 4.

---

## 4. Working with Kiro specs

Open the repository root in Kiro IDE. Specs live in `.kiro/specs/<feature>/`:

| Spec                  | Scope                                                      |
| --------------------- | ---------------------------------------------------------- |
| `platform-foundation` | Auth, tenancy, migrations, API and UI foundation, registry |
| `mission-engine`      | Missions, tasks, approvals, receipts, verification         |
| `agent-runtime`       | Agent runtime, model gateway, Strands adapter              |
| `cloud-security`      | ZOGO Cloud                                                 |
| `home-safety`         | ZOGO Home                                                  |
| `reuse-validation`    | Third app, boundary checks, release evidence               |

Each spec folder has `requirements.md`, `design.md`, `tasks.md` and `tasks.meta.json`. The workflow
is requirements, then design, then tasks. Custom agents are in `.kiro/agents/` (architect, backend
engineer, frontend engineer, security reviewer, test engineer). The hook
`.kiro/hooks/spec-task-validation.json` runs `python scripts/validate_workspace.py --fast` after a spec
task.

**The marking rule.** A `tasks.md` checkbox is checked only when every sub-bullet is implemented and
an existing test covers it, and you have **executed** that test. Reading the code is not evidence.
Database tasks without an executed run stay unchecked. When a check cannot run, leave the task open and
write down why. When requirements change, update requirements, design and tasks together.

**Reconciliation reports.** Each spec has a report in `docs/verification/`:
`platform-foundation-reconciliation.md`, `mission-engine-reconciliation.md`,
`agent-runtime-reconciliation.md`, `cloud-security-reconciliation.md`,
`home-safety-reconciliation.md` and `reuse-validation-reconciliation.md`. A report re-checks every
checkbox against code and tests and lists what is verified, what is partial and what is open. Read the
report before you pick up work in an area, and update it when you close tasks. Acceptance evidence is
recorded under `docs/evidence/` (see [docs/ACCEPTANCE-MATRIX.md](docs/ACCEPTANCE-MATRIX.md)).

---

## 5. Build your own app, end to end

A domain app is a Python package under `apps/<name>/domain/` plus an optional frontend under
`apps/<app>/web/`. It adds no code to `skeleton/packages/`, `skeleton/api/` or `skeleton/worker/`. This section walks
the whole path with `my_app` as the example id. [docs/NEW-DOMAIN-GUIDE.md](docs/NEW-DOMAIN-GUIDE.md)
is the detailed reference for each pattern; read it alongside.

### 5.1 Scaffold

```powershell
uv run python scripts/new_app.py --app-id my_app --title "My App" --out apps/my-app/domain
```

- `--app-id` must match `^[a-z][a-z0-9_]{2,31}$`. `--title` is 1 to 60 characters of letters, digits,
  space, `_`, `.` and `-`. `--out` must be empty or absent.
- It renders the template into a temporary directory, validates it, and moves it into place only if
  everything passes. Success prints `SCAFFOLD_OK my_app apps/my-app/domain`. Failure prints one of
  `INVALID_APP_ID`, `INVALID_TITLE`, `TARGET_NOT_EMPTY`, `TEMPLATE_RENDER_ERROR`, `PYPROJECT_INVALID`,
  `ENTRY_POINT_INVALID`, `MANIFEST_INVALID` and writes nothing.

### 5.2 What each generated file is

```text
apps/my-app/domain/
  pyproject.toml        package metadata and the entry point  my_app = "zogo_my_app.app:get_app"
  manifest.yaml         identity, module allowlist, required permissions, storage prefix
  env.example           every ZOGO_MY_APP_* variable, with a comment line each
  TEMPLATE_VERSION
  zogo_my_app/
    app.py              App definition; MODULES maps module names to objects
    registration.py     register_my_app(registries): the five-stage hook
    settings.py         validated settings (env_prefix ZOGO_MY_APP_)
    models.py           Pydantic entities and input models
    repositories.py     storage Protocol plus an in-memory implementation
    services.py         business rules
    routes.py           HTTP translation only
    tools.py            read-only example tool, registration and adapter
    mission_types.py    mission type specs and required verification rules
    verifiers.py        independent postcondition checks
    policies.py         default policy rules
  tests/                conftest and tests for settings, services and registration
  migrations/           alembic.ini skeleton, versions/, README.md (no revision yet)
  frontend/README.md    step list for apps/my-app/web
```

### 5.3 Register the package

1. **Entry point.** The scaffold's `pyproject.toml` has
   `[project.entry-points."zogo.apps"]` mapping `my_app` to `zogo_my_app.app:get_app`. The API and
   worker discover apps through this group. The platform never imports your package by name.
2. **Workspace membership.** The root `pyproject.toml` lists `apps/*/domain` as workspace members, so run
   `uv sync --all-packages` and the new member (and `uv.lock`) are picked up. `skeleton/template` is
   excluded.
3. **Type-check and test paths.** Add `"apps/my-app/domain"` to `[tool.mypy] mypy_path` and to
   `[tool.pytest.ini_options] pythonpath` in the root `pyproject.toml`, next to `apps/zogo-cloud/domain`.
4. **Environment.** Copy the lines of `apps/my-app/domain/env.example` into `.env`. The API exits at
   startup, naming the variable, if `ZOGO_DATABASE_URL_MY_APP`, `ZOGO_STORAGE_ACCESS_KEY_MY_APP` or
   `ZOGO_STORAGE_SECRET_KEY_MY_APP` is missing for any discovered app. `dev.py` also reads the
   `Required` comment lines of each `apps/<app>/domain/env.example` when it checks variable names.
5. **Smoke test.** `uv run python -m pytest apps/my-app/domain/tests`.

The registration hook runs five ordered stages and exits the process (before binding a port or claiming
a mission) if any fails: tools, agent definitions, mission types, verifiers, policy rules. Duplicate
registrations are refused. Details: NEW-DOMAIN-GUIDE section 3.

### 5.4 Manifest

`manifest.yaml` is validated by `platform_core.registry.manifest.AppManifest`. Unknown keys are
rejected, and so is any key named `secret`, `password`, `token` or `api_key` at any depth.

```yaml
manifest_version: 1
app_id: my_app
display_name: "My App"
description: Reviews items for a tenant.
modules:
  - my_app_routes
  - my_app_tools
  - my_app_mission_types
  - my_app_agents
  - my_app_verifiers
  - my_app_policies
required_permissions:
  - my_app.items.read
storage_prefix: my_app/
```

Every manifest module must be a key of `MODULES` in `app.py` and the reverse. Name permissions
`<app_id>.<resource>.<action>`. `required_permissions` lists what your enabled tools use and nothing
else.

### 5.5 Database migration pattern

Persistence is optional until you need it; the scaffold works with an in-memory repository (per process,
so the API and worker do not share it). To persist, follow `apps/status-desk/domain/` (`alembic.ini`,
`migrations/env.py`, `migrations/versions/0001_status_desk_schema.py`):

- **Own tree.** Version table `alembic_version_my_app` in schema `app_my_app`, run after the root tree,
  connecting with `ZOGO_MIGRATION_DATABASE_URL` only. Revisions: `0001_my_app_schema`,
  `0002_my_app_<change>`. Revision ids stay under 32 characters.
- **Role.** The first revision creates `zogo_app_my_app` as `NOLOGIN NOSUPERUSER NOBYPASSRLS NOCREATEDB
NOCREATEROLE NOINHERIT NOREPLICATION`, owning nothing. Its login password comes from
  `ZOGO_DB_PASSWORD_MY_APP` when set (never set it empty).
- **Row-level security.** Each tenant table has `tenant_id uuid NOT NULL` and
  `app_id text NOT NULL CHECK (app_id = 'my_app')`, then `ENABLE` and `FORCE ROW LEVEL SECURITY` and:

  ```sql
  CREATE POLICY tenant_app_isolation ON app_my_app.item
    USING (tenant_id = platform.current_tenant() AND app_id = platform.current_app())
    WITH CHECK (tenant_id = platform.current_tenant() AND app_id = platform.current_app());
  ```

  Policies call `platform.current_tenant()` and `platform.current_app()`. Do not invent session
  variables of your own.

- **Grants.** `REVOKE ALL` first, then `GRANT USAGE` on the schema, `SELECT, INSERT` per table, and
  column-level `UPDATE` only where needed. Add `USAGE` on schema `platform`, `EXECUTE` on the two helper
  functions and `SELECT` on `platform.app_installation`.
- **Installing the app for a tenant.** A tenant can use an app when `platform.app_installation
(id, tenant_id, app_id)` has a row for it. The platform seed installs only `cloud` and `home`; add
  your own demo-data step for local and test only.
- **Reversible.** `downgrade()` drops this revision's tables in reverse order and revokes its grants.
  Roles are dropped only when `ZOGO_MIGRATION_DROP_ROLES=1`.
- **Wiring.** `dev.py migrate` runs each `apps/<app>/domain/alembic.ini` it finds at the domain root (names
  starting with `_` are skipped). The scaffold puts the skeleton under `migrations/`; copy it up and set
  `script_location`, as Status Desk does. A domain's `migrations/env.py` has the same module name as the
  root one, so add it to `[tool.mypy] exclude` as Status Desk's is.

Then replace the in-memory repository with a SQL repository implementing the same Protocol and return it
from `services.default_service`. Routes, tools and verifiers do not change.

### 5.6 Settings naming

- Domain variables: `ZOGO_<APP_ID>_<FIELD>`, for example `ZOGO_MY_APP_EXAMPLE_SETTING`.
- Platform per-app variables, owned by the platform: `ZOGO_DATABASE_URL_MY_APP`,
  `ZOGO_STORAGE_ACCESS_KEY_MY_APP`, `ZOGO_STORAGE_SECRET_KEY_MY_APP` (required),
  `ZOGO_APPROVAL_TTL_SECONDS_MY_APP` (optional) and `ZOGO_DB_PASSWORD_MY_APP`.
- `settings.py` defines a `BaseSettings` with `env_prefix="ZOGO_MY_APP_"`, `frozen=True` and
  `validate_default=True`; use `SecretStr` for secrets. `get_settings()` is cached;
  tests call `get_settings.cache_clear()`. Invalid values raise an error that names the variable and
  never echoes the value.
- Every variable goes into `env.example` with one comment line saying what it is and whether it is
  required or optional. Never put a real secret in `env.example`.

### 5.7 Routes

Routes translate HTTP only. The scaffold mounts under `/api/v1/my_app`.

- Authenticate and resolve the tenant with `get_request_context`; use `ctx.tenant_id`. Never read a
  tenant from the body, query or path.
- Use `require_app` and compare its result with your own `app_id`, so an installed sibling app cannot
  reach your routes.
- Writes require `Role.MEMBER`, `ADMIN` or `OWNER`; viewers get `forbidden`.
- Raise `ApiError(code, message)` with an existing code (`validation_error`, `not_found`, `forbidden`).
  A code that is not in `zogo_api.errors.ERROR_STATUS` raises at construction, and adding one is a core
  change. See [docs/API-ERRORS.md](docs/API-ERRORS.md).
- Routes import no database session or engine.

### 5.8 Tools, sensitivity and approval

A tool is enabled only when it has a `ToolRegistration` (the declaration) and a `ToolAdapter` (the
code), registered together with `ToolRegistry.register(registration, adapter)`.

| Sensitivity                                                                | Policy result                                                                                        |
| -------------------------------------------------------------------------- | ---------------------------------------------------------------------------------------------------- |
| `read`                                                                     | Needs every permission in `permissions`. Must be `idempotent_safe`.                                  |
| `write`                                                                    | Needs a matching policy rule. Requires approval when the tool or the rule sets `approval_mandatory`. |
| `destructive`, `security_control`, `production_change`, `device_actuation` | Always `require_approval`, whatever the rule says.                                                   |

Registry rules: no empty `permissions`; no `shell`, `filesystem` or `network_unrestricted` permission;
a `read` tool must be `idempotent_safe`; one registration per `(name, version)`. Set
`additionalProperties: false` on every input schema. Tool input never carries a tenant; the adapter reads
`context.tenant_id`.

A write-capable tool needs all of: `idempotent_safe=False`, `approval_mandatory=True`, a `PolicyRule`
with `approval_mandatory=True` and `allow_self_approval=False`, an idempotency key, an action receipt,
and a verifier that re-reads the target system afterwards. Do not add it to `build_tool_entries()` until
all of those exist. The scaffold's `example_write_registration()` shows the shape and stays
unregistered.

### 5.9 Mission types

A `MissionTypeSpec` has `app_id`, `mission_type` (for example `my_app_review`), an `inputs_schema`
(JSON Schema 2020-12, checked at startup), `required_capabilities`, and `tasks` as `NewTask` entries
with `depends_on`. Prefer a deterministic task list; use an agent only where interpretation is needed.
Mark `idempotent_safe=True` only for tasks safe to repeat after a worker crash. An uncertain write is
never retried; the mission moves to `needs_attention`.

### 5.10 Verifiers: no success without evidence

A verifier implements `async verify(ctx: VerificationContext) -> VerifierResult`. The engine decides the
verdict from the persisted result:

| Result                                                                                                           | Verdict   |
| ---------------------------------------------------------------------------------------------------------------- | --------- |
| `skipped_reason` set, `observed is None`, verifier missing, timeout (default 30 s) or exception                  | `skipped` |
| `observed == rule.expected` and at least one `evidence_ids` entry is an `observed` evidence item of this mission | `passed`  |
| anything else                                                                                                    | `failed`  |

Each mission type needs at least one required rule (`RuleSpec`) registered with
`registries.mission_types.add_rules`; otherwise it is refused with `invalid_mission_type`. A failed
required check gives `verification_failed`; a skipped or missing one gives `verification_incomplete`;
only all-passed gives `succeeded`. External evidence is something observed outside the mission's own
narrative: a fresh read of the system of record, a provider receipt checked against that system, a
checksum of stored bytes, a second sensor reading. It never includes a model's statement or the tool's
own output. Return `skipped_reason` when the source cannot be read; never report `passed` for a check you
could not perform. The scaffold's `ItemsReadableVerifier` cites no evidence item and therefore records
`failed`; that is the safe default, and you must record an `observed` evidence item through
`mission_core.services.evidence_service` to make it pass.

### 5.11 Policies

`policies.py` returns `PolicyRule`s that `register_my_app` adds to the policy collector. Policy is
deterministic and deny-by-default. Test that a write without a rule is denied, and that a rule that
sets `approval_mandatory` produces a pending approval instead of an execution.

### 5.12 Routes, store and module hooks

A module object in `MODULES` may expose `create_store()` (called once at API startup, kept in
`app.state.module_stores[app_id][module_name]`), `build_router()` (mounted under `/api/v1`, with your
`/my_app` prefix) and `register_app(registries)`.

### 5.13 Frontend on `@zogo/ui`

Create `apps/my-app/web/` modelled on `apps/status-desk/web/` (the smallest reference) or
`apps/zogo-cloud/web/` (the richest).

1. `package.json` with the name `@zogo/my_app-web`, a dependency `"@zogo/ui": "workspace:*"`, and the
   scripts `dev`, `build`, `preview`, `typecheck`, `test` as in `apps/portal/web/package.json`.
   `apps/*/web` is already in `pnpm-workspace.yaml`, so run `pnpm install` afterwards.
2. `src/main.tsx` renders the shell, as `apps/zogo-cloud/web/src/main.tsx` does:

   ```tsx
   <ZogoApp
     config={parseZogoEnv(import.meta.env)}
     brand="My App"
     navigation={MY_APP_NAVIGATION}
     footer={<p>One honest sentence about what this app can and cannot do.</p>}
   >
     <Routes routes={MY_APP_ROUTES} notFound={<NotFoundPage />} />
   </ZogoApp>
   ```

   Import `@zogo/ui/styles.css` once. `ZogoApp` supplies the session, sign-in, tenant picker and app
   switcher and wraps your pages in `AppShell`, the only component that renders `<main>`. Pages must
   not render `<main>`.

3. **Config.** `VITE_ZOGO_APP_ID=my_app` must equal the server `app_id` (it is sent unchanged as
   `X-Zogo-App`). Also `VITE_ZOGO_API_BASE_URL=/api/v1` and `VITE_ZOGO_AUTH_MODE=local-test` for local
   work. Only public values go in `VITE_*`; they are embedded in the bundle.
4. **Dev server.** `vite.config.ts` proxies `/api` to `http://127.0.0.1:8001` and uses a strict port.
   It calls `guardAuthMode()`, so `vite build` fails with `local-test` auth unless
   `VITE_ZOGO_ALLOW_LOCAL_TEST_BUILD=1`.
5. **Navigation.** Define the section list in one file, as `CLOUD_NAVIGATION` does in
   `apps/zogo-cloud/web/src/components/Frame.tsx`: each item has a route, a label, a Material Symbols icon
   name and whether it is primary on the mobile bottom bar (up to three primary items plus "More").
   Layout: 248 px labelled rail at 1280 px and wider, 72 px icon rail from 768 to 1279 px, bottom bar
   below 768 px.
6. **Layout.** Use `BentoGrid` and `BentoCell` (12 columns; spans respond to the grid's own width via
   container queries). Use `RemoteView` for every data region so you always render exactly one of
   loading, error, empty or success. Icons are Material Symbols Outlined from the self-hosted
   `material-symbols` package; do not add a third-party font origin.
7. **Rules.** Import only from `@zogo/ui`; do not import another app. Add a component to `skeleton/packages/ui`
   only when two apps need it. Keep business logic out of components. Render API text as text, because it
   is untrusted. Never send a tenant id in a URL or body; the client sends the selected workspace only as
   `X-Zogo-Tenant`. Each view needs keyboard access, semantic HTML and a visible focus ring.
8. **Sample mode rules** (if you add one; Cloud has it, Home and Status Desk deliberately do not).
   Fixtures live in the client and no network request is made for data while sample mode is on. Live and
   sample data are never mixed on one screen. Label everything: a banner, a `SAMPLE` badge and
   fictional identifiers (no real CVE ids). Write actions are disabled and send nothing. The flag is a
   build-time constant that is off in production builds unless explicitly enabled. Do not add sample mode
   to Home: simulator output is already labelled `SIMULATED`, and fixtures would blur that label.

### 5.14 Add the app to `dev.py` and the ports

`scripts/dev.py` defines the ports at the top of the file (`API_PORT = 8001`, `CLOUD_PORT = 5173`,
`HOME_PORT = 5174`, `STATUS_DESK_PORT = 5175`) and a `FRONTENDS` tuple of
`(label, pnpm package, port, app id, suggested subject)`. `FRONTEND_PORTS` is derived from it, so the
port-free check, the readiness wait and the frontend checks pick up a new entry. To have `pnpm dev`
start your frontend:

1. Choose a free port above the existing ones (5176 is the portal's; the next free number is yours).
2. Add a `(label, "@zogo/my_app-web", <port>, "my_app", "my_app-test")` row to `FRONTENDS`.
3. Add a root `package.json` script `"dev:my_app": "pnpm --filter @zogo/my_app-web dev"`.
4. Give the Vite config that port with `strictPort: true`.

Until you do, run it alone: `pnpm --filter @zogo/my_app-web dev`. The port **8000 is not available** on
the development machine (VMware's `VMS_SMC` holds it); the API is on **8001**.

### 5.15 Sample data

`config/sample-data/` holds one folder per app (`cloud/`, `home/`, `status-desk/`) with a
`dataset.json`, loaded by `scripts/load_sample_data.py` through the HTTP API with the seeded users
(`APPS = ("cloud", "home", "status-desk")` in the script). To add your own: put a synthetic
`dataset.json` under `config/sample-data/my_app/`, extend the loader with a section for it, and keep the
rules: nothing real (no real repository names, CVE, GHSA or other advisory ids, personal data or
devices), idempotent by stable names, a missing API feature is a SKIP with the reason (never faked), and
negative tenant checks. Run it with `pnpm dev:sample-data` and read
`build/dev/sample-data-report.md`.

### 5.16 Tests

Write tests with the code, not at the end.

| Kind                       | Where                                      | Notes                                                                                                                                                       |
| -------------------------- | ------------------------------------------ | ----------------------------------------------------------------------------------------------------------------------------------------------------------- |
| Unit                       | `apps/my-app/domain/tests/`, `tests/unit/` | No database. Settings, services, registration, policy decisions, verifier verdicts.                                                                         |
| Contract                   | `tests/contract/`                          | Adapter and provider contracts, shared across implementations.                                                                                              |
| Integration                | `tests/integration/`                       | Real PostgreSQL. **Disposable database only.**                                                                                                              |
| Tenant-isolation negatives | both                                       | For every route and repository method: tenant B cannot read, change or count tenant A's rows; foreign id is `404`; a body or query `tenant_id` is rejected. |
| Authorization negatives    | both                                       | A viewer cannot write; a write tool without a policy rule is denied; a member cannot decide an approval; self-approval is refused.                          |
| Frontend                   | `apps/my-app/web/src/*.test.tsx`           | Vitest with jsdom: loading, empty, error and success states.                                                                                                |
| End-to-end                 | `tests/e2e/`                               | Playwright with axe accessibility scans.                                                                                                                    |

**Integration tests on a disposable database.** They need `ZOGO_TEST_DATABASE_URL` (the `zogo_platform`
role on the test database) and, for most, `ZOGO_TEST_ADMIN_DATABASE_URL` (the migration role). They fail,
rather than skip, when `ZOGO_TEST_DATABASE_URL` is unset. Create a second database for them
(`CREATE DATABASE zogo_test OWNER zogo_admin;`) and never point them at data you want to keep. The
destructive migration round trips (`alembic downgrade base`) are off by default; they need
`ZOGO_ALLOW_DESTRUCTIVE_TESTS=1` and `-m migration_roundtrip`. When a downgrade leaves a dirty database,
`scripts/reset_test_database.py` (guarded; `--dry-run` first) drops the ZOGO schemas. Details and the
timeouts built into the harness: [docs/DATABASE-SETUP.md](docs/DATABASE-SETUP.md) sections 7 and 8.

### 5.17 Boundary checks

`scripts/validate_workspace.py` (run it with `--fast`; the flag is accepted but currently changes
nothing) bundles the structure checks, including:

- README setup text must not reference a Dockerfile, a docker-compose file or a Kubernetes manifest.
- Every `requires-python` lower bound must be at least the Strands Agents minimum.
- Every pinned dependency must appear in [docs/compatibility.md](docs/compatibility.md).
- **B rules (agent runtime)**: B1 no Strands import outside the adapter directory; B2 mission-core,
  policy, evidence, workers, API and domains do not import the Strands adapter or model-gateway
  providers; B3 no `strands-agents-tools` dependency; B4 agent-runtime and model-gateway contain no
  `eval`, `exec`, dynamic import or `subprocess`; B5 agent-runtime references no mission-engine write
  function; B6 no provider model-id literal under `skeleton/packages/` or `apps/*/domain/` (use a model profile and an
  environment variable); B8 only the tool broker modules reference `fenced_tx_factory`.
- **H rules (Home)**: H1 no platform file imports the Home domain, with no exception; H2 no Home
  identifier in core Python outside an allowlisted migration; H3 forbidden imports inside Home and the
  Home frontend; H4 no ambient clock or randomness in Home outside `clock.py` and `prng.py`; H5 no
  `eval`/`exec`/dynamic import in Home; H6 the tool catalog's sensitivities and name pattern; H7 Home
  routes import no database session or engine; H8 the Home tool set is exactly its seven tools and no
  actuation route exists; H9 gate document, README disclaimer and synthetic-only fixtures; H10 no banned
  Home claim in `docs/` or the built Home bundle.
- Cloud boundary checks (`check_cloud_boundaries`) and the reuse spec's file checks.

Other checks: `scripts/check_import_boundaries.py` (aggregate import-boundary rules B1 to B8 of the
reuse-validation design, exit 0 clean, 1 violation, 2 unreadable input),
`pnpm check:isolation -- <app>` (a frontend builds with the other apps absent), and
`scripts/check_reuse_boundary.py --app <app>` (a domain app was added without editing core paths; CI
runs it for `status_desk`).

Rule of thumb that keeps these green: a domain imports from `platform_core`, `mission_core`,
`agent_runtime` and `policy`; nothing in the platform imports a domain; one domain never imports
another; Strands appears only in its adapter; no model-id literals; no shell or filesystem tools.

### 5.18 Completion checklist

A domain is done when every item is true **and you have run the check**, not just read the code.

1. `new_app.py` printed `SCAFFOLD_OK`; `uv sync --all-packages` ran; the directory is on `mypy_path` and
   pytest `pythonpath`.
2. `manifest.yaml` validates; modules match `MODULES`; `required_permissions` lists only what enabled
   tools use.
3. Every setting is in `settings.py` and `env.example` with a comment; invalid values fail without
   echoing; no secret is committed.
4. Models are strict; every repository method takes `tenant_id`; tests show tenant B cannot see
   tenant A.
5. Routes take the tenant from `RequestContext`, check the app header against your `app_id`, use
   existing error codes and import no database code.
6. Each enabled tool has a registration and an adapter; write-capable tools are approval-mandatory with a
   policy rule, idempotency key and receipt; a test shows a write without a rule is denied.
7. Each mission type has an inputs schema, tasks and at least one required rule.
8. Each required rule names a registered verifier that reads an independent source and cites observed
   evidence; a test shows it skips when the source is unreadable.
9. The database revision creates the role, RLS policies on `platform.current_tenant()` and
   `platform.current_app()`, least-privilege grants and a tested downgrade, and the install row exists for
   the demo tenant (or you state in the README that the app stays in memory).
10. `apps/my-app/web` builds with the other apps absent (`node scripts/check_frontend_isolation.mjs
my-app`) and `VITE_ZOGO_APP_ID` equals the server `app_id`.
11. These exit 0: `uv run python -m pytest apps/my-app/domain/tests`, `uv run ruff check`, `uv run mypy`,
    `uv run python scripts/validate_workspace.py --fast`, `uv run python scripts/check_import_boundaries.py`.
    Docs and UI text claim nothing your verifiers cannot back.

---

## 6. Where to learn from the reference apps

| App         | Path                                                | Learn from it                                                                                                           |
| ----------- | --------------------------------------------------- | ----------------------------------------------------------------------------------------------------------------------- |
| ZOGO Home   | `apps/zogo-home/domain/`, `apps/zogo-home/web/`     | Ordered five-stage registration, simulator-first design, one write-capable tool behind approval.                        |
| ZOGO Cloud  | `apps/zogo-cloud/domain/`, `apps/zogo-cloud/web/`   | Route and store wiring, a large validated settings class, tool declarations, deterministic verifiers, sample workspace. |
| Status Desk | `apps/status-desk/domain/`, `apps/status-desk/web/` | A third app with its own Alembic tree and a Vite frontend on `@zogo/ui`.                                                |

Read them as references, not templates to copy. The scaffold in `skeleton/template/` is the starting
point.

---

## 7. Configuration and databases for contributors

1. **Local environment** is `ZOGO_ENV=local` with `ZOGO_AUTH_MODE=local_test`. Staging and production use
   `oidc`, explicit role URLs (never derived) and a host secret store. `scripts/dev.py` never runs a
   hosted environment.
2. **Roles.** Alembic, the seed and the reset script use the migration role (`zogo_admin` locally). The
   API and worker use `zogo_platform` and `zogo_app_*`. Never swap them.
3. **Test database.** Use a separate database (`zogo_test`) for integration tests. See section 5.16.
4. Optional per-feature variables (worker, mission engine, agent runtime, model gateway, Home simulator,
   Cloud limits, OpenTelemetry) are documented one comment line each in `.env.example` and
   `apps/<app>/domain/env.example`.

---

## 8. Security model for contributors

These rules are not optional. They come from [.kiro/steering/security.md](.kiro/steering/security.md) and
[CLAUDE.md](CLAUDE.md).

- **Deny by default.** Everything is read-only unless a policy rule, a permission and, where required, an
  approval allow a write. Write-capable tools are denied until a rule exists. Revalidate authorization
  immediately before the side effect.
- **Least privilege** per user, agent and tool. An agent definition declares a tool allowlist, permission
  scope, timeout and budgets. No unrestricted shell, filesystem, network, browser or cloud-admin tools.
  Review every MCP tool's permissions if you enable MCP.
- **No client-trusted tenant ids.** The tenant comes from the stored membership on the server. Reject a
  `tenant_id` in a body or query. Enforce tenant and app boundaries in the repository layer and in
  database row-level security. A foreign resource id answers `404`.
- **Secrets only in the environment.** Never in code, prompts, logs, audit events, frontend `VITE_*`
  values, test fixtures or docs. Docs and templates use placeholders such as `change-me`. Redact on the
  way out; `dev.py` scans its own logs and responses for your secret values.
- **Approvals for sensitive writes.** Production changes, destructive actions, security-control changes
  and real-world device actuation require human approval bound to an immutable action hash with an
  expiry. Persist the action intent, idempotency key, provider receipt and the postcondition check. A
  denied or expired approval cannot execute. The approver is not the requester.
- **Prompt-injection separation.** Documents, logs, repositories, tickets, issue text and tool output are
  untrusted data. Keep instructions and retrieved content in separate channels, never let retrieved text
  change tool policy, and test with the injection corpus (`injection` pytest marker). Never execute shell
  commands sourced from agent output or documents.
- **Models cannot assert success.** A model may summarise and reason over evidence; it may not invent
  evidence or override policy. Success requires a verifier that read an independent source.
- **Honest claims.** ZOGO Cloud produces probabilistic risk assessments from imported scan files; it does
  not run scanners and does not claim to predict future breaches. Never invent CVEs, exploit status or
  telemetry. ZOGO Home actions are simulated by default; simulated results are labelled `SIMULATED`.
  ZOGO Home is not a replacement for smoke alarms, certified safety systems, emergency services or human
  judgment. [README.md](README.md) lists what ZOGO does not claim.

---

## 9. Current status and known gaps

ZOGO is under active development, and many tasks are open. The authoritative records are
[MILESTONES.md](MILESTONES.md) and the per-spec reports in `docs/verification/*-reconciliation.md`.

As recorded in the reconciliation summary in MILESTONES.md (dated 2026-11-19, evidence on disk, no tests
run during that pass), checked tasks per spec were:

| Spec                | Checked / total |
| ------------------- | --------------: |
| Platform foundation |        59 / 102 |
| Mission engine      |         57 / 98 |
| Agent runtime       |         7 / 102 |
| Cloud security      |         4 / 116 |
| Home safety         |        13 / 143 |
| Reuse validation    |         2 / 146 |
| **All**             |   **142 / 707** |

Those counts may have changed since; open the reports for the current state. Gaps that are stated in the
repository documents:

- The release gate has not passed ([docs/evidence/RELEASE-STATUS.md](docs/evidence/RELEASE-STATUS.md)).
  Only items with recorded execution evidence are treated as verified. No hosted deployment is recorded.
- Strands Agents 1.65.0 is pinned, but compatibility is **not** established: the probes are not real
  behavioural probes yet, and no provider or quota has been tested. Model portability is claimed only at
  `contract_level` ([docs/compatibility.md](docs/compatibility.md)).
- ZOGO Cloud: GitHub access is stub/fixture-only; it reads imported SARIF, pip-audit and npm-audit files
  and does not execute scanners. Remediation is approval-gated and fails closed without configured policy
  and independent verification. Seeded evaluation metrics are fixture results, not real-world accuracy.
- ZOGO Home: simulator only. No real device adapter exists, and containment fails closed until approval and
  the fenced executor are fully wired.
- Status Desk: the seed does not install it, and its routes answer 404 under `/api/v1`, so it has no
  backend data on the local stack. Third-app reuse is not yet proven (core-edit guard baseline and
  reuse-validation tasks are mostly open).
- The Cloud and Home route stores are in memory; data is lost on API restart.
- The mission catalog is empty on the local stack until a domain supplies mission types, so `pnpm check`
  skips the mission and approval checks.
- OIDC sign-in in the frontends is not implemented (local-test sign-in only); the API-side OIDC adapter
  exists.
- Storage isolation is recorded as `adapter_prefix_only`.
- Lint and type state: see section 3.2; re-run before you trust any count in a document.

When you close work, update the spec `tasks.md`, the matching reconciliation report and, if a
user-visible claim changes, [docs/compatibility.md](docs/compatibility.md) and the README together.
