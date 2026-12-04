# Build a new ZOGO domain

This guide takes you from an empty directory to a registered, tested domain app. A domain is a
Python package under `apps/<name>/domain/` plus an optional frontend under `apps/<app>/web/`. It
adds no code to `skeleton/packages/`, `skeleton/api/` or `skeleton/worker/`.

Companion documents: [APP-SETUP.md](APP-SETUP.md) (run and check the stack),
[DATABASE-SETUP.md](DATABASE-SETUP.md) (roles and databases), [API-ERRORS.md](API-ERRORS.md)
(error codes), [DEPLOYMENT.md](DEPLOYMENT.md) (hosting).

Throughout, `my_app` is the app id and `MyApp` its class-name form.

## 1. Architecture overview

**The platform provides** (you do not rebuild any of it):

| Capability                            | Where it lives                                                                   | What your domain gets                                                                              |
| ------------------------------------- | -------------------------------------------------------------------------------- | -------------------------------------------------------------------------------------------------- |
| Authentication                        | `skeleton/packages/platform_core/platform_core/auth`, `skeleton/api`                      | An authenticated identity on every route.                                                          |
| Tenant isolation                      | `platform_core.request_context`, `tenant_resolution`, `zogo_api.dependencies`    | `RequestContext.tenant_id`, derived server-side. A tenant or app id in a request body is rejected. |
| Database roles and row-level security | `skeleton/migrations/` (root tree), `platform.current_tenant()`, `platform.current_app()` | A restricted role per app, and helper functions your policies call.                                |
| Mission engine                        | `skeleton/packages/mission-core`, `skeleton/worker`                                | Durable missions, task graph, leases, approvals, action receipts, verification.                    |
| Policy                                | `skeleton/packages/policy`                                                                | Deterministic, deny-by-default evaluation of write-capable tools.                                  |
| Agent runtime and model gateway       | `skeleton/packages/agent-runtime`, `skeleton/packages/model-gateway`                               | Optional agents behind the `AgentRuntime` interface.                                               |
| Observability                         | `skeleton/packages/observability`                                                         | Correlation ids, redaction, tracing hooks.                                                         |
| Frontend shell                        | `skeleton/packages/ui` (`@zogo/ui`)                                                       | Sign-in, tenant picker, app shell, mission views.                                                  |

**A domain adds** (all inside `apps/my-app/domain/`):

| Piece         | File                        | Purpose                                                     |
| ------------- | --------------------------- | ----------------------------------------------------------- |
| Manifest      | `manifest.yaml`             | Identity, module allowlist, permissions, storage prefix.    |
| Settings      | `zogo_my_app/settings.py`   | `ZOGO_MY_APP_*` variables, validated.                       |
| Models        | `models.py`                 | Pydantic entities and input models.                         |
| Repositories  | `repositories.py`           | Storage interface and an in-memory implementation.          |
| Services      | `services.py`               | Business rules.                                             |
| Routes        | `routes.py`                 | HTTP translation only.                                      |
| Tools         | `tools.py`                  | Narrow, typed, permission-scoped capabilities for missions. |
| Mission types | `mission_types.py`          | What a mission does and which checks it must pass.          |
| Verifiers     | `verifiers.py`              | Independent postcondition checks.                           |
| Policies      | `policies.py`               | Default policy rules.                                       |
| Registration  | `registration.py`, `app.py` | Ties the above to the platform.                             |

Dependency direction: the platform never imports a domain. The API finds your app through the
`zogo.apps` entry point in `pyproject.toml`. A domain must not import another domain.

## 2. Quick start

```bash
uv run python scripts/new_app.py --app-id my_app --title "My App" --out apps/my-app/domain
```

Rules: `--app-id` matches `^[a-z][a-z0-9_]{2,31}$`. `--title` is 1 to 60 characters of letters,
digits, space, `_`, `.` and `-` (it is rendered into code and YAML). `--out` must be empty or
absent. The script renders into a temporary directory and moves it into place only if every check
passes. On success it prints `SCAFFOLD_OK my_app <path>`; on failure it prints a code
(`INVALID_APP_ID`, `INVALID_TITLE`, `TARGET_NOT_EMPTY`, `TEMPLATE_RENDER_ERROR`,
`PYPROJECT_INVALID`, `ENTRY_POINT_INVALID`, `MANIFEST_INVALID`) and writes nothing.

What it generates:

```text
apps/my-app/domain/
  pyproject.toml        entry point  [project.entry-points."zogo.apps"]  my_app = "zogo_my_app.app:get_app"
  manifest.yaml
  env.example
  TEMPLATE_VERSION
  zogo_my_app/          app, registration, settings, models, repositories, services, routes,
                        tools, mission_types, verifiers, policies
  tests/                conftest and tests for settings, services and registration
  migrations/           alembic.ini skeleton, versions/, README.md (no revision yet)
  frontend/README.md    how to build apps/my-app/web
```

Make it live:

1. `uv sync --all-packages` (the workspace glob `apps/*/domain` picks the new member up and updates
   `uv.lock`).
2. Add `"apps/my-app/domain"` to `[tool.mypy] mypy_path` and `[tool.pytest.ini_options] pythonpath` in the
   root `pyproject.toml`, next to `apps/zogo-cloud/domain`. These are root settings, not core code.
3. `uv run pytest apps/my-app/domain/tests`.
4. Copy the lines of `apps/my-app/domain/env.example` into `.env`. The API exits at startup, naming the
   variable, if `ZOGO_DATABASE_URL_MY_APP`, `ZOGO_STORAGE_ACCESS_KEY_MY_APP` or
   `ZOGO_STORAGE_SECRET_KEY_MY_APP` is missing for any discovered app.
5. Add a database tree when you need persistence (section 5), then install the app for a tenant.

The scaffold works with no database: the in-memory repository serves local development.
In-memory data is per process, so the API and the worker do not share it.

## 3. Registration contract

The API and the worker call one hook per app, `register_my_app(registries)` in
`zogo_my_app/registration.py`. The platform reaches it through the App_Definition: every object
in `MODULES` (`app.py`) may expose a `register_app` attribute. The startup de-duplicates by
identity and calls it once with an `AppRegistries`.

Five stages run in this order. A failure logs `my_app_registration_failed` with the stage name
and exits with status 1, before a port is bound or a mission is claimed.

| #   | Stage            | Registry call                                                              | Source in the scaffold                                               |
| --- | ---------------- | -------------------------------------------------------------------------- | -------------------------------------------------------------------- |
| 1   | Tools            | `registries.tools.register(registration, adapter)`                         | `tools.build_tool_entries()`                                         |
| 2   | AgentDefinitions | `registries.agents.register(definition)`                                   | `registration.build_agent_definitions()` (empty)                     |
| 3   | MissionTypes     | `registries.mission_types.add(spec)` and `.add_rules(app_id, type, rules)` | `mission_types.build_mission_type_specs()`, `build_required_rules()` |
| 4   | Verifiers        | `registries.verifiers.add(name, verifier)`                                 | `verifiers.build_verifiers()`                                        |
| 5   | PolicyRules      | `registries.policy_rules.add(rule)`                                        | `policies.build_policy_rules()`                                      |

The tool registry and the mission-type, verifier and policy-rule collectors refuse duplicates
(`duplicate tool registration`, `duplicate mission type`, `duplicate verifier`,
`duplicate policy rule`), which is why registering the same app twice exits.

Extension points on a module object, read by name through `getattr`:

- `create_store()`: called once at API startup. The result is kept in
  `app.state.module_stores[app_id][module_name]`. Routes read it back.
- `build_router()`: returns an `APIRouter`, mounted under `/api/v1`. Your prefix is
  `/my_app`, so the scaffold serves `/api/v1/my_app/items`.
- `register_app(registries)`: the hook above.

Every key of `MODULES` must be listed in `manifest.yaml` `modules`, and every manifest module must
be a key of `MODULES` (`unknown_module` otherwise).

## 4. Manifest schema

`manifest.yaml` is validated by `platform_core.registry.manifest.AppManifest`. Unknown keys are
rejected, and so is any key named `secret`, `password`, `token` or `api_key` at any depth.

| Field                  | Type            | Rule                                                                                           |
| ---------------------- | --------------- | ---------------------------------------------------------------------------------------------- |
| `manifest_version`     | integer         | Must be `1`. Any other value is `unsupported_manifest_version`.                                |
| `app_id`               | string          | `^[a-z][a-z0-9_]{2,31}$`. Unique across loaded apps.                                           |
| `display_name`         | string          | 1 to 200 characters.                                                                           |
| `description`          | string          | At most 2000 characters. Required key.                                                         |
| `modules`              | list of strings | Each 1 to 128 characters and a key of `MODULES`.                                               |
| `required_permissions` | list of strings | Each 1 to 128 characters. Required key; may be empty, but declare what your enabled tools use. |
| `storage_prefix`       | string          | Exactly `<app_id>/`.                                                                           |
| `tools`                | list of strings | Optional. Each matches `^[a-zA-Z0-9_-]{1,64}$`.                                                |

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

ZOGO Home, which has one write-capable tool, declares six:
`home.readings.read`, `home.readback.read`, `home.sensors.read`, `home.incidents.read`,
`home.devices.read`, `home.valve.actuate`. Name permissions `<app_id>.<resource>.<action>`.

## 5. Database pattern

Persistence is optional until you need it. The working reference is `apps/status-desk/domain/`
(`alembic.ini`, `migrations/env.py`, `migrations/versions/0001_status_desk_schema.py`). The
scaffold's `migrations/README.md` has the full procedure; the rules are:

- **Separate tree.** Own version table `alembic_version_my_app` in schema `app_my_app`. It runs
  after the root tree and connects with `ZOGO_MIGRATION_DATABASE_URL`, never with
  `ZOGO_DATABASE_URL_MY_APP`.
- **Revision names.** `0001_my_app_schema`, then `0002_my_app_<change>`. Revision ids stay under
  32 characters.
- **Role.** The first revision creates `zogo_app_my_app` as `NOLOGIN NOSUPERUSER NOBYPASSRLS
NOCREATEDB NOCREATEROLE NOINHERIT NOREPLICATION`. It owns nothing.
- **Row-level security.** Each tenant table has `tenant_id uuid NOT NULL` and
  `app_id text NOT NULL CHECK (app_id = 'my_app')`, then `ENABLE` and `FORCE ROW LEVEL SECURITY`
  and one policy:

  ```sql
  CREATE POLICY tenant_app_isolation ON app_my_app.item
    USING (tenant_id = platform.current_tenant() AND app_id = platform.current_app())
    WITH CHECK (tenant_id = platform.current_tenant() AND app_id = platform.current_app());
  ```

  Policies call `platform.current_tenant()` and `platform.current_app()`. Do not use
  `current_setting('app.tenant_id')` or any session variable of your own.

- **Grants to `zogo_app_my_app`.** `REVOKE ALL` first, then `GRANT USAGE` on the schema,
  `SELECT, INSERT` per table, and column-level `UPDATE` only where needed. Add `USAGE` on schema
  `platform`, `EXECUTE` on the two helper functions and `SELECT` on `platform.app_installation`.
  Finish with `revoke_provider_access_sql` so Supabase API roles cannot reach the schema.
- **Installing the app.** There is no `apps` table. A tenant can use an app when
  `platform.app_installation (id, tenant_id, app_id)` has a row for it. Insert with
  `ON CONFLICT DO NOTHING`, scoped to the tenant, and only for demo data in `local` and `test`.
  The platform demo seed lists only `cloud` and `home`; keep your own seed step.
- **Reversible.** `downgrade()` drops this revision's tables in reverse order, revokes its grants
  with guarded statements and keeps the schema. The role is dropped only when
  `ZOGO_MIGRATION_DROP_ROLES=1`.
- **Wiring.** `scripts/dev.py migrate` finds `apps/<app>/domain/alembic.ini` at the domain root. The
  scaffold puts the skeleton in `migrations/`; copy it up and set `script_location` if you want
  `dev.py` to run it. `migrations/env.py` of a domain has the same module name as the root
  `skeleton/migrations/env.py`, so add it to `[tool.mypy] exclude` as Status Desk does.

Then replace `InMemoryMyAppRepository` with a SQL repository that implements the same Protocol
and return it from `services.default_service`. Routes, tools and verifiers do not change.

## 6. Settings pattern

- Domain variables are `ZOGO_<APP_ID>_<FIELD>`, for example `ZOGO_MY_APP_EXAMPLE_SETTING`.
- Platform per-app variables follow `ZOGO_<KIND>_<APP_ID>` and are owned by the platform:
  `ZOGO_DATABASE_URL_MY_APP`, `ZOGO_STORAGE_ACCESS_KEY_MY_APP`, `ZOGO_STORAGE_SECRET_KEY_MY_APP`
  (required), `ZOGO_APPROVAL_TTL_SECONDS_MY_APP` (optional).
- `settings.py` defines `MY_APP_Settings(BaseSettings)` with `env_prefix="ZOGO_MY_APP_"`,
  `frozen=True` and `validate_default=True`. Use `SecretStr` for secrets.
- `get_settings()` returns one cached instance (`functools.lru_cache`). `load_settings()` always
  re-reads the environment. Tests call `get_settings.cache_clear()`.
- Invalid values raise `MyAppSettingsError`, which names the variable and never echoes the value.
- Every variable goes into `env.example` with one comment line that says what it is and whether it
  is required or optional. `tests/unit/test_env_templates.py` enforces that for the reference apps.
  Never put a real secret in `env.example`.

## 7. Route pattern

```python
def build_router() -> APIRouter:
    router = APIRouter(prefix="/my_app")

    @router.post("/items", status_code=201, response_model=MyAppItem)
    async def create_item(
        body: MyAppItemCreate,
        request: Request,
        ctx: Annotated[RequestContext, Depends(get_request_context)],
        app_id: Annotated[str, Depends(require_app)],
    ) -> MyAppItem:
        ...
```

- **Auth and tenant.** `get_request_context` authenticates the bearer token and resolves the
  tenant from the stored membership. Use `ctx.tenant_id`. Never read a tenant from the body, query
  or path.
- **App check.** `require_app` verifies that the `X-Zogo-App` header names an app the tenant has
  installed. Compare its result with your own `app_id` so an installed sibling app cannot reach your
  routes.
- **Roles.** Writes require `Role.MEMBER`, `ADMIN` or `OWNER`; viewers get `forbidden`.
- **Errors.** Raise `ApiError(code, message)`. The platform renders the Error_Envelope
  `{"error": {"code", "message", "correlation_id", "details"}}` with the status from
  `zogo_api.errors.ERROR_STATUS`. A code that is not in that table raises at construction. Adding
  a code is a core change, so reuse an existing one (`validation_error`, `not_found`, `forbidden`).
  Map your service's domain errors to those codes in one place.
- **Layering.** Routes translate HTTP. Rules live in `services.py`. Routes import no database
  session or engine.
- **Isolation tests.** For every route, test that tenant B cannot read or change tenant A's rows.

## 8. Tool pattern

A tool is enabled only when it has a `ToolRegistration` (the declaration) and a `ToolAdapter`
(the code): `ToolRegistry.register(registration, adapter)`. The adapter has `name`, `version`,
`permissions`, `describe_target(arguments) -> (resource, operation)` and
`async execute(context, payload) -> ToolResult`.

`ToolRegistration` fields: `name` (`^[a-zA-Z0-9_-]{1,64}$`), `version`, `input_schema`,
`output_schema`, `permissions` (non-empty), `sensitivity`, `idempotent_safe`, `description`,
`timeout_seconds` (1 to 600), `approval_mandatory`, `db_writing`, `db_writing_schema`.

Sensitivity levels (`mission_core.domain.models.Sensitivity`):

| Level                                                                      | Policy result                                                                                        |
| -------------------------------------------------------------------------- | ---------------------------------------------------------------------------------------------------- |
| `read`                                                                     | Needs every permission in `permissions`. Must be `idempotent_safe`.                                  |
| `write`                                                                    | Needs a matching policy rule. Requires approval when the tool or the rule sets `approval_mandatory`. |
| `destructive`, `security_control`, `production_change`, `device_actuation` | Always `require_approval`, whatever the rule says.                                                   |

Registry rules: no empty `permissions`; no `shell`, `filesystem` or `network_unrestricted`
permission; a `read` tool must be `idempotent_safe`; one registration per `(name, version)`.

For every write-capable tool: `idempotent_safe=False`, `approval_mandatory=True`, a
`PolicyRule` with `approval_mandatory=True` and `allow_self_approval=False`, an idempotency key, an
action receipt and a verifier that reads the target system afterwards. Do not add the entry to
`build_tool_entries()` until all of those exist; the scaffold's `example_write_registration()` shows
the shape and stays unregistered.

Tool input never carries a tenant. The adapter reads `context.tenant_id`, which the platform fills
from the mission. Set `additionalProperties: false` on every input schema.

`build_tool_entries()` returns `ToolEntry(registration, adapter)` pairs. `build_tool_registrations()`
returns the declarations alone.

## 9. Mission type pattern

A `MissionTypeSpec` (`mission_core.services.mission_catalog`) holds:

- `app_id` and `mission_type`: `my_app_review`.
- `inputs_schema`: JSON Schema (draft 2020-12) for the client's `inputs`. It is checked at startup,
  and a violation reports the location, never the submitted value.
- `required_capabilities`: permissions the actor needs to launch it.
- `tasks`: the plan, as `NewTask(name, tool_name, tool_version, idempotent_safe, input_ref,
depends_on)`. Prefer a deterministic task list. Use an agent only where interpretation is
  needed.

The plan is the planner: tasks run in dependency order. Mark `idempotent_safe=True` only for
tasks that are safe to repeat after a worker crash. An uncertain write is never retried; the
mission moves to `needs_attention` for reconciliation.

Timeouts are per tool (`ToolRegistration.timeout_seconds`). The platform has no per-mission-type
timeout or retry setting, so the scaffold declares none.

Verifier requirement: each type needs required rules (`RuleSpec`), registered with
`registries.mission_types.add_rules`. A type without a required rule is refused with
`invalid_mission_type`. A mission cannot reach `succeeded` unless every required rule has a
persisted `passed` check.

## 10. Verifier pattern

A verifier implements the `Verifier` protocol
(`mission_core.services.verification_engine`):

```python
async def verify(self, ctx: VerificationContext) -> VerifierResult: ...
```

`VerificationContext` carries `tenant_id`, `app_id`, `mission_id`, `rule_id`, `expected` and
`target_ref`. It carries no model text and no provider response. `VerifierResult` has `observed`,
`evidence_ids` and `skipped_reason`.

Verdicts, decided by the engine from the persisted result:

| Result                                                                                                           | Verdict                                                                                    |
| ---------------------------------------------------------------------------------------------------------------- | ------------------------------------------------------------------------------------------ |
| `skipped_reason` set, `observed is None`, verifier missing, timeout (default 30 s) or exception                  | `skipped`                                                                                  |
| `observed == rule.expected` and at least one `evidence_ids` entry is an `observed` evidence item of this mission | `passed`                                                                                   |
| anything else                                                                                                    | `failed` (`no_observed_evidence` when the value matches but no observed evidence is cited) |

Mission outcome, recorded as the transition reason: a failed required check gives
`verification_failed`; every required check passed gives `succeeded`; a required check that is
skipped or missing gives `verification_incomplete`, and the mission does not succeed. A mission
with no required rule can never succeed.

**What counts as external evidence.** Something observed outside the mission's own narrative: a
fresh read of the system of record, a provider receipt checked against that system, a checksum
of stored bytes, a second sensor reading. It does not include a model's statement, the tool's own
output, or a value the same step just wrote and did not re-read. Return `skipped_reason` when the
source cannot be read; never report `passed` for a check you could not perform.

The scaffold's `ItemsReadableVerifier` re-reads the repository but cites no evidence item, so
the engine records it as `failed`. That is the safe default. To make it pass, record an `observed`
evidence item for the read (`mission_core.services.evidence_service`) and return its id.

## 11. Frontend pattern

The domain package generates no UI. Build `apps/my-app/web/` on `@zogo/ui`; the reference is
`apps/status-desk/web/`. `apps/my-app/domain/frontend/README.md` has the step list.

- `src/main.tsx` renders
  `<ZogoApp config={parseZogoEnv(import.meta.env)} brand="My App">` around your pages.
  `ZogoApp` supplies the session, sign-in, tenant picker and app switcher, and wraps your pages in
  `AppShell`, the only component that renders `<main>`.
- `VITE_ZOGO_APP_ID=my_app` must equal the server `app_id`: it is sent unchanged as `X-Zogo-App`.
  Also set `VITE_ZOGO_API_BASE_URL=/api/v1` and `VITE_ZOGO_AUTH_MODE`.
- `vite.config.ts` proxies `/api` to `http://127.0.0.1:8001` so local development needs no CORS
  setup, and calls `guardAuthMode()` so a build with `local-test` auth is refused.
- Import only from `@zogo/ui`. Keep domain pages in your app. Add a component to `skeleton/packages/ui`
  only when two apps need it.
- Every view has loading, empty, error and success states, semantic HTML and keyboard access.
- `scripts/dev.py start` launches the three reference frontends only. Run yours with
  `pnpm --filter @zogo/my_app-web dev`.

## 12. Checklist

A domain is complete when every item is true and you have run the check, not just read the code.

1. **Scaffold.** `scripts/new_app.py` printed `SCAFFOLD_OK`; `uv sync --all-packages` ran; the
   directory is on the root `mypy_path` and pytest `pythonpath`.
2. **Manifest.** `manifest.yaml` validates; modules match `MODULES`; `required_permissions` lists
   every permission an enabled tool uses and nothing else.
3. **Settings.** Every variable is in `settings.py` and `env.example` with a comment; invalid
   values fail without echoing; no secret is committed.
4. **Data layer.** Models are strict; the repository takes `tenant_id` on every method; tests show
   tenant B cannot see tenant A.
5. **Routes.** The tenant comes from `RequestContext`; the app header is checked against your
   `app_id`; errors use existing Error_Envelope codes; no database import in routes.
6. **Tools and policy.** Each enabled tool has a registration and an adapter; write-capable tools
   are approval-mandatory with a policy rule, idempotency key and receipt; a test shows a write
   without a rule is denied.
7. **Mission types.** Each type has an inputs schema, tasks and at least one required rule.
8. **Verifiers.** Each required rule names a registered verifier that reads an independent source
   and cites observed evidence; a test shows it skips when the source is unreadable.
9. **Database.** The revision creates the role, RLS policies on `platform.current_tenant()` and
   `platform.current_app()`, least-privilege grants and a tested downgrade; the install row exists
   for the demo tenant. Skip only if you deliberately stay in memory, and say so in your README.
10. **Frontend.** `apps/my-app/web` builds with the other apps absent
    (`node scripts/check_frontend_isolation.mjs my-app`) and `VITE_ZOGO_APP_ID` equals the
    server `app_id`.
11. **Quality gates.** These exit 0: `uv run pytest apps/my-app/domain/tests`, `uv run ruff check`,
    `uv run mypy`, `uv run python scripts/validate_workspace.py`,
    `uv run python scripts/check_import_boundaries.py`. Docs and UI text make no claim your
    verifiers cannot back.

## 13. Reference implementations

| App         | Path                                                                             | Learn from it                                                                                                                  |
| ----------- | -------------------------------------------------------------------------------- | ------------------------------------------------------------------------------------------------------------------------------ |
| ZOGO Home   | `apps/zogo-home/domain/zogo_home/manifest.py`, `registry.py`                              | The ordered five-stage `register_home` hook and typed registry sinks. Simulator-first, one write-capable tool behind approval. |
| ZOGO Cloud  | `apps/zogo-cloud/domain/zogo_cloud/routes.py`, `settings.py`, `manifest.py`, `verifiers/` | Route and store wiring, a large validated settings class, `ToolRegistration` declarations, deterministic verifiers.            |
| Status Desk | `apps/status-desk/domain/`, `apps/status-desk/web/`                                  | A third-party app with its own Alembic tree (role, RLS, grants, downgrade) and a Vite frontend on `@zogo/ui`.                  |

Read these as references, not templates to copy. The scaffold in `skeleton/template/` is the
starting point, and `tests/` shows how reference apps are checked.
