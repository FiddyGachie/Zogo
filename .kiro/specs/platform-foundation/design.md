# Design Document: Platform Foundation

## Overview

Platform Foundation is the domain-neutral base for every later ZOGO spec. It delivers the FastAPI application skeleton, authentication through an adapter interface, server-side tenant and app context, two-layer tenant isolation (repository scoping plus forced PostgreSQL Row Level Security), an app manifest registry, an S3-compatible storage adapter, health and readiness endpoints, structured logging with correlation IDs and secret redaction, OpenTelemetry hooks, Alembic migrations with a seed script, a minimal frontend shell, and CI scanning. It contains no mission, agent, policy-engine or domain logic.

This document implements the 18 requirements in `requirements.md`. Requirement numbers appear in brackets, for example [R7].

### Approved decisions encoded

| Decision                                          | Design consequence                                                                                                                                                                                                |
| ------------------------------------------------- | ----------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| Repository scoping plus forced RLS                | Every tenant-owned query goes through a `TenantRepository` that adds `tenant_id` predicates. The database independently enforces the same boundary with `FORCE ROW LEVEL SECURITY` and `zogo.tenant_id`. [R6, R7] |
| `SET LOCAL` in the same transaction               | One `tenant_transaction()` context manager issues `SET LOCAL` (through `set_config(..., true)`) as the first statement of every request transaction. Session-level `SET` is never used. [R7.2, R7.3]              |
| One database, separate schemas and roles per app  | Schemas `platform`, `app_cloud`, `app_home`. Roles `zogo_app_cloud`, `zogo_app_home`. Separate storage prefixes and credentials. [R9]                                                                             |
| Polling worker with leases (foundation hook only) | Settings, entrypoint and database-role support only. No queue or lease table here. [R16]                                                                                                                          |
| No Docker, no Kubernetes                          | PostgreSQL is a host-installed server. CI installs PostgreSQL on the runner. [R1, R15.9]                                                                                                                          |
| SQLAlchemy 2.x (Core and ORM, one pattern)        | `DESIGN.md` requires choosing one data-access library. This spec chooses SQLAlchemy 2.x and does not use SQLModel.                                                                                                |

### Accepted amendments

These amendments were accepted after the first draft and are reflected in the sections below.

- **Identity key (R4.7, R4.8, R5.1).** Identities are keyed by (issuer, subject). Local_Test_Auth always returns issuer `zogo-local`, settings reject `zogo-local` as the OIDC issuer, and `platform.membership` is unique on (`tenant_id`, `issuer`, `subject`). The seed subjects `alice`, `bob`, `carol` and `dave` live under that issuer, so they cannot collide with OIDC subjects.
- **Identity lookup (R18).** The role `zogo_identity_lookup` and `platform.memberships_for_subject(p_issuer, p_subject)` are the only tenant-unscoped read path. See "Identity lookup function".
- **Registration endpoint (R8.15, R8.16).** `POST /api/v1/apps/registrations` is mounted only when `ZOGO_ENV` is `local` or `test`. In `staging` and `production` the request returns the standard 404 `not_found` envelope.
- **Entry-point app discovery (R8.17 to R8.21, R9.10, R9.11).** Each app declares an entry point in the `zogo.apps` group in its own `domains/<app>/pyproject.toml`. `platform_core.registry.loader.load_apps` reads entry points from installed distribution metadata for an explicit allowlist of group names (`ALLOWED_ENTRY_POINT_GROUPS = frozenset({"zogo.apps"})`). A new app needs no edit to `packages/`, `services/api/` or another app's allowlist. Per-app setting, role and schema names derive from `app_id` through one function. `cloud` and `home` are migrated to entry points. The transitional Composition_Root, `services/api/app_modules.py`, stays as a mechanism for unmigrated apps only, supplies nothing for the reference set, and `docs/DEPLOYMENT.md` states this [R8.20]. Each App_Definition names its own env template, `domains/<app>/env.example` [R8.23].
- **Identity in `/me` (R5.3, R17.10).** `GET /api/v1/me` returns `issuer` next to `subject`, so the UI compares the identity key (issuer, subject) and not the subject alone.
- **Per-app env templates (R2.1, R2.5).** The root `.env.example` lists platform variables and documents the per-app naming convention without enumerating apps (`ZOGO_DATABASE_URL_{APP_ID_UPPER}`, `ZOGO_STORAGE_ACCESS_KEY_{APP_ID_UPPER}`, `ZOGO_STORAGE_SECRET_KEY_{APP_ID_UPPER}`, `ZOGO_APPROVAL_TTL_SECONDS_{APP_ID_UPPER}`). Each app lists its own variables in `domains/<app>/env.example`, found through its `zogo.apps` entry point. Adding a third app edits no core env file. The approval TTL name is only named here. Mission-engine Requirement 11 (criterion 14) defines its meaning and default.
- **Tool names (R8.22).** Tool names are underscore names matching the mission-engine pattern `^[a-zA-Z0-9_-]{1,64}$` with no dot (mission-engine Requirement 10, criteria 10 and 11). An App_Manifest that lists tools uses them.
- **Demo tenants (R14.11 to R14.13).** `platform.tenant.is_demo` is `boolean NOT NULL DEFAULT false`. One function `create_tenant` in `platform_core.tenants` (the Tenant_Factory) serves the seed script and later demo provisioning. Seed behaviour in `staging` and `production` is unchanged: it exits non-zero without writing.

### Research summary

- PostgreSQL RLS does not apply to superusers or roles with `BYPASSRLS`, and does not apply to the table owner unless `FORCE ROW LEVEL SECURITY` is set. This is why the application role must own nothing and have neither attribute, and why migrations use a separate role. See the [PostgreSQL row security documentation](https://www.postgresql.org/docs/current/ddl-rowsecurity.html).
- `SET LOCAL` lasts only until the end of the current transaction, which makes it safe with transaction-mode poolers when the setting and the dependent queries share one transaction. `set_config('zogo.tenant_id', value, true)` is the parameter-binding equivalent and avoids string interpolation. See the [PostgreSQL SET documentation](https://www.postgresql.org/docs/current/sql-set.html).
- `current_setting('zogo.tenant_id', true)` returns NULL or an empty string when the setting is missing. Casting an empty string to `uuid` raises an error, so the policy uses `NULLIF(current_setting('zogo.tenant_id', true), '')::uuid`. With NULL, the comparison is never true and no row is visible.
- OIDC JWT validation follows the OpenID Connect Core and JWT best-current-practice guidance: allowlisted algorithms, never `none` or HMAC with a public key, explicit `iss`, `aud`, `exp`, `nbf` checks.
- Hosting quotas and Supabase pause behaviour are unverified and tracked in `docs/hosting-matrix.md`. Nothing in this design relies on them.

Content from external documentation was paraphrased for compliance with licensing restrictions.

## Architecture

ZOGO is a modular monolith. The foundation adds one deployable API process and one worker entrypoint that share the Python code in `packages/`. Boundaries are logical packages, not services.

### Repository layout touched by this spec

```text
apps/
  cloud-web/            # Vite app, own env template, own build  [R9.8, R17]
  home-web/             # Vite app, own env template, own build  [R9.8, R17]
services/api/
  zogo_api/
    main.py             # app factory, startup checks
    settings.py         # Pydantic settings [R2, R16.1]
    routes/             # thin handlers; no SQLAlchemy imports [R6.2]
    deps.py             # FastAPI dependencies (auth, Request_Context)
    middleware.py       # correlation, error envelope, OTel span
workers/
  mission-worker/       # entrypoint only: settings + DB connect [R16.2]
packages/
  contracts/            # TS types + Zod: Error_Envelope, /me [R17.9]
  ui/                   # shared React shell components
  observability/        # logging, Redactor, span helper [R11, R12]
  platform_core/        # Python: auth, context, repositories, registry, storage
domains/
  cloud/                # manifest, env.example, module stubs (no logic here)
  home/                 # manifest, env.example, module stubs
migrations/             # Alembic env + versions [R14]
tests/
  unit/ integration/ contract/ e2e/
scripts/
  validate_workspace.py
docs/
  compatibility.md  DEPLOYMENT.md  security/vulnerability-allowlist.md
.env.example
```

`packages/platform_core` is a Python distribution inside the uv workspace. It holds business logic so route handlers and UI components stay thin, per the structure rule. `packages/contracts` and `packages/ui` are pnpm workspace packages. Neither frontend app depends on the other app.

### Layering and dependency direction

```mermaid
flowchart TD
    FE1[apps/cloud-web] -->|HTTPS + Bearer| API
    FE2[apps/home-web] -->|HTTPS + Bearer| API
    subgraph API[services/api FastAPI]
        MW[Middleware: correlation, span, envelope] --> DEPS[Dependencies: Auth_Adapter, Request_Context]
        DEPS --> ROUTES[Routes]
    end
    ROUTES --> SVC[platform_core services]
    SVC --> REPO[Repositories]
    SVC --> REG[App_Registry]
    SVC --> STO[Storage_Adapter]
    REPO --> TX[tenant_transaction SET LOCAL]
    TX --> PG[(PostgreSQL: platform, app_cloud, app_home, RLS)]
    STO --> S3[(S3-compatible bucket)]
    MW -.-> OBS[packages/observability]
    WK[workers/mission-worker] --> TX
```

Rules: routes import services, never sessions or engines [R6.2]. Services import repository interfaces. Only `platform_core.db` constructs engines and sessions. `packages/observability` has no dependency on FastAPI beyond a middleware adapter, and no Grafana-specific import [R12.7].

### Request lifecycle

```mermaid
sequenceDiagram
    participant C as Client
    participant M as Middleware
    participant D as Dependencies
    participant R as Route and Service
    participant DB as PostgreSQL
    C->>M: HTTP request
    M->>M: resolve Correlation_ID, start span
    M->>D: continue
    D->>D: Auth_Adapter.authenticate(bearer)
    D->>DB: load memberships (platform schema)
    D->>D: resolve tenant, app, role, permission
    D->>R: Request_Context
    R->>DB: BEGIN; set_config zogo.tenant_id, true; queries; COMMIT
    R-->>M: response or typed exception
    M-->>C: response + X-Correlation-ID, Error_Envelope on 4xx/5xx
```

Membership loading happens before the tenant is known, so it runs on a dedicated `identity_lookup` path that reads only `platform.membership` rows for the validated subject through a security-definer function `platform.memberships_for_subject(issuer, subject)`. That function is the only tenant-unscoped read, takes the subject from the validated token, and returns no data of other subjects. `platform.membership` has RLS forced, with a policy on `tenant_id` like every other tenant-owned table, so the application role cannot select it directly without the setting.

### Design decisions

1. **Two isolation layers.** Repository predicates give clear errors and fast failure. RLS is the backstop if a predicate is missing. Neither is trusted alone. [R6, R7]
2. **Server-derived context.** `Request_Context` is built only from the validated Identity, persisted memberships, the `X-Zogo-Tenant` selector and the route. Body and query `tenant_id` values are rejected, never used. [R5.8, R5.9]
3. **Cross-tenant looks like not-found.** A row in another tenant returns the same 404 body as a missing row, avoiding an existence oracle. [R6.3, R13.8]
4. **Entry points, not dynamic import.** Each app declares its definition in an entry point of the `zogo.apps` group. One loader reads installed distribution metadata for allowlisted group names only, and the registry resolves manifest modules against that app's own mapping. [R8.6, R8.8, R8.17 to R8.19]
5. **Fail closed at startup.** Invalid settings, insecure auth mode, privileged DB role or invalid manifests stop the process before a port is bound. [R2.4, R4.2, R7.5, R8.12]
6. **Per-app connections.** App-scoped handlers use an engine bound to that app's role. The platform engine uses a third role. [R9.3]

## Components and Interfaces

All interfaces are typed Python Protocols or ABCs with strict mypy. Signatures describe contracts, not implementation.

### Settings [R2, R4.2, R16.1, R16.3]

`Settings(BaseSettings)` in `services/api/zogo_api/settings.py` is a Pydantic model with `extra="forbid"` semantics for known `ZOGO_` keys.

| Group         | Variables                                                                                                                                                                                                                                                                                             |
| ------------- | ----------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| Core          | `ZOGO_ENV` (`local`, `test`, `staging`, `production`), `ZOGO_AUTH_MODE` (`oidc`, `local_test`)                                                                                                                                                                                                        |
| Database      | `ZOGO_DATABASE_URL` (platform role), `ZOGO_DATABASE_URL_{APP_ID_UPPER}` (for example `_CLOUD`, `_HOME`), `ZOGO_MIGRATION_DATABASE_URL`, `ZOGO_TEST_DATABASE_URL`                                                                                                                                                     |
| OIDC          | `ZOGO_OIDC_ISSUER`, `ZOGO_OIDC_AUDIENCE`, `ZOGO_OIDC_ALLOWED_ALGS` (default `RS256,ES256`), `ZOGO_OIDC_JWKS_CACHE_SECONDS` (default 3600)                                                                                                                                                             |
| Storage       | `ZOGO_STORAGE_ENDPOINT`, `ZOGO_STORAGE_BUCKET`, `ZOGO_STORAGE_REGION`, `ZOGO_STORAGE_ACCESS_KEY_{APP_ID_UPPER}`, `ZOGO_STORAGE_SECRET_KEY_{APP_ID_UPPER}`, `ZOGO_STORAGE_MAX_OBJECT_BYTES` (default 26214400), `ZOGO_STORAGE_CONTRACT_ENDPOINT` (tests) |
| Worker        | `ZOGO_WORKER_POLL_INTERVAL_SECONDS` (1 to 60, default 5), `ZOGO_WORKER_LEASE_SECONDS` (10 to 900, default 60)                                                                                                                                                                                         |
| Observability | `OTEL_EXPORTER_OTLP_ENDPOINT` (optional)                                                                                                                                                                                                                                                              |

Validators: env enum; `ZOGO_OIDC_ISSUER` must not equal `zogo-local` [R4.8]; `local_test` forbidden when env is `staging` or `production` (error code `insecure_auth_mode`); `lease_seconds > 2 * poll_interval_seconds` with a message naming both variables; required-variable errors reported per variable name without the value. Secret fields use `SecretStr`. A startup function converts a `ValidationError` into one log record per invalid variable and `sys.exit(1)` before the server binds a port.

A unit test compares `Settings.model_fields` aliases against variables listed in the root `.env.example`, and fails naming any missing one. A second test discovers apps through the `zogo.apps` entry points (the same `load_apps` path), computes the per-app names of each discovered app with `app_setting_names`, and compares the required ones against that app's own `domains/<app>/env.example`, failing with the variable name and the template path [R2.5]. The root `.env.example` documents the convention only, so adding an app edits no core env file; the `reference_third` fixture ships its own template to prove this. Per-app names, including `ZOGO_APPROVAL_TTL_SECONDS_{APP_ID_UPPER}`, come from one pure function `app_setting_names(app_id)` in `platform_core.apps.naming` [R9.10]. The approval TTL name is derived only. Its validation belongs to mission-engine, and it is not required at startup. Startup validates the per-app variables of every discovered app and exits non-zero naming any missing variable without its value [R9.11].

### Auth_Adapter, OIDC_Adapter, Local_Test_Auth [R3, R4]

```python
@dataclass(frozen=True)
class Identity:
    subject: str
    issuer: str


class AuthFailure(Exception):
    reason: Literal["unauthenticated", "provider_unavailable"]


class AuthAdapter(Protocol):
    async def authenticate(self, bearer_token: str) -> Identity: ...
```

`AuthFailure("unauthenticated")` maps to HTTP 401 with `WWW-Authenticate: Bearer`. `AuthFailure("provider_unavailable")` maps to 503 `auth_provider_unavailable`. Neither carries the token, issuer URL, audience or library exception text into the response [R3.7]; the internal cause is logged only through the Redactor.

**OIDC_Adapter** (`platform_core.auth.oidc`)

- Uses a generic JOSE/JWT library and `httpx`. No Supabase package [R3.8].
- JWKS client caches the key set for `ZOGO_OIDC_JWKS_CACHE_SECONDS`. On cache miss with an unreachable endpoint and no cached set younger than the TTL, raises `provider_unavailable` [R3.6]. A key ID not in the cached set triggers one refetch, rate limited.
- Validation order: parse header; reject `alg` not in `ZOGO_OIDC_ALLOWED_ALGS` (so `none` and `HS*` fail first); resolve key by `kid`; verify signature; require `iss == ZOGO_OIDC_ISSUER`, `ZOGO_OIDC_AUDIENCE in aud`, `exp > now - 60s`, and `nbf <= now + 60s` when present; require non-empty `sub`.
- Settings validation rejects `ZOGO_OIDC_ALLOWED_ALGS` containing `none` or any `HS*` value. The adapter also rejects any token whose `iss` is `zogo-local` [R4.8].

**Local_Test_Auth** (`platform_core.auth.local_test`)

- Accepts `test:<subject>` only where the subject exists in seed data (looked up through the same identity-lookup path with issuer `zogo-local`). The returned Identity has issuer `zogo-local` [R4.7]. Any other token returns `unauthenticated` [R4.1].
- Constructed only when `ZOGO_AUTH_MODE=local_test` and `ZOGO_ENV in {local, test}`. The factory raises `InsecureAuthModeError` otherwise; startup logs `insecure_auth_mode` and exits [R4.2]. A defence-in-depth check inside `authenticate` also rejects every `test:` token when env is `staging` or `production` [R4.3].
- Each successful authentication logs at `WARNING` with `auth_mode="local_test"` [R4.6].

**Factory:** `build_auth_adapter(settings) -> AuthAdapter`. The same contract test module parametrises over both adapters [R3.9].

### Request_Context dependency and permissions [R5]

```python
class Role(StrEnum):
    OWNER = "owner"
    ADMIN = "admin"
    MEMBER = "member"
    VIEWER = "viewer"


@dataclass(frozen=True)
class RequestContext:
    subject: str
    tenant_id: UUID
    app_id: str | None
    role: Role
    correlation_id: str
```

`platform_core.permissions` holds `PERMISSION_MATRIX: Mapping[Role, frozenset[Permission]]` with a `MATRIX_VERSION` constant, in one module [R5.11].

Initial permissions: `tenant.read`, `membership.manage`, `app.install`, `app.read`, `storage.read`, `storage.write`, `audit.read`.

| Role   | Permissions                                                                                          |
| ------ | ---------------------------------------------------------------------------------------------------- |
| owner  | all                                                                                                  |
| admin  | all except none withheld in this spec except `membership.manage` for owner-role changes (owner only) |
| member | `tenant.read`, `app.read`, `storage.read`, `storage.write`                                           |
| viewer | `tenant.read`, `app.read`, `storage.read`                                                            |

`resolve_tenant(memberships, selector) -> Membership` is a pure function:

- selector present and matched: that membership [R5.4]
- selector present, not matched: `TenantNotPermitted` (403 `tenant_not_permitted`) [R5.5]
- no selector, one membership: that membership [R5.6]
- no selector, several memberships: `TenantSelectionRequired` (400) [R5.7]
- no memberships: `NoMembership` (403) [R3.5]

The FastAPI dependency `get_request_context` composes: authenticate, load memberships, `resolve_tenant`, resolve `app_id` from the route path and the tenant's installations (404 `not_found` if not installed [R8.14]), and attach the Correlation_ID. Route-level `require(permission)` dependency returns 403 `forbidden` [R5.10].

`reject_client_tenant_id` dependency scans parsed JSON body (top-level and nested keys named `tenant_id`) and query parameters. A differing value raises 422 `client_tenant_id_rejected` before handler logic [R5.9]. An equal value is permitted but still ignored. The request-body models for later specs must not declare `tenant_id` or `app_id`.

Audit rows [R5.12] are written by `AuditService.record(ctx, action, target)` inside the same transaction as the change.

### Repository base and tenant transaction [R6, R7]

```python
class TenantRepository(Generic[T]):
    def __init__(self, ctx: RequestContext, session: Session) -> None: ...
    def get(self, id: UUID) -> T | None            # tenant predicate added
    def list(self, *, limit: int = 50, offset: int = 0) -> Sequence[T]   # limit <= 200
    def add(self, entity: T) -> T                  # tenant_id taken from ctx
    def update(self, id: UUID, values: Mapping[str, object]) -> T | None
    def delete(self, id: UUID) -> bool
```

- `_scoped(stmt)` adds `table.c.tenant_id == ctx.tenant_id` to every SELECT, UPDATE and DELETE. INSERT sets `tenant_id` from the context. A supplied `tenant_id` that differs raises `TenantMismatchError` before any statement executes (mapped to 403 `forbidden`) [R6.4].
- A lookup that finds no row, whether the row does not exist or belongs to another tenant, returns `None`, and the service raises `NotFound` (404 `not_found`) with an identical body [R6.3].
- `limit` above 200 raises a validation error (422 `validation_error`); the default page size is 50 [R6.7].
- A test double `UnscopedRepository` (in tests only) removes predicates so RLS-only behaviour can be asserted [R7.9].

`tenant_transaction(engine, ctx)` context manager:

```text
BEGIN
SELECT set_config('zogo.tenant_id', :tenant_id, true)   -- first statement, equals SET LOCAL
... repository statements ...
COMMIT | ROLLBACK                                        -- setting discarded
```

`set_config(..., true)` is transaction-local and takes a bound parameter, so no string interpolation of the tenant ID occurs. The code path never issues session-level `SET` or `set_config(..., false)`; a static check greps for it. Each request gets exactly one transaction; the setting and all dependent queries share it, which is what makes transaction-mode pooling safe [R7.7].

Startup check `assert_role_unprivileged(conn)` queries `pg_roles` for the connected role and exits non-zero if `rolsuper` or `rolbypassrls` is true. It also checks that the role owns no relation in the three schemas [R7.5].

### App_Registry, Manifest_Schema, Module_Allowlist [R8]

```python
class AppManifest(BaseModel):
    model_config = ConfigDict(extra="forbid")
    manifest_version: int
    app_id: Annotated[str, StringConstraints(pattern=r"^[a-z][a-z0-9_]{2,31}$")]
    display_name: str
    description: str
    modules: list[str]
    required_permissions: list[str]
    storage_prefix: str
    tools: list[
        Annotated[str, StringConstraints(pattern=r"^[a-zA-Z0-9_-]{1,64}$")]
    ] = []  # optional [R8.22]
```

- `SUPPORTED_MANIFEST_VERSIONS = frozenset({1})`.
- `storage_prefix` must equal `f"{app_id}/"`; validated with a model validator.
- `FORBIDDEN_KEYS = {"secret", "password", "token", "api_key"}`. A pre-validation walk of the raw document rejects these keys at any depth with `invalid_manifest` [R8.9]. Because `extra="forbid"` already rejects unknown top-level fields, the walk matters for nested values in free-form fields such as lists of dicts; module and permission entries are strings only.
- Each app supplies its own `AppDefinition` (its manifest, `modules: Mapping[str, object]`, which is that app's Module_Allowlist, and `env_template: Path`, the app's own `env.example`) through an entry point in the `zogo.apps` group, declared in the app's own `domains/<app>/pyproject.toml`, for example `cloud = "zogo_cloud.app:get_app"` under `[project.entry-points."zogo.apps"]`. There is no central literal allowlist, so a new app needs no edit to `packages/` or `services/api/` [R8.6, R8.19].
- `load_apps(registry, groups=ALLOWED_ENTRY_POINT_GROUPS)` in `platform_core/registry/loader.py` is the only module permitted to call `importlib.metadata.entry_points` and `EntryPoint.load()`. It reads installed distribution metadata only, rejects any group not in `ALLOWED_ENTRY_POINT_GROUPS = frozenset({"zogo.apps"})`, and never imports a module named by a manifest field or a request value [R8.17, R8.18]. An AST test bans `eval`, `exec`, `importlib.import_module` and `__import__` everywhere in the registry package, and bans `entry_points` outside `loader.py` [R8.8].

`AppRegistry`:

```python
class AppRegistry:
    def register(self, raw: Mapping[str, object]) -> AppManifest   # raises ManifestError
    def get(self, app_id: str) -> AppManifest | None
    def load_directory(self, path: Path) -> None                   # startup; exits on failure
```

`ManifestError` carries `code` in `{invalid_manifest, unsupported_manifest_version, unknown_module, duplicate_app_id}` and `details` as a list of field paths or supported versions. At startup `load_apps` loads the App_Definitions of installed distributions, then the Composition_Root definitions of any unmigrated app (none in the reference set, since `cloud` and `home` declare entry points; the mechanism is transitional, [R8.20]), and registers each through `AppRegistry.register`. An entry point that fails to load or returns an invalid definition logs the distribution name, entry point name and each error, then the process exits non-zero [R8.12, R8.21]. The `/ready` check `apps` reports the loader result [R10.9].

`reference_third` is a test fixture distribution under `tests/fixtures/reference_third/` with its own `pyproject.toml` that declares the `zogo.apps` entry point, installed into the test environment as a development dependency. Registering it requires zero changed files in `packages/`, `services/api/`, `domains/cloud` or `domains/home` [R8.10]. A test also asserts that an entry point in a group outside the allowlist is never loaded.

Registry versus installation: the registry holds manifests known to the process. `platform.app_installation` records which apps a tenant has enabled. `/apps` and app-scoped routes require both.

### Storage_Adapter [R13]

```python
class StorageAdapter(Protocol):
    def put(self, ctx: RequestContext, relative_key: str, data: bytes, content_type: str) -> PutResult
    def get(self, ctx: RequestContext, relative_key: str) -> bytes
    def delete(self, ctx: RequestContext, relative_key: str) -> None
    def signed_url(self, ctx: RequestContext, relative_key: str, method: Literal["GET", "PUT"], expires_seconds: int) -> str

@dataclass(frozen=True)
class PutResult:
    key: str
    sha256: str
    size: int
```

- `build_key(ctx, relative_key) -> str` returns `f"{ctx.app_id}/{ctx.tenant_id}/{relative_key}"` after `validate_relative_key`. Callers never pass a full key.
- `validate_relative_key` rejects `..` path segments or substrings, a leading `/`, backslash, NUL, empty string, or more than 512 bytes (UTF-8) with `InvalidStorageKeyError` [R13.3].
- `signed_url` raises `ValueError` unless `expires_seconds` is an `int` in `[1, 900]` [R13.4].
- Size cap enforced in the service layer before `put`; over `ZOGO_STORAGE_MAX_OBJECT_BYTES` yields 413 `payload_too_large` with no write [R13.5].
- `S3StorageAdapter` uses `boto3` against `ZOGO_STORAGE_ENDPOINT`, with the per-app credentials selected by `ctx.app_id`. No Supabase package [R13.11]. Provider errors and connection failures map to `StorageUnavailable` (503, no endpoint URL) [R13.10].
- `InMemoryStorageAdapter` is the fake. One contract suite runs against the fake and, when `ZOGO_STORAGE_CONTRACT_ENDPOINT` is set, against a real endpoint [R13.7].
- Cross-tenant access: because the key is built from `ctx`, a Tenant B request cannot name Tenant A's prefix. A key that does not exist under B's prefix produces `NotFound` (404) [R13.8].
- Storage objects are indexed by an optional `platform.storage_object` table only when a later spec needs listing; the foundation does not add one.

### Logging, Redactor and correlation middleware [R11]

`packages/observability` provides:

- `JsonFormatter`: one line JSON per record with `timestamp` (RFC 3339 UTC), `level`, `logger`, `message`, `correlation_id`, plus `tenant_id`, `app_id`, `subject_hash` when known. Context values come from `contextvars`, so background tasks created with `contextvars.copy_context()` inherit them [R11.4].
- `Redactor`:
  - key rule: any field or nested key matching, case-insensitively, `authorization|cookie|set-cookie|password|secret|token|api_key|access_key|private_key|client_secret` has its value replaced with `[REDACTED]`;
  - value rule: any substring equal to the value of a secret environment variable (`ZOGO_*_SECRET*`, `ZOGO_*_KEY*`, `ZOGO_*_TOKEN*`, `ZOGO_DATABASE_URL*`) is replaced; any substring matching `eyJ[A-Za-z0-9_-]+\.[A-Za-z0-9_-]+\.[A-Za-z0-9_-]*` is replaced;
  - applied to `message`, `args`, `extra` fields and formatted exception text including stack traces [R11.9].
  - Secret values shorter than 8 characters are ignored by the value rule to avoid destroying ordinary text; `.env.example` and settings validation require secrets of at least 8 characters in `staging` and `production`.
- `hash_subject(subject) -> str` SHA-256 hex; the raw subject is never logged [R11.8].

`CorrelationMiddleware`:

- Accepts `X-Correlation-ID` only if it matches `^[A-Za-z0-9._-]{8,64}$`; otherwise generates a UUID v4 [R11.2]. Always sets `X-Correlation-ID` on the response [R11.3].
- Exception handlers (registered on the app) convert every `HTTPException`, `RequestValidationError`, framework 404/405 and unhandled `Exception` into the Error_Envelope [R11.10].
- Validation errors produce `details` entries with only `loc` and `msg`; submitted input values are removed [R11.11].
- Unhandled exceptions: log stack trace at `ERROR` through the Redactor and return 500 `internal_error` with message `Internal server error` [R11.9].

### OpenTelemetry hooks [R12]

- `start_span(name, *, correlation_id, tenant_id=None, app_id=None)` context manager in `packages/observability` sets `zogo.correlation_id`, `zogo.tenant_id`, `zogo.app_id`.
- `OtelMiddleware` creates one server span per request with `http.request.method`, `http.route`, `http.response.status_code`, `zogo.correlation_id`.
- `configure_tracing(settings)`: if `OTEL_EXPORTER_OTLP_ENDPOINT` is set, installs a `BatchSpanProcessor` with the OTLP exporter; otherwise installs no exporter and opens no outbound connection [R12.4]. Tests install an in-memory exporter.
- Export failures are handled by the batch processor. A rate-limited logger (`at most one WARNING per 60 s`) records the failure class only, never the endpoint credentials [R12.5].
- Span attributes are set only from allowlisted keys; attribute values that match Redactor patterns are replaced before being set [R12.6].
- No Grafana import anywhere in `services/api/` or `packages/` [R12.7].

### Health and readiness [R10]

- `GET /api/v1/health`: no auth, no database call, body `{"status": "ok"}`.
- `GET /api/v1/ready`: no auth. Runs `SELECT 1` with a 2 s timeout on the platform engine, then compares `alembic_version` in the `platform` schema's migration table to the script directory head. Reports `checks.apps` as `ok` only when the App_Loader finished loading every discovered App_Definition [R10.9]. Returns 200 `ready` or 503 `not_ready`.
- Bodies contain only `status` and `checks`. Check values are the fixed strings `ok` or `fail`. No exception text is ever copied into the body [R10.5].
- A global dependency `require_auth` is applied to every router under `/api/v1/` except the health router. A test enumerates the OpenAPI routes and asserts 401 for each unauthenticated call [R10.7].
- In `production`, the OpenAPI URL is disabled so `/api/v1/openapi.json` returns the standard 404 envelope [R10.8].

### Frontend shell [R17]

`apps/cloud-web` and `apps/home-web` each render `<Shell>` from `packages/ui`, with their own `.env.example`, Vite config, build and deploy configuration [R9.8].

- `useMe()` (TanStack Query) calls `GET /api/v1/me` with the bearer token and optional `X-Zogo-Tenant`.
- States: pending shows `role="status"` with `Loading`; 200 shows subject, tenant name and role (the `issuer` is available for identity-key comparison, [R17.10]); 401 shows a sign-in prompt; 403 or 5xx shows `role="alert"` with `error.message` and `error.correlation_id`; empty `apps` shows `No apps are installed for this tenant` [R17.1 to R17.5].
- Semantic landmarks `nav` and `main`, native `button` and `a`, visible `:focus-visible` outline. No request body ever includes `tenant_id` or `app_id` [R17.7].
- `packages/contracts` exports Zod schemas and inferred types for `ErrorEnvelope` and `MeResponse`; both apps import from there [R17.9].
- Session token acquisition (the OIDC sign-in redirect) is a thin `AuthProvider` interface in `packages/ui` with a local-test implementation (`test:<subject>`) and an OIDC redirect implementation placeholder. Business logic stays out of components.

### CI and scanning [R15, R1]

Workflows (GitHub Actions assumed; the repository structure rule is host-neutral):

- `fresh-clone-setup`: matrix on `windows-latest` and `ubuntu-latest`; installs Node, pnpm, Python, uv; installs PostgreSQL on the runner; runs the documented commands.
- `quality`: `ruff`, `mypy --strict` on public interfaces, `tsc --noEmit` (strict), ESLint, pytest (unit, integration, contract), Vitest, Playwright. No Docker service containers [R15.9].
- `scan`: `pip-audit` against `uv.lock` export, `pnpm audit` against `pnpm-lock.yaml`, `gitleaks` on the PR diff and working tree, and a bundle scan with the same gitleaks rules over `apps/*/dist`. A small script `scripts/check_vuln_allowlist.py` filters high and critical findings through `docs/security/vulnerability-allowlist.md`, ignoring entries past expiry or with an expiry more than 90 days after the entry date [R15.3, R15.4]. Reports upload with 30 day retention [R15.10].
- `pre-commit` config runs the same secret scanner [R15.6].
- `scripts/validate_workspace.py` is extended for [R1.7], [R1.8] and [R1.10].

## Data Models

### Schemas and roles [R9, R14.1]

| Schema      | Owner           | Purpose                                               |
| ----------- | --------------- | ----------------------------------------------------- |
| `platform`  | `zogo_migrator` | tenants, memberships, app installations, audit events |
| `app_cloud` | `zogo_migrator` | Cloud-specific tables (empty in this spec)            |
| `app_home`  | `zogo_migrator` | Home-specific tables (empty in this spec)             |

| Role             | Login | Privileges                                                                                                                  |
| ---------------- | ----- | --------------------------------------------------------------------------------------------------------------------------- |
| `zogo_migrator`  | yes   | owns all objects; used only by Alembic via `ZOGO_MIGRATION_DATABASE_URL`; not used by the API                               |
| `zogo_platform`  | yes   | `USAGE` on `platform`; DML on platform tables; `EXECUTE` on `platform.memberships_for_subject`; no privilege on app schemas |
| `zogo_app_cloud` | yes   | `USAGE` and DML on `app_cloud`; `SELECT` on the platform tables it needs (`app_installation`); nothing on `app_home`        |
| `zogo_app_home`  | yes   | mirror of `zogo_app_cloud` for `app_home`                                                                                   |

All application roles are created `NOSUPERUSER NOBYPASSRLS NOCREATEDB NOCREATEROLE NOINHERIT`. Role passwords are never in migration files; the migration reads them from `ZOGO_DB_PASSWORD_PLATFORM`, `ZOGO_DB_PASSWORD_CLOUD`, `ZOGO_DB_PASSWORD_HOME` through Alembic `env.py` and issues `ALTER ROLE ... PASSWORD` using bound values at upgrade time [R14.5]. Default privileges are revoked from `PUBLIC` on every schema. Per-app role and schema names follow `zogo_app_{app_id}` and `app_{app_id}`; `cloud` and `home` are created by the initial migration, and later apps add their own role and schema through their own migrations [R9.10]. The `NOLOGIN` role `zogo_identity_lookup` is described under "Identity lookup function" [R18].

### DDL-level description

Names are descriptive; the migration author owns exact syntax.

```sql
-- platform.tenant
id uuid PRIMARY KEY,
name text NOT NULL CHECK (length(name) BETWEEN 1 AND 200),
is_demo boolean NOT NULL DEFAULT false,
created_at timestamptz NOT NULL DEFAULT now()

-- platform.membership
id uuid PRIMARY KEY,
tenant_id uuid NOT NULL REFERENCES platform.tenant(id) ON DELETE CASCADE,
subject text NOT NULL,
issuer text NOT NULL,
role text NOT NULL CHECK (role IN ('owner','admin','member','viewer')),
created_at timestamptz NOT NULL DEFAULT now(),
UNIQUE (tenant_id, issuer, subject)

-- platform.app_installation
id uuid PRIMARY KEY,
tenant_id uuid NOT NULL REFERENCES platform.tenant(id) ON DELETE CASCADE,
app_id text NOT NULL CHECK (app_id ~ '^[a-z][a-z0-9_]{2,31}$'),
installed_at timestamptz NOT NULL DEFAULT now(),
UNIQUE (tenant_id, app_id)

-- platform.audit_event (append-only)
id uuid PRIMARY KEY,
tenant_id uuid NOT NULL REFERENCES platform.tenant(id),
actor_subject text NOT NULL,
action text NOT NULL,
target_id text NOT NULL,
correlation_id text NOT NULL,
occurred_at timestamptz NOT NULL DEFAULT now()
```

`platform.tenant` is tenant-owned in the sense that its `id` is the tenant boundary. It has RLS forced with the policy `id = current_tenant()`. The tables `membership`, `app_installation` and `audit_event` carry `tenant_id` and are the Tenant_Owned_Entities for [R6.5] and [R7].

Subject storage: `issuer` and `subject` are stored raw in `platform.membership` because together they are the Identity_Key (Local_Test_Auth uses issuer `zogo-local`); it is hashed (SHA-256) only in logs and spans.

### RLS policies [R7.1, R7.4]

Helper function, owned by `zogo_migrator`, stable and `PARALLEL SAFE`:

```sql
CREATE FUNCTION platform.current_tenant() RETURNS uuid AS $$
  SELECT NULLIF(current_setting('zogo.tenant_id', true), '')::uuid
$$ LANGUAGE sql STABLE;
```

An invalid, non-UUID setting makes the cast raise `invalid_text_representation`. That error aborts the statement, so no row is returned or modified, which satisfies "return zero rows or fail" [R7.4].

For each Tenant_Owned_Entity `t`:

```sql
ALTER TABLE t ENABLE ROW LEVEL SECURITY;
ALTER TABLE t FORCE ROW LEVEL SECURITY;
CREATE POLICY tenant_isolation ON t
  USING (tenant_id = platform.current_tenant())
  WITH CHECK (tenant_id = platform.current_tenant());
```

`audit_event` additionally has no UPDATE or DELETE grant for application roles, making it append-only.

### Identity lookup function [R3.5, R5]

```sql
CREATE FUNCTION platform.memberships_for_subject(p_issuer text, p_subject text)
RETURNS TABLE (tenant_id uuid, tenant_name text, role text)
LANGUAGE sql SECURITY DEFINER SET search_path = platform, pg_temp AS $$ ... $$;
```

The function is owned by `zogo_identity_lookup` (`NOLOGIN NOSUPERUSER NOBYPASSRLS`), runs `SECURITY DEFINER` with the fixed `search_path = platform, pg_temp`, and filters on both arguments, so one call returns only the memberships of one Identity_Key [R18.1, R18.2]. The role holds column-level `SELECT` on `platform.membership` (`tenant_id`, `issuer`, `subject`, `role`) and `platform.tenant` (`id`, `name`) only, and no privilege on any other table or schema [R18.3]. `FORCE ROW LEVEL SECURITY` stays on both tables. A dedicated policy `identity_lookup_read ... TO zogo_identity_lookup USING (true)` lets the function read them, while `zogo_platform` remains limited to `tenant_isolation` [R18.8]. `EXECUTE` is revoked from `PUBLIC` and granted only to `zogo_platform` [R18.4]. Because the role cannot log in, the function is the only way to use its privileges. The API passes only the issuer and subject of the validated Identity [R18.5].

Negative tests [R18.6, R18.7]: under `SET ROLE zogo_identity_lookup`, `SELECT` on `platform.app_installation`, `platform.audit_event`, every `app_cloud` and `app_home` table, and any other column of `membership` or `tenant` fails with SQLSTATE `42501`. `zogo_app_cloud` and `zogo_app_home` fail with `42501` on `EXECUTE`. An unknown Identity_Key returns zero rows, and a known one returns no row of another key.

### App installation and registry linkage

`platform.app_installation.app_id` is validated against the App_Registry by the service layer when installing, not by a foreign key, since manifests are files. The service rejects installing an `app_id` absent from the registry.

### Seed data [R14.6 to R14.8]

Fixed UUIDs live in `platform_core.seed.constants`. Seeded memberships use issuer `zogo-local`. Seeded tenants have `is_demo` true and are created through `platform_core.tenants.create_tenant` (the Tenant_Factory), the same function later demo provisioning uses [R14.6, R14.12].

| Item          | Value                                                                                                           |
| ------------- | --------------------------------------------------------------------------------------------------------------- |
| Tenants       | `tenant_alpha`, `tenant_beta`                                                                                   |
| Memberships   | `alice` owner of alpha; `bob` member of alpha; `carol` owner of beta; `dave` member of alpha and member of beta |
| Installations | `cloud` and `home` in both tenants                                                                              |

The seed uses `INSERT ... ON CONFLICT (id) DO NOTHING` so a second run changes no row count. It runs as the migration role and exits non-zero without writing when `ZOGO_ENV` is `staging` or `production`.

### Error_Envelope [R11.3, R11.10]

```json
{
  "error": {
    "code": "string",
    "message": "string",
    "correlation_id": "string",
    "details": []
  }
}
```

Pydantic model `ErrorEnvelope` and Zod `ErrorEnvelopeSchema` are kept equal by a contract test that validates sample payloads against both.

### Error-code table

| HTTP | `error.code`                   | Trigger                                                                                 | Req                |
| ---- | ------------------------------ | --------------------------------------------------------------------------------------- | ------------------ |
| 400  | `tenant_selection_required`    | multiple memberships, no `X-Zogo-Tenant`                                                | R5.7               |
| 401  | `unauthenticated`              | missing, malformed or invalid token; `test:` token outside permitted env                | R3.4, R4.1, R4.3   |
| 403  | `no_membership`                | valid identity with no membership                                                       | R3.5               |
| 403  | `tenant_not_permitted`         | selector names a foreign tenant                                                         | R5.5               |
| 403  | `forbidden`                    | role lacks permission; `TenantMismatchError`                                            | R5.10, R6.4        |
| 404  | `not_found`                    | missing or cross-tenant entity; app not installed; storage object absent; unknown route | R6.3, R8.14, R13.8 |
| 405  | `method_not_allowed`           | framework 405                                                                           | R11.10             |
| 409  | `duplicate_app_id`             | registering an existing app                                                             | R8.7               |
| 413  | `payload_too_large`            | object over size cap                                                                    | R13.5              |
| 422  | `validation_error`             | request validation, `limit` over 200                                                    | R6.7, R11.11       |
| 422  | `client_tenant_id_rejected`    | body or query `tenant_id` differs from context                                          | R5.9               |
| 422  | `invalid_manifest`             | unknown field, forbidden key, schema violation                                          | R8.4, R8.9         |
| 422  | `unsupported_manifest_version` | version outside supported set                                                           | R8.5               |
| 422  | `unknown_module`               | module not in allowlist                                                                 | R8.6               |
| 422  | `invalid_storage_key`          | relative key fails validation                                                           | R13.3              |
| 500  | `internal_error`               | unhandled exception                                                                     | R11.9              |
| 503  | `auth_provider_unavailable`    | JWKS unreachable and no fresh cache                                                     | R3.6               |
| 503  | `storage_unavailable`          | storage endpoint unreachable or 5xx                                                     | R13.10             |

`insecure_auth_mode` is a startup-only log code, not an HTTP response code [R4.2].

### API contracts

All paths are prefixed `/api/v1`. Every response carries `X-Correlation-ID`.

**`GET /health`** (no auth)

```json
200 {"status": "ok"}
```

**`GET /ready`** (no auth)

```json
200 {"status": "ready", "checks": {"database": "ok", "migrations": "ok", "apps": "ok"}}
503 {"status": "not_ready", "checks": {"database": "fail", "migrations": "ok", "apps": "ok"}}
503 {"status": "not_ready", "checks": {"database": "ok", "migrations": "fail", "apps": "ok"}}
503 {"status": "not_ready", "checks": {"database": "ok", "migrations": "ok", "apps": "fail"}}
```

**`GET /me`** (Bearer; optional `X-Zogo-Tenant: <tenant uuid>`)

```json
200 {"issuer": "zogo-local", "subject": "alice", "tenant_id": "<uuid>", "tenant_name": "tenant_alpha",
     "role": "owner", "apps": ["cloud", "home"]}
```

Errors: 400 `tenant_selection_required`, 401, 403 `no_membership` or `tenant_not_permitted`.

**`GET /apps`** (Bearer; optional `X-Zogo-Tenant`; optional `limit` default 50, max 200, and `offset`)

```json
200 [{"app_id": "cloud", "display_name": "ZOGO Cloud", "manifest_version": 1}]
```

Returns only apps both registered in the process and installed for the context tenant [R8.13].

**App registration endpoint** (`POST /apps/registrations`, permission `app.install`, local and test environments and admin use). Body is a raw App_Manifest. 201 on success; 409 `duplicate_app_id`; 422 for manifest errors. The endpoint is mounted only when `ZOGO_ENV` is `local` or `test` [R8.15]. In `staging` and `production`, manifests load only through the App_Loader at startup and the route is not mounted, so the request returns the standard 404 `not_found` envelope and registers nothing [R8.16]. This keeps the registry immutable in production and limits blast radius [R8.4, R8.7].

**Storage routes** are not part of the public surface in this spec; the adapter is exercised through an internal test-only router (`/api/v1/_test/storage`, mounted only when `ZOGO_ENV` is `local` or `test`) so negative tenant tests can call it over HTTP [R13.8].

## Correctness Properties

_A property is a characteristic or behavior that should hold true across all valid executions of a system-essentially, a formal statement about what the system should do. Properties serve as the bridge between human-readable specifications and machine-verifiable correctness guarantees._

Prework reflection: the testable acceptance criteria were consolidated. Token rejection criteria (3.2, 3.3, 3.9) became one property. Failure-response content (3.4, 3.7) and envelope shape (11.10, 11.11) overlap and were kept as two properties with different quantifiers. Tenant-selection criteria 5.4 to 5.7 became one property. Client-supplied identifiers (5.8, 5.9, 9.9) became one property. Redaction criteria 11.5, 11.6, 11.7 and 12.6 became one property over log lines and one over span attributes. Setting-scope criteria 7.3, 7.4 and 7.7 became two properties. Idempotence of seed (14.7) is its own property. Integration-only criteria (setup, role grants, up/down/up, CI wiring) are covered in the Testing Strategy, not as properties. The amendments added Properties 37 to 39 (identity-key namespacing, per-app naming convention, tenant factory). The registration endpoint, the loader group allowlist and the identity lookup privileges are example and integration tests.

PBT notes: properties that need PostgreSQL run against the real server with Hypothesis settings of at least 100 examples and bounded data sizes, using per-example transaction rollback to keep cost low.

### Property 1: Settings validation rejects invalid configuration without leaking values

_For any_ environment mapping in which at least one required variable is missing or invalid, `ZOGO_ENV` is outside `{local, test, staging, production}`, or the worker lease is not greater than twice the poll interval, settings loading SHALL fail, SHALL name every invalid variable, and SHALL NOT include any variable value in the error output.

**Validates: Requirements 2.4, 2.6, 16.1, 16.3**

### Property 2: Worker settings range acceptance

_For any_ integers `poll` and `lease`, the settings model SHALL accept them if and only if `1 <= poll <= 60`, `10 <= lease <= 900` and `lease > 2 * poll`.

**Validates: Requirements 16.1, 16.3**

### Property 3: Invalid tokens are always rejected

_For any_ JWT, signed by a generated key pair, whose algorithm is outside the allowlist (including `none` and `HS*`), whose `iss` differs from the configured issuer, whose `aud` lacks the configured audience, whose `exp` is more than 60 seconds in the past, whose `nbf` is more than 60 seconds in the future, or whose signature has been altered, the OIDC_Adapter SHALL raise `unauthenticated`, and the same test cases run against Local_Test_Auth with malformed tokens SHALL also raise `unauthenticated`.

**Validates: Requirements 3.2, 3.3, 3.9**

### Property 4: Valid tokens yield the token subject

_For any_ valid JWT within issuer, audience, algorithm and time constraints (including clock skew up to 60 seconds), the OIDC_Adapter SHALL return an Identity whose subject and issuer equal the token's `sub` and `iss`.

**Validates: Requirements 3.2**

### Property 5: Authentication failure responses reveal nothing

_For any_ failing token and any request, the HTTP response SHALL be 401 with `WWW-Authenticate: Bearer` and `error.code` equal to `unauthenticated`, and the response body and headers SHALL NOT contain the token string, the configured issuer URL, the configured audience, or the underlying library exception text.

**Validates: Requirements 3.4, 3.7**

### Property 6: Local test auth is gated by environment and seed data

_For any_ subject string and any environment value, a `test:<subject>` token SHALL authenticate if and only if `ZOGO_ENV` is `local` or `test`, `ZOGO_AUTH_MODE` is `local_test`, and the subject exists in the seed data, with the resulting Identity issuer equal to `zogo-local`; in every other combination it SHALL yield 401 `unauthenticated`.

**Validates: Requirements 4.1, 4.3**

### Property 7: Tenant resolution

_For any_ set of memberships of one identity and any optional `X-Zogo-Tenant` selector, `resolve_tenant` SHALL return the selected membership when the selector names a membership held; SHALL fail with `tenant_not_permitted` when it names a tenant not held; SHALL return the sole membership when no selector is given and exactly one exists; SHALL fail with `tenant_selection_required` when no selector is given and several exist; and SHALL fail with `no_membership` when none exist.

**Validates: Requirements 3.5, 5.4, 5.5, 5.6, 5.7**

### Property 8: Client-supplied identifiers never influence context

_For any_ request body and query string containing arbitrary `tenant_id` and `app_id` values, the derived Request_Context, the selected database connection and the storage prefix SHALL equal those derived from the same request without those fields; and when a `tenant_id` differs from the context tenant the response SHALL be 422 `client_tenant_id_rejected` with no handler side effect.

**Validates: Requirements 5.8, 5.9, 9.9**

### Property 9: Permission matrix

_For any_ Role and Permission pair, the authorization check SHALL return allow if and only if the pair is in `PERMISSION_MATRIX`, and a denied check SHALL produce 403 `forbidden`.

**Validates: Requirements 5.10, 5.11**

### Property 10: Repository statements are tenant-scoped

_For any_ Repository operation (get, list, update, delete) and any Request_Context, the compiled SQL statement SHALL contain the predicate `tenant_id = :ctx_tenant_id` bound to the context tenant, and for any insert the stored `tenant_id` SHALL equal the context tenant.

**Validates: Requirements 6.1**

### Property 11: Tenant mismatch is rejected before execution

_For any_ entity whose `tenant_id` differs from the Request_Context tenant, an insert or update through the Repository SHALL raise `TenantMismatchError` and execute zero statements.

**Validates: Requirements 6.4**

### Property 12: Cross-tenant access is indistinguishable from absence

_For any_ Tenant_Owned_Entity row in Tenant A and any member of Tenant B only, read, update and delete by the row's identifier SHALL each return 404 `not_found` with status code and body shape (apart from `correlation_id`) identical to the response for a random nonexistent identifier; list SHALL return zero Tenant A rows; and the Tenant A row SHALL be unchanged.

**Validates: Requirements 6.3, 6.5, 6.7**

### Property 13: Pagination bounds

_For any_ list request, a `limit` between 1 and 200 SHALL return at most `limit` rows, an omitted `limit` SHALL return at most 50 rows, and a `limit` above 200 SHALL return 422 `validation_error`.

**Validates: Requirements 6.7**

### Property 14: Row Level Security isolates tenants without repository help

_For any_ two tenants A and B, any rows generated for each Tenant_Owned_Entity, and a connection as the application role with `zogo.tenant_id` set to B, a select from every Tenant_Owned_Entity SHALL return zero rows belonging to A, and this SHALL hold both when queries go through no Repository code and when the repository tenant predicate is removed by a test double.

**Validates: Requirements 7.1, 7.8, 7.9**

### Property 15: Missing or invalid tenant setting fails closed

_For any_ Tenant_Owned_Entity and any tenant setting value that is unset, empty, or not a valid UUID, a select SHALL return zero rows or raise an error, and an insert, update or delete SHALL fail or affect zero rows.

**Validates: Requirements 7.4**

### Property 16: Tenant setting does not outlive its transaction

_For any_ interleaved sequence of requests for tenants drawn from a generated set, executed over one reused database connection, each request SHALL observe only rows of its own tenant, and after each COMMIT or ROLLBACK `current_setting('zogo.tenant_id', true)` SHALL be NULL or empty.

**Validates: Requirements 7.2, 7.3, 7.7**

### Property 17: Manifest round trip

_For any_ valid App_Manifest, serialising it to JSON and parsing the result through the Manifest_Schema SHALL produce an object equal to the original, and loading it into the App_Registry then retrieving it by `app_id` SHALL return field values equal to the loaded values.

**Validates: Requirements 8.3, 8.11**

### Property 18: Manifest validation rejects malformed manifests

_For any_ manifest document that has an `app_id` not matching `^[a-z][a-z0-9_]{2,31}$`, an unknown field at any path, a key named `secret`, `password`, `token` or `api_key` at any depth, a `manifest_version` outside the supported set, or a module outside the Module_Allowlist of its own App_Definition, the App_Registry SHALL reject it with the corresponding error code (`invalid_manifest`, `unsupported_manifest_version` or `unknown_module`), SHALL list each offending path or supported versions in `details`, and SHALL leave the registry unchanged.

**Validates: Requirements 8.1, 8.2, 8.4, 8.5, 8.6, 8.9**

### Property 19: Duplicate registration is rejected

_For any_ valid manifest registered twice, the second registration SHALL fail with `duplicate_app_id` and the registry SHALL still hold the first manifest unchanged.

**Validates: Requirements 8.7**

### Property 20: App listing reflects installations only

_For any_ set of registered manifests and any set of installations for a tenant, `GET /apps` SHALL return exactly the apps that are both registered and installed for the context tenant, and an app-scoped request for any other `app_id` SHALL return 404 `not_found`.

**Validates: Requirements 8.13, 8.14**

### Property 21: Health and readiness never disclose secrets or extra keys

_For any_ database state (up, down, behind head) and any assignment of canary values to secret environment variables, the bodies of `/health` and `/ready` SHALL contain only the keys `status` and `checks`, check values SHALL be `ok` or `fail`, and no canary string SHALL appear in any response body or header.

**Validates: Requirements 10.5, 10.6**

### Property 22: Every protected route requires authentication

_For any_ route in the OpenAPI document under `/api/v1/` other than the health and readiness routes, a request without a valid `Authorization` header SHALL return 401.

**Validates: Requirements 10.7**

### Property 23: Correlation ID selection and propagation

_For any_ `X-Correlation-ID` header value, the request Correlation_ID SHALL equal the header value if it matches `^[A-Za-z0-9._-]{8,64}$` and otherwise SHALL be a UUID v4, and the same value SHALL appear in the response header, in `error.correlation_id` of any error response, and in every log record written for that request.

**Validates: Requirements 11.2, 11.3, 11.4**

### Property 24: Log records are well-formed single-line JSON

_For any_ log message and extra fields, the formatted record SHALL be exactly one line of valid JSON containing `timestamp` (RFC 3339 UTC), `level`, `logger`, `message` and `correlation_id`.

**Validates: Requirements 11.1**

### Property 25: Redaction removes secrets from log output

_For any_ log record whose fields, message, exception text or stack trace contain canary secret values (under sensitive key names, as configured secret values of length at least 8, or as JWT-shaped strings), the emitted line SHALL contain zero occurrences of any canary value, and values under sensitive key names SHALL equal `[REDACTED]` at any nesting depth.

**Validates: Requirements 11.5, 11.6, 11.7**

### Property 26: Span attributes are not altered by or matched against redaction rules

_For any_ request carrying canary secrets in headers, body or exception messages, no exported span attribute value SHALL contain a canary value.

**Validates: Requirements 12.6**

### Property 27: Subject is logged only as a hash

_For any_ subject string, log records written while serving that request SHALL contain `subject_hash` equal to the SHA-256 hex digest of the subject and SHALL NOT contain the raw subject.

**Validates: Requirements 11.8**

### Property 28: Every error response is an Error_Envelope

_For any_ request that produces a 4xx or 5xx response, including framework 404, 405 and 422 responses and unhandled exceptions, the body SHALL parse as an Error_Envelope with a non-empty `code`, `message` and `correlation_id`, and for validation errors each `details` entry SHALL contain only `loc` and `msg` and no submitted input value.

**Validates: Requirements 11.9, 11.10, 11.11**

### Property 29: Storage key construction and validation

_For any_ `relative_key`, key building SHALL succeed if and only if the key is non-empty, at most 512 bytes in UTF-8, has no `..`, no leading `/`, no backslash and no NUL, and on success the full key SHALL equal `{app_id}/{tenant_id}/{relative_key}` from the Request_Context; otherwise `InvalidStorageKeyError` SHALL be raised.

**Validates: Requirements 13.2, 13.3**

### Property 30: Storage round trip and checksum

_For any_ byte string within the size limit, `put` followed by `get` of the same key SHALL return identical bytes, and the `sha256` returned by `put` SHALL equal the SHA-256 of the bytes.

**Validates: Requirements 13.6, 13.9**

### Property 31: Signed URL expiry bounds

_For any_ value of `expires_seconds`, `signed_url` SHALL succeed if and only if the value is an integer from 1 to 900, and otherwise SHALL raise `ValueError`.

**Validates: Requirements 13.4**

### Property 32: Storage tenant isolation

_For any_ object stored under Tenant A and any request authenticated in Tenant B only, `get`, `delete` and `signed_url` for the same relative key SHALL result in 404 `not_found` and the object SHALL remain readable by Tenant A.

**Validates: Requirements 13.8**

### Property 33: Migrations are idempotent and leave RLS enforced

_For any_ number of repeated `alembic upgrade head` runs (one to three) on an empty database, the schema dump after the second and later runs SHALL equal the dump after the first, and for every table with a `tenant_id` column RLS SHALL be enabled and forced.

**Validates: Requirements 14.1, 14.2, 14.9**

### Property 34: Seed is idempotent

_For any_ number of seed runs (one to three) on a migrated database, the row count of every seeded table after the second and later runs SHALL equal the count after the first run.

**Validates: Requirements 14.7**

### Property 35: Vulnerability allowlist expiry

_For any_ allowlist entry and evaluation date, the entry SHALL suppress a finding only if the evaluation date is on or before its expiry date and the expiry date is no more than 90 days after its entry date.

**Validates: Requirements 15.3, 15.4**

### Property 36: Contract schema round trip

_For any_ valid Error_Envelope or `/api/v1/me` response object, serialising it to JSON and parsing it through the Zod schema SHALL yield a value equal to the original, and the Pydantic and Zod schemas SHALL accept and reject the same generated samples.

**Validates: Requirements 17.9, 11.10, 5.3**

### Property 37: Local test identities cannot collide with OIDC identities

_For any_ subject string `s` and any OIDC issuer `i` other than `zogo-local`, the Identity_Key of a Local_Test_Auth identity for `s` SHALL differ from the Identity_Key of an OIDC identity with subject `s` and issuer `i`, and settings validation SHALL reject `zogo-local` as `ZOGO_OIDC_ISSUER`.

**Validates: Requirements 4.7, 4.8, 5.1**

### Property 38: Per-app names follow the convention

_For any_ valid `app_id`, `app_setting_names(app_id)` SHALL return `ZOGO_DATABASE_URL_{APP_ID_UPPER}`, `ZOGO_STORAGE_ACCESS_KEY_{APP_ID_UPPER}`, `ZOGO_STORAGE_SECRET_KEY_{APP_ID_UPPER}`, `ZOGO_APPROVAL_TTL_SECONDS_{APP_ID_UPPER}`, the role `zogo_app_{app_id}` and the schema `app_{app_id}`, and for any two distinct valid `app_id` values the returned names SHALL be pairwise distinct.

**Validates: Requirements 9.10**

### Property 39: Tenant factory defaults and idempotence

_For any_ tenant identifier and name, creating the tenant through the Tenant_Factory without an `is_demo` value SHALL store `is_demo` equal to false, and for any repeated call with the same identifier and any other name or `is_demo` value the stored row SHALL remain unchanged.

**Validates: Requirements 14.11, 14.12**

## Error Handling

| Condition                                              | Behaviour                                                                                                                                   | Req          |
| ------------------------------------------------------ | ------------------------------------------------------------------------------------------------------------------------------------------- | ------------ |
| Settings invalid at startup                            | one log record per invalid variable, no value, exit non-zero before binding a port                                                          | R2.4         |
| `local_test` with `staging`/`production`               | log `insecure_auth_mode`, exit non-zero, open no socket                                                                                     | R4.2, R4.5   |
| DB role is superuser or `BYPASSRLS`, or owns relations | exit non-zero at startup                                                                                                                    | R7.5         |
| Manifest invalid at startup                            | log path and each error, exit non-zero                                                                                                      | R8.12        |
| JWKS unreachable and cache stale                       | 503 `auth_provider_unavailable`                                                                                                             | R3.6         |
| Database unreachable at request time                   | 503 `service_unavailable` is not introduced; the route returns 500 `internal_error` with logged cause, except `/ready` which reports `fail` | R10.3, R11.9 |
| Database query timeout in `/ready`                     | 2 s timeout, `checks.database = fail`                                                                                                       | R10.3        |
| Storage failure                                        | 503 `storage_unavailable`, no endpoint in body                                                                                              | R13.10       |
| OTLP endpoint down                                     | requests unaffected; at most one WARNING per 60 s naming only the failure class                                                             | R12.5        |
| Unhandled exception                                    | 500 `internal_error`, stack trace logged through Redactor                                                                                   | R11.9        |
| Audit insert fails                                     | the whole transaction rolls back; the change is not committed without its audit row                                                         | R5.12        |

Additional startup failures: an entry point that fails to load, an invalid App_Definition, or a missing per-app setting for a discovered app logs the cause without values and exits non-zero before a port is bound [R8.21, R9.11]. `POST /api/v1/apps/registrations` returns the standard 404 `not_found` envelope when `ZOGO_ENV` is `staging` or `production` because the route is not mounted [R8.16]. `/ready` reports `checks.apps` as `fail` with HTTP 503 when app loading did not complete [R10.9].

Error mapping is centralised. Domain exceptions (`NotFound`, `TenantMismatchError`, `TenantNotPermitted`, `TenantSelectionRequired`, `NoMembership`, `ManifestError`, `InvalidStorageKeyError`, `StorageUnavailable`, `PayloadTooLarge`) are translated in one `exception_handlers.py`, so no route builds an error body by hand. Messages are fixed strings per code and never interpolate user input, tokens, URLs or exception text.

The `Verification` rule of the product (no success state without evidence) applies here as follows: `/ready` reports `ok` only after observing the database answer and the migration head, and the seed and migration tests assert observed database state rather than command exit codes alone.

## Testing Strategy

### Approach

Dual approach: example-based unit and integration tests for concrete behaviour, edge cases and wiring; property-based tests for the 39 properties above. No test is marked complete without executed evidence.

### Tools

- Python: `pytest`, `pytest-asyncio`, `httpx.AsyncClient` with the FastAPI ASGI transport, **Hypothesis** for properties, `cryptography` for generated key pairs, a local JWKS test server.
- TypeScript: `Vitest`, `@testing-library/react`, **fast-check** for property tests of the contracts package.
- E2E: `Playwright` with `@axe-core/playwright` for the accessibility check.
- Database: a real PostgreSQL 15+ server addressed by `ZOGO_TEST_DATABASE_URL`. If it is unset, selected integration tests fail with a message naming the variable and are never silently skipped [R14.10].
- No Docker anywhere in the test path [R1.2, R15.9].

### Property-based test rules

- Each property is implemented by exactly one property-based test. No hand-rolled generators framework; use Hypothesis strategies or fast-check arbitraries.
- Minimum 100 examples per property (`@settings(max_examples=100)`; fast-check `numRuns: 100`). Database-backed properties (12, 14, 15, 16, 33, 34, 39) keep generated data small and roll back per example; Properties 33 and 34 run the bounded run counts stated above.
- Each test carries a comment tag: `Feature: platform-foundation, Property {number}: {property title}`.
- Hypothesis database and seeds are recorded in CI output so failures reproduce.

### Mapping of properties to layers

| Properties                                   | Layer                                                                                   | Notes                                             |
| -------------------------------------------- | --------------------------------------------------------------------------------------- | ------------------------------------------------- |
| 1, 2, 7, 9, 13 (limit logic), 24, 29, 31, 35, 37, 38 | pure unit                                                                               | no I/O                                            |
| 3, 4, 5, 6                                   | contract (ASGI app + local JWKS)                                                        | same suite runs for both adapters                 |
| 8, 20, 22, 23, 28                            | API contract tests                                                                      | enumerate OpenAPI routes where relevant           |
| 10, 11                                       | unit with SQL compilation and a recording session                                       | no database needed                                |
| 12, 13, 14, 15, 16, 39                           | integration on PostgreSQL                                                               | application role, not superuser                   |
| 17, 18, 19                                   | unit                                                                                    | manifest generators include nested forbidden keys |
| 21, 25, 26, 27                               | unit and API contract with canary secrets                                               | log capture and in-memory span exporter           |
| 30, 32                                       | storage contract (fake always; real endpoint when `ZOGO_STORAGE_CONTRACT_ENDPOINT` set) |                                                   |
| 33, 34                                       | integration on a scratch database                                                       | uses migration role                               |
| 36                                           | Vitest with fast-check, plus Python cross-check                                         |                                                   |

### Example-based and integration tests (not property-based)

- Setup and scripts [R1]: README command order, `validate_workspace.py` failures for Docker references, Python-version mismatch and unlisted pinned dependency; CI job `fresh-clone-setup` on Windows and Linux.
- Config [R2]: `.env.example` has no scanner findings; every settings variable appears in the root `.env.example`; every required per-app variable of each discovered app appears in that app's own `env.example`, and the `reference_third` fixture passes with no edit to the root file; `.gitignore` lines.
- Auth [R3, R4]: 401/403/503 mappings, `WWW-Authenticate` header, production start with `local_test` exits non-zero and opens no socket, `WARNING` log with `auth_mode`.
- Tenancy [R5, R6]: `/me` shape (including `issuer`), audit rows written for membership and installation changes, route modules do not import SQLAlchemy sessions or engines (AST lint), registry test that fails naming any `tenant_id` table lacking a negative test.
- **Negative tenant tests** [R6.5, R7, R9, R13.8]: for every Tenant_Owned_Entity and for storage, a Tenant A row/object is created, a Tenant B-only member attempts read, update, delete, list and sign, and the test asserts 404, zero A rows and an unchanged A row. A database-level test connects as the application role with setting B and selects from every tenant table.
- Role isolation [R9.4]: connect as `zogo_app_cloud`, expect SQLSTATE `42501` for every table in `app_home`, and the mirror.
- Pooler [R7.7]: interleaved A/B requests on one reused connection (Property 16 plus one deterministic example).
- Startup guards [R7.5]: superuser and `BYPASSRLS` roles make the API exit non-zero.
- Registry [R8.8, R8.10, R8.12, R8.15 to R8.21]: AST test for banned calls and for `entry_points` outside `loader.py`; the `reference_third` fixture distribution registers through its own entry point with no changed files in `packages/`, `services/api/` or `domains/`; an entry point in a non-allowlisted group is never loaded; a broken entry point exits non-zero; `POST /api/v1/apps/registrations` returns 201 in `local` and `test` and 404 `not_found` with no registration in `staging` and `production`; invalid manifest at startup exits non-zero.
- Identity lookup [R18]: negative privilege tests under `SET ROLE zogo_identity_lookup` (42501 on every other table, schema and column), 42501 on `EXECUTE` for `zogo_app_cloud` and `zogo_app_home`, zero rows for an unknown key and no cross-key rows.
- Tenant factory and seed [R14.11 to R14.13]: `is_demo` defaults to false, seeded tenants are true, a refused seed in `staging` or `production` never calls the factory.
- Health [R10.1 to R10.4, R10.8]: latency p95 at or below 200 ms over 100 local requests (smoke), 503 on forced DB failure and on stale migrations, OpenAPI 404 in production.
- Observability [R12]: span attributes, no outbound connection without endpoint, unreachable endpoint leaves status codes unchanged.
- Migrations [R14]: `upgrade head`, `downgrade base`, `upgrade head` with schema dump diff of zero lines; single `alembic heads`; no role password in migration files; seed refuses `staging` and `production`; seed fixed UUIDs and memberships.
- CI [R15]: synthetic credential detected by the scanner; scan job fails on non-allowlisted high or critical finding; frontend bundle scan.
- Worker hook [R16]: `workers/mission-worker` exits non-zero on invalid settings.

### Frontend tests

- Vitest and Testing Library, example-based: loading (`role="status"` with `Loading`), success, 401 sign-in prompt, 403 and 5xx `role="alert"` with message and correlation ID, empty apps message, no `tenant_id` or `app_id` in outgoing request bodies, tenant selection only through `X-Zogo-Tenant` [R17.1 to R17.5, R17.7].
- Playwright: keyboard-only traversal, visible focus, landmarks, axe scan reporting zero serious or critical violations [R17.6]. Each frontend builds with the other's directory absent [R9.8]. Bundle secret scan [R17.8].
- Property 36 uses fast-check in `packages/contracts`.
- UI rendering is deliberately not property-tested.

### Applicability notes

PBT applies to the pure logic (settings, token validation, tenant resolution, manifest validation, key building, redaction, correlation IDs, allowlist expiry), to database-enforced isolation (bounded, real PostgreSQL), and to serialisers. PBT does not apply to CI wiring, role grants, hosting configuration or UI layout; those use smoke, integration and snapshot-free example tests as listed above.

### Evidence and spec upkeep

- Test commands: `uv run pytest tests/unit tests/contract`, `uv run pytest tests/integration` (requires `ZOGO_TEST_DATABASE_URL`), `pnpm -r test` (Vitest, single run), `pnpm exec playwright test`.
- Versions and quotas are recorded in `docs/compatibility.md` after compatibility is tested; nothing is pinned before that.
- `tasks.md` is updated to match this design, and a task is marked complete only with executed test output.

### Resolved decisions

The three open items of the first draft were accepted: the identity lookup role and function (R18), the registration endpoint mounted only in `local` and `test` (R8.15, R8.16), and the seed subjects under issuer `zogo-local` (R4.7, R5.1). Entry-point app discovery (R8.17 to R8.21) and the demo-tenant flag (R14.11 to R14.13) were added afterwards.
