# Implementation Plan: Platform Foundation

## Overview

This plan implements `requirements.md` and `design.md` for the domain-neutral ZOGO foundation. Python (typed, `mypy --strict` on public interfaces) is used for the API, shared packages, migrations and scripts. TypeScript (strict) is used for the frontends and `packages/contracts`. Order of work: workspace and configuration, settings and logging, database/migrations/roles/RLS, authentication, request context and repositories, manifest registry, storage, health and readiness, OpenTelemetry, worker hook, frontend shells, CI and scanning, documentation and compatibility.

No task is complete. A task may be marked complete only with executed test output, per the quality rule. Tests sit next to the code they check. Optional sub-tasks (marked `*`) are tests; each correctness property from `design.md` is its own optional sub-task.

### Accepted decisions

The user accepted these decisions. They are encoded in the requirements and design, and the tasks below implement them.

1. Identity lookup: `zogo_identity_lookup` and `platform.memberships_for_subject(p_issuer, p_subject)` (Requirement 18, tasks 4.2 and 4.9).
2. Registration endpoint: `POST /api/v1/apps/registrations` is mounted only when `ZOGO_ENV` is `local` or `test` (Requirements 8.15 and 8.16, task 10.2).
3. Seed subjects `alice`, `bob`, `carol` and `dave` use issuer `zogo-local`, and identities are keyed by (issuer, subject) (Requirements 4.7, 4.8 and 5.1, tasks 4.3 and 6.3).
4. App discovery through `zogo.apps` entry points with per-app setting names by convention. `cloud` and `home` are migrated to entry points. The Composition_Root `services/api/app_modules.py` remains only as a mechanism for unmigrated apps and supplies none in the reference set (Requirements 8.17 to 8.23, 9.10 and 9.11, tasks 2.1, 10.1 and 10.2).
5. `platform.tenant.is_demo` and a shared Tenant_Factory (Requirements 14.11 to 14.13, task 4.3).
6. `GET /api/v1/me` also returns `issuer`, and shells compare the identity key (issuer, subject) (Requirements 5.3 and 17.10, tasks 8.4, 8.13, 16.1, 16.3 and 16.5).
7. The root `.env.example` documents the per-app naming convention without enumerating apps. Each app lists its own variables in `domains/<app>/env.example`, found through the `zogo.apps` entry points (Requirements 2.1, 2.5 and 8.23, tasks 2.4, 10.1, 10.2 and 10.7).
8. Tool names are underscore names under the mission-engine pattern, and an App_Manifest that lists tools uses them (Requirement 8.22, task 10.1).

## Tasks

- [x] 1. Workspace and configuration baseline
  - [x] 1.1 Create the monorepo skeleton with pnpm and uv workspaces
    - Create `apps/cloud-web`, `apps/home-web`, `services/api/zogo_api`, `workers/mission-worker`, `packages/contracts`, `packages/ui`, `packages/observability`, `packages/platform_core`, `domains/cloud`, `domains/home`, `migrations`, `tests/{unit,integration,contract,e2e,fixtures}`
    - Add root `pyproject.toml` (uv workspace, `requires-python` confirmed against the selected Strands release), `pnpm-workspace.yaml`, root `package.json`, strict `tsconfig.base.json`, ruff and mypy strict configuration, pytest configuration with an integration marker that fails (not skips) when `ZOGO_TEST_DATABASE_URL` is unset
    - Update `.gitignore` to exclude `.env` and `.env.*` and include `!.env.example`
    - Do not add versions to pins until tested; leave lockfile generation to the compatibility task
    - _Requirements: 1.2, 1.3, 1.9, 2.7, 9.8, 14.10_

  - [x] 1.2 Extend `scripts/validate_workspace.py`
    - Exit non-zero and print the file name when README setup text references a `Dockerfile`, `docker-compose*.yml` or a Kubernetes manifest
    - Exit non-zero and print both versions when `requires-python` is lower than the Strands minimum
    - Exit non-zero and print the dependency name when a pinned dependency is absent from `docs/compatibility.md`
    - Add unit tests for each failure and the passing case under `tests/unit/`
    - _Requirements: 1.7, 1.8, 1.10_

- [x] 2. Settings, structured logging and redaction
  - [x] 2.1 Implement the typed settings model in `services/api/zogo_api/settings.py`
    - Pydantic settings covering every variable in the design table; `SecretStr` for secrets
    - Validators: `ZOGO_ENV` enum, `local_test` forbidden in `staging` and `production` (code `insecure_auth_mode`), `ZOGO_OIDC_ALLOWED_ALGS` rejects `none` and `HS*`, worker ranges and `lease > 2 * poll` with a message naming both variables, secret minimum length of 8 in `staging` and `production`
    - Startup function logs one record per invalid variable name without its value and exits non-zero before any port is bound
    - Reject `ZOGO_OIDC_ISSUER` equal to `zogo-local`
    - Add pure `app_setting_names(app_id)` in `platform_core.apps.naming` returning `ZOGO_DATABASE_URL_{APP_ID_UPPER}`, `ZOGO_STORAGE_ACCESS_KEY_{APP_ID_UPPER}`, `ZOGO_STORAGE_SECRET_KEY_{APP_ID_UPPER}`, `ZOGO_APPROVAL_TTL_SECONDS_{APP_ID_UPPER}` (named only; its meaning and validation belong to mission-engine Requirement 11, criterion 14, and it is not required at startup), role `zogo_app_{app_id}` and schema `app_{app_id}`, and a validator that takes the discovered app ids and fails naming any missing per-app variable without its value (wired at startup in task 10.2)
    - _Requirements: 2.3, 2.4, 2.6, 4.2, 4.8, 9.10, 9.11, 16.1, 16.3_

  - [ ]\* 2.2 Write property test for settings validation
    - **Property 1: Settings validation rejects invalid configuration without leaking values**
    - **Validates: Requirements 2.4, 2.6, 16.1, 16.3**

  - [ ]\* 2.3 Write property test for worker settings ranges
    - **Property 2: Worker settings range acceptance**
    - **Validates: Requirements 16.1, 16.3**

  - [x] 2.4 Create `.env.example`, per-app env templates and the completeness tests
    - Root `.env.example` lists every platform variable read by the API and worker, one purpose-and-required comment per variable, placeholder values only, `ZOGO_AUTH_MODE=local_test` and `ZOGO_ENV=local`, and documents the per-app naming convention (`ZOGO_DATABASE_URL_{APP_ID_UPPER}`, `ZOGO_STORAGE_ACCESS_KEY_{APP_ID_UPPER}`, `ZOGO_STORAGE_SECRET_KEY_{APP_ID_UPPER}`, `ZOGO_APPROVAL_TTL_SECONDS_{APP_ID_UPPER}`) without enumerating any app
    - Create `domains/cloud/env.example` and `domains/home/env.example`, each with its own per-app variables and one purpose-and-required comment per variable
    - Add a test that fails naming any settings variable missing from the root `.env.example`, and a test that discovers apps through the `zogo.apps` entry points (same `load_apps` path), derives the required per-app names with `app_setting_names`, and fails naming the variable and template path when one is missing from that app's own env template (the discovery hook is completed in task 10.2)
    - Add a test that the root `.env.example` yields zero secret-scanner findings once the scanner config exists (wired in task 17.4)
    - _Requirements: 2.1, 2.2, 2.5, 4.4, 8.23_

  - [x] 2.5 Implement `packages/observability` logging
    - `JsonFormatter` (single-line JSON with `timestamp`, `level`, `logger`, `message`, `correlation_id`, optional `tenant_id`, `app_id`, `subject_hash`) using `contextvars`
    - `Redactor` with key rule, secret-environment-value rule (values of 8 characters or more) and JWT pattern rule, applied to message, args, extras and exception text
    - `hash_subject` returning the SHA-256 hex digest
    - _Requirements: 11.1, 11.4, 11.5, 11.6, 11.8, 11.9_

  - [ ]\* 2.6 Write property test for log record format
    - **Property 24: Log records are well-formed single-line JSON**
    - **Validates: Requirements 11.1**

  - [ ]\* 2.7 Write property test for redaction
    - **Property 25: Redaction removes secrets from log output**
    - **Validates: Requirements 11.5, 11.6, 11.7**

  - [ ]\* 2.8 Write property test for subject hashing in logs
    - **Property 27: Subject is logged only as a hash**
    - **Validates: Requirements 11.8**

  - [ ]\* 2.9 Write property test for per-app names
    - **Property 38: Per-app names follow the convention**
    - **Validates: Requirements 9.10**

- [x] 3. Checkpoint - settings and logging
  - Ensure all tests pass, ask the user if questions arise.

- [x] 4. Database, migrations, roles and RLS
  - [x] 4.1 Implement database core in `packages/platform_core/db`
    - Engine factories for the platform role and for each app role (`ZOGO_DATABASE_URL` and `ZOGO_DATABASE_URL_{APP_ID_UPPER}` for each discovered app, resolved through `app_setting_names`); app handlers select the engine from the routed `app_id` only
    - `tenant_transaction(engine, ctx)` issuing `set_config('zogo.tenant_id', :tenant_id, true)` as the first statement of one transaction; never session-level `SET`
    - `assert_role_unprivileged(conn)` checking `rolsuper`, `rolbypassrls` and relation ownership, exiting non-zero on failure
    - Add a static test that fails on session-level `SET` or `set_config(..., false)`
    - _Requirements: 7.2, 7.3, 7.5, 9.3, 9.5, 9.10_

  - [x] 4.2 Create Alembic environment and the initial migration
    - `migrations/env.py` uses `ZOGO_MIGRATION_DATABASE_URL` and reads role passwords from `ZOGO_DB_PASSWORD_PLATFORM`, `ZOGO_DB_PASSWORD_CLOUD`, `ZOGO_DB_PASSWORD_HOME` using bound values; no password in migration files
    - Create schemas `platform`, `app_cloud`, `app_home`; roles `zogo_migrator`, `zogo_platform`, `zogo_app_cloud`, `zogo_app_home` (`NOSUPERUSER NOBYPASSRLS NOCREATEDB NOCREATEROLE NOINHERIT`); revoke `PUBLIC` defaults; grants per the design
    - Create `platform.tenant`, `membership`, `app_installation`, `audit_event` (CHECK on role, unique `(tenant_id, issuer, subject)`, `platform.tenant.is_demo boolean NOT NULL DEFAULT false`, append-only audit grants), `platform.current_tenant()`, and ENABLE plus FORCE RLS with the `tenant_isolation` policy on every Tenant_Owned_Entity
    - Create the `NOLOGIN` role `zogo_identity_lookup` and the `SECURITY DEFINER` function `platform.memberships_for_subject(p_issuer, p_subject)` with fixed `search_path = platform, pg_temp`; column-level `SELECT` on `platform.membership` (`tenant_id`, `issuer`, `subject`, `role`) and `platform.tenant` (`id`, `name`) only; a dedicated RLS policy for the role; `EXECUTE` revoked from `PUBLIC` and granted only to `zogo_platform`
    - Migration must be idempotent on a second `upgrade head` and reversible
    - _Requirements: 5.1, 5.2, 7.1, 7.6, 9.1, 9.2, 14.1, 14.2, 14.5, 14.11, 18.1, 18.2, 18.3, 18.4, 18.8_

  - [x] 4.3 Implement the seed script `zogo.scripts.seed`
    - Fixed UUIDs in `platform_core.seed.constants`; tenants `tenant_alpha`, `tenant_beta`; memberships `alice` (owner alpha), `bob` (member alpha), `carol` (owner beta), `dave` (member alpha and beta); `cloud` and `home` installed in both
    - `INSERT ... ON CONFLICT (id) DO NOTHING`; exit non-zero without writing when `ZOGO_ENV` is `staging` or `production`
    - Subjects use the issuer constant `LOCAL_ISSUER = "zogo-local"`; seeded tenants have `is_demo` true
    - Implement the shared `create_tenant` function in `platform_core.tenants` (Tenant_Factory): `is_demo` defaults to false, an existing identifier is left unchanged; the seed calls it, and the refused seed in `staging` and `production` never does
    - _Requirements: 4.7, 14.6, 14.7, 14.8, 14.11, 14.12, 14.13_

  - [ ]\* 4.4 Write integration tests for migrations, roles and RLS
    - `upgrade head`, `downgrade base`, `upgrade head` with zero-line schema dump difference; single `alembic heads`; no role password in migration files; RLS enabled and forced on every table with `tenant_id`, failing by table name
    - As `zogo_app_cloud`, SQLSTATE `42501` for every `app_home` table and the mirror
    - Seed contents, fixed UUIDs, refusal in `staging` and `production`
    - Startup guard exits non-zero for superuser and `BYPASSRLS` roles
    - Missing `ZOGO_TEST_DATABASE_URL` fails with a message naming it
    - _Requirements: 7.5, 9.2, 9.4, 14.3, 14.4, 14.5, 14.6, 14.8, 14.9, 14.10_

  - [ ]\* 4.5 Write property test for migration idempotence
    - **Property 33: Migrations are idempotent and leave RLS enforced**
    - **Validates: Requirements 14.1, 14.2, 14.9**

  - [ ]\* 4.6 Write property test for seed idempotence
    - **Property 34: Seed is idempotent**
    - **Validates: Requirements 14.7**

  - [ ]\* 4.7 Write property test for fail-closed tenant setting
    - **Property 15: Missing or invalid tenant setting fails closed**
    - **Validates: Requirements 7.4**

  - [ ]\* 4.8 Write property test for transaction-local tenant setting
    - **Property 16: Tenant setting does not outlive its transaction**
    - **Validates: Requirements 7.2, 7.3, 7.7**

  - [ ]\* 4.9 Write integration tests for identity lookup privileges
    - Under `SET ROLE zogo_identity_lookup`, `SELECT` on `platform.app_installation`, `platform.audit_event`, every `app_cloud` and `app_home` table and any other column of `platform.membership` or `platform.tenant` fails with SQLSTATE `42501`
    - `zogo_app_cloud` and `zogo_app_home` fail with `42501` on `EXECUTE`; an unknown Identity_Key returns zero rows; a known key returns no row of another key; `EXECUTE` is not granted to `PUBLIC`
    - _Requirements: 18.1, 18.2, 18.3, 18.4, 18.6, 18.7, 18.8_

  - [ ]\* 4.10 Write property test for the tenant factory
    - **Property 39: Tenant factory defaults and idempotence**
    - **Validates: Requirements 14.11, 14.12**

- [x] 5. Checkpoint - database layer
  - Ensure all tests pass, ask the user if questions arise.

- [x] 6. Authentication adapters
  - [x] 6.1 Define auth interfaces in `platform_core.auth`
    - `Identity`, `AuthFailure` (`unauthenticated`, `provider_unavailable`), `AuthAdapter` Protocol
    - _Requirements: 3.1_

  - [x] 6.2 Implement `OIDCAdapter` with JWKS caching
    - Allowlisted algorithms checked first; `iss`, `aud`, `exp`, `nbf` with 60 second skew; non-empty `sub`; JWKS cache TTL from `ZOGO_OIDC_JWKS_CACHE_SECONDS`, one rate-limited refetch on unknown `kid`; `provider_unavailable` when unreachable and no fresh cache
    - No identity-vendor package; failures never carry the token, issuer, audience or library text; reject any token whose `iss` is `zogo-local`
    - _Requirements: 3.2, 3.3, 3.6, 3.7, 3.8, 4.8_

  - [x] 6.3 Implement `LocalTestAuth` and `build_auth_adapter`
    - Accept `test:<subject>` only for seeded subjects, only in `local` or `test`; defence-in-depth rejection in `staging` and `production`; WARNING log with `auth_mode=local_test`; factory raises `InsecureAuthModeError` for invalid combinations
    - Returned Identity has issuer `zogo-local`; lookup of seeded subjects goes through `platform.memberships_for_subject(issuer, subject)`
    - _Requirements: 4.1, 4.2, 4.3, 4.6, 4.7, 18.5_

  - [ ]\* 6.4 Write contract tests shared by both adapters
    - Local JWKS test server and generated key pair; cases: valid, expired, wrong audience, wrong issuer, disallowed algorithm, tampered signature; all failing cases yield `unauthenticated`
    - _Requirements: 3.9, 3.2, 3.3_

  - [ ]\* 6.5 Write property test for invalid tokens
    - **Property 3: Invalid tokens are always rejected**
    - **Validates: Requirements 3.2, 3.3, 3.9**

  - [ ]\* 6.6 Write property test for valid tokens
    - **Property 4: Valid tokens yield the token subject**
    - **Validates: Requirements 3.2**

  - [ ]\* 6.7 Write property test for local test auth gating
    - **Property 6: Local test auth is gated by environment and seed data**
    - **Validates: Requirements 4.1, 4.3**

  - [ ]\* 6.8 Write property test for identity-key namespacing
    - **Property 37: Local test identities cannot collide with OIDC identities**
    - **Validates: Requirements 4.7, 4.8, 5.1**

- [x] 7. API skeleton, error envelope and correlation
  - [x] 7.1 Implement the FastAPI app factory in `services/api/zogo_api`
    - `main.py` factory with versioned `/api/v1` router; startup checks (settings, auth mode, DB role guard, manifest load hook)
    - `middleware.py`: correlation ID (accept `^[A-Za-z0-9._-]{8,64}$`, else UUID v4), `X-Correlation-ID` on every response, context propagation to background tasks
    - `exception_handlers.py`: single mapping from domain exceptions and framework 404, 405, 422 and unhandled errors to the Error_Envelope; validation `details` hold only `loc` and `msg`; 500 logs the stack through the Redactor
    - Pydantic `ErrorEnvelope` model and the full error-code table
    - _Requirements: 3.4, 3.5, 3.6, 11.2, 11.3, 11.4, 11.9, 11.10, 11.11_

  - [ ]\* 7.2 Write property test for correlation ID handling
    - **Property 23: Correlation ID selection and propagation**
    - **Validates: Requirements 11.2, 11.3, 11.4**

  - [ ]\* 7.3 Write property test for error envelopes
    - **Property 28: Every error response is an Error_Envelope**
    - **Validates: Requirements 11.9, 11.10, 11.11**

  - [ ]\* 7.4 Write property test for authentication failure responses
    - **Property 5: Authentication failure responses reveal nothing**
    - **Validates: Requirements 3.4, 3.7**

  - [x]\* 7.5 Write startup-guard and logging tests
    - Invalid settings exit before binding a port with one record per variable; `production` plus `local_test` exits non-zero and opens no listening socket; canary secrets in headers, bodies, exceptions and settings never appear in captured logs
    - _Requirements: 2.4, 4.2, 4.5, 11.7_

- [x] 8. Request context, permissions and repositories
  - [x] 8.1 Implement permissions and tenant resolution
    - `Role`, `Permission`, `PERMISSION_MATRIX` with `MATRIX_VERSION` in one module; pure `resolve_tenant(memberships, selector)` raising `TenantNotPermitted`, `TenantSelectionRequired`, `NoMembership`
    - Unit test asserting every Role-permission pair
    - _Requirements: 3.5, 5.2, 5.4, 5.5, 5.6, 5.7, 5.10, 5.11_

  - [ ]\* 8.2 Write property test for tenant resolution
    - **Property 7: Tenant resolution**
    - **Validates: Requirements 3.5, 5.4, 5.5, 5.6, 5.7**

  - [ ]\* 8.3 Write property test for the permission matrix
    - **Property 9: Permission matrix**
    - **Validates: Requirements 5.10, 5.11**

  - [x] 8.4 Implement request-context dependencies and `/me`
    - `get_request_context` composing authenticate, membership load through `platform.memberships_for_subject(issuer, subject)` with only the validated Identity, `resolve_tenant`, app resolution against installations (404 `not_found` if not installed), correlation ID
    - `reject_client_tenant_id` scanning body and query for differing `tenant_id` (422 `client_tenant_id_rejected`); `require(permission)`; global `require_auth` on every `/api/v1` router except health
    - `GET /api/v1/me` returning `issuer`, `subject`, `tenant_id`, `tenant_name`, `role`, `apps`
    - _Requirements: 3.1, 3.5, 5.3, 5.8, 5.9, 8.14, 9.9, 18.5_

  - [ ]\* 8.5 Write property test for client-supplied identifiers
    - **Property 8: Client-supplied identifiers never influence context**
    - **Validates: Requirements 5.8, 5.9, 9.9**

  - [x] 8.6 Implement `TenantRepository` and `AuditService`
    - Generic repository scoping every SELECT, UPDATE, DELETE and setting `tenant_id` on INSERT; `TenantMismatchError` before execution; `limit` default 50, maximum 200; a missing and a cross-tenant row both return `None` and map to identical 404
    - Concrete repositories for membership, app installation and audit; `AuditService.record` in the same transaction as the change (rollback if the audit insert fails); test-only `UnscopedRepository` double
    - Route modules must not import sessions or engines
    - _Requirements: 5.12, 6.1, 6.2, 6.3, 6.4, 6.7_

  - [ ]\* 8.7 Write property test for repository scoping
    - **Property 10: Repository statements are tenant-scoped**
    - **Validates: Requirements 6.1**

  - [ ]\* 8.8 Write property test for tenant mismatch
    - **Property 11: Tenant mismatch is rejected before execution**
    - **Validates: Requirements 6.4**

  - [x] 8.9 Add the route-import lint and the tenant-table negative test registry
    - AST lint failing when a module under `services/api/routes/` imports a SQLAlchemy session or engine
    - Registry test enumerating every table with `tenant_id` and failing, naming the table, when it lacks a cross-tenant negative test
    - Per-entity negative tests: Tenant A row, Tenant B-only member, read, update, delete return 404, list returns zero A rows, A row unchanged
    - _Requirements: 6.2, 6.5, 6.6_

  - [ ]\* 8.10 Write property test for cross-tenant indistinguishability
    - **Property 12: Cross-tenant access is indistinguishable from absence**
    - **Validates: Requirements 6.3, 6.5, 6.7**

  - [ ]\* 8.11 Write property test for pagination bounds
    - **Property 13: Pagination bounds**
    - **Validates: Requirements 6.7**

  - [ ]\* 8.12 Write property test for RLS without repository help
    - **Property 14: Row Level Security isolates tenants without repository help**
    - **Validates: Requirements 7.1, 7.8, 7.9**

  - [x]\* 8.13 Write integration tests for `/me`, tenant selection and audit rows
    - `/me` shape (including `issuer` equal to `zogo-local` for seeded subjects), 400, 403 `no_membership`, 403 `tenant_not_permitted`, interleaved Tenant A and B requests on one reused connection, audit rows for membership and installation changes with actor, tenant, action, target, timestamp and correlation ID
    - _Requirements: 5.3, 5.4, 5.5, 5.6, 5.7, 5.12, 7.7_

- [x] 9. Checkpoint - identity, context and isolation
  - Ensure all tests pass, ask the user if questions arise.

- [x] 10. App manifest registry
  - [x] 10.1 Implement the manifest schema, allowlist and registry
    - `AppManifest` (`extra="forbid"`, `app_id` pattern, `storage_prefix == f"{app_id}/"`), `SUPPORTED_MANIFEST_VERSIONS`, forbidden-key walk, `AppDefinition` carrying the app's own module mapping (its Module*Allowlist) and its `env_template` path, an optional `tools` manifest field whose entries match `^[a-zA-Z0-9*-]{1,64}$`with no dot (underscore tool names, as in mission-engine Requirement 10),`AppRegistry.register/get/load_directory`, `ManifestError`codes`invalid_manifest`, `unsupported_manifest_version`, `unknown_module`, `duplicate_app_id`
    - `platform_core/registry/loader.py` with `ALLOWED_ENTRY_POINT_GROUPS = frozenset({"zogo.apps"})` and `load_apps(registry, groups=...)`, the only place that calls `importlib.metadata.entry_points` and `EntryPoint.load()`; installed distribution metadata only; no import of a module named by a manifest or request value
    - No `eval`, `exec`, `importlib.import_module` or `__import__` anywhere in the registry package, and no `entry_points` call outside `loader.py`
    - _Requirements: 8.1, 8.2, 8.3, 8.4, 8.5, 8.6, 8.7, 8.8, 8.9, 8.17, 8.18, 8.19, 8.21, 8.22, 8.23_

  - [x] 10.2 Add manifests, startup loading and app routes
    - `domains/cloud/manifest.yaml`, `domains/home/manifest.yaml`; `cloud` and `home` each declare a `zogo.apps` entry point in their own `domains/<app>/pyproject.toml` and name their `env.example`; keep the Composition_Root `services/api/app_modules.py` as a transitional mechanism for unmigrated apps only (it supplies none in the reference set, documented as such); load at startup through `load_apps`, exiting non-zero with the distribution, entry point or file path and errors on any failure
    - At startup validate the per-app variables of every discovered app and exit non-zero naming any missing variable without its value
    - `GET /api/v1/apps` returning only apps both registered and installed for the context tenant
    - `POST /api/v1/apps/registrations` (permission `app.install`, 201, 409, 422) mounted only when `ZOGO_ENV` is `local` or `test`; not mounted in `staging` and `production`, so it returns 404 `not_found` and registers nothing
    - Record the loader result for the readiness `apps` check (consumed by task 13.1)
    - _Requirements: 8.10, 8.12, 8.13, 8.14, 8.15, 8.16, 8.20, 8.23, 9.11_

  - [ ]\* 10.3 Write property test for manifest round trip
    - **Property 17: Manifest round trip**
    - **Validates: Requirements 8.3, 8.11**

  - [ ]\* 10.4 Write property test for manifest rejection
    - **Property 18: Manifest validation rejects malformed manifests**
    - **Validates: Requirements 8.1, 8.2, 8.4, 8.5, 8.6, 8.9**

  - [ ]\* 10.5 Write property test for duplicate registration
    - **Property 19: Duplicate registration is rejected**
    - **Validates: Requirements 8.7**

  - [ ]\* 10.6 Write property test for app listing
    - **Property 20: App listing reflects installations only**
    - **Validates: Requirements 8.13, 8.14**

  - [x]\* 10.7 Write registry example tests
    - AST test for banned calls and for `entry_points` outside `loader.py`; `reference_third` fixture distribution under `tests/fixtures/reference_third/` (own `pyproject.toml` with a `zogo.apps` entry point and its own `env.example`, installed as a development dependency) registers with zero changed files under `packages/`, `services/api/`, `domains/` and the root `.env.example`, and the per-app settings-completeness test passes for it; a manifest `tools` entry containing a dot or other disallowed character is rejected with `invalid_manifest`; an entry point in a non-allowlisted group is never loaded; a broken entry point exits non-zero; invalid manifest at startup exits non-zero; registration endpoint returns 201, 409 and 422 in `local` and `test`, and 404 `not_found` with nothing registered in `staging` and `production`
    - _Requirements: 8.4, 8.7, 8.8, 8.10, 8.12, 8.15, 8.16, 8.17, 8.18, 8.21_

- [x] 11. Storage adapter
  - [x] 11.1 Implement `StorageAdapter`, key validation and adapters
    - Protocol with `put`, `get`, `delete`, `signed_url`; `validate_relative_key` and `build_key` from the Request_Context; `PutResult` with SHA-256; `signed_url` accepts integers 1 to 900 only
    - `InMemoryStorageAdapter` and `S3StorageAdapter` (boto3, per-app credentials `ZOGO_STORAGE_ACCESS_KEY_{APP_ID_UPPER}` and `ZOGO_STORAGE_SECRET_KEY_{APP_ID_UPPER}` chosen by `ctx.app_id` through `app_setting_names`, no provider-specific package); provider failures map to `StorageUnavailable`
    - _Requirements: 9.6, 9.10, 13.1, 13.2, 13.3, 13.4, 13.6, 13.10, 13.11_

  - [x] 11.2 Add storage service rules and the test-only router
    - Size cap from `ZOGO_STORAGE_MAX_OBJECT_BYTES` before any write (413 `payload_too_large`); error mapping for `invalid_storage_key` (422) and `storage_unavailable` (503, no endpoint in body); absent key yields 404 `not_found`
    - `/api/v1/_test/storage` mounted only in `local` and `test`
    - _Requirements: 13.5, 13.8, 13.10, 13.3_

  - [x]\* 11.3 Write property test for key construction
    - **Property 29: Storage key construction and validation**
    - **Validates: Requirements 13.2, 13.3**

  - [x]\* 11.4 Write property test for storage round trip
    - **Property 30: Storage round trip and checksum**
    - **Validates: Requirements 13.6, 13.9**

  - [ ]\* 11.5 Write property test for signed URL bounds
    - **Property 31: Signed URL expiry bounds**
    - **Validates: Requirements 13.4**

  - [ ]\* 11.6 Write property test for storage tenant isolation
    - **Property 32: Storage tenant isolation**
    - **Validates: Requirements 13.8**

  - [ ]\* 11.7 Write the shared storage contract suite
    - One suite against the fake, and against a real endpoint when `ZOGO_STORAGE_CONTRACT_ENDPOINT` is set; 413 with no object written; 503 without endpoint disclosure
    - _Requirements: 13.5, 13.7, 13.10_

- [x] 12. Checkpoint - registry and storage
  - Ensure all tests pass, ask the user if questions arise.

- [x] 13. Health and readiness
  - [x] 13.1 Implement `/health`, `/ready` and OpenAPI gating
    - `/health` returns `{"status": "ok"}` with no database call; `/ready` runs `SELECT 1` with a 2 second timeout and compares the Alembic revision with head; bodies contain only `status` and `checks` (`database`, `migrations`, `apps`) with `ok` or `fail`; `apps` is `ok` only when the loader loaded every discovered App_Definition
    - Disable `/api/v1/openapi.json` in `production`
    - _Requirements: 10.1, 10.2, 10.3, 10.4, 10.5, 10.8, 10.9_

  - [ ]\* 13.2 Write property test for health disclosure
    - **Property 21: Health and readiness never disclose secrets or extra keys**
    - **Validates: Requirements 10.5, 10.6**

  - [ ]\* 13.3 Write property test for route authentication
    - **Property 22: Every protected route requires authentication**
    - **Validates: Requirements 10.7**

  - [ ]\* 13.4 Write health example tests
    - p95 latency at or below 200 ms over 100 local requests, 503 on forced database failure and on stale migration head, `/api/v1/openapi.json` 404 in `production` and served in `local` and `test`
    - _Requirements: 10.1, 10.3, 10.4, 10.8_

- [x] 14. OpenTelemetry hooks
  - [x] 14.1 Implement tracing in `packages/observability` and the API
    - `start_span` helper with `zogo.correlation_id`, `zogo.tenant_id`, `zogo.app_id`; `OtelMiddleware` with one server span per request; `configure_tracing` installs the OTLP exporter only when `OTEL_EXPORTER_OTLP_ENDPOINT` is set; export failures logged at most once per 60 seconds naming the failure class only; attribute values pass the Redactor rules
    - No Grafana-specific import anywhere in `services/api/` or `packages/`
    - _Requirements: 12.1, 12.2, 12.3, 12.4, 12.5, 12.7_

  - [ ]\* 14.2 Write property test for span attributes
    - **Property 26: Span attributes are not altered by or matched against redaction rules**
    - **Validates: Requirements 12.6**

  - [ ]\* 14.3 Write tracing example tests
    - In-memory exporter asserts required attributes; zero outbound connections without an endpoint; unreachable endpoint leaves status codes unchanged; import check for Grafana packages
    - _Requirements: 12.2, 12.4, 12.5, 12.7_

- [x] 15. Worker readiness hook
  - [x] 15.1 Implement the `workers/mission-worker` entrypoint
    - Load settings, load App_Definitions through the same `load_apps` as the API, connect as the application role, apply the tenant setting per unit of work through `tenant_transaction`, exit non-zero on invalid configuration; no queue or lease table in this spec
    - _Requirements: 8.17, 16.1, 16.2, 16.3_

  - [x]\* 15.2 Write worker entrypoint tests
    - Non-zero exit on invalid settings including `lease <= 2 * poll` and on app-loading failure; per-unit-of-work tenant setting applied and discarded
    - _Requirements: 16.2, 16.3_

- [x] 16. Frontend contracts and shells
  - [x] 16.1 Implement `packages/contracts`
    - Zod schemas and inferred TypeScript types for `ErrorEnvelope` and `MeResponse` (with `issuer` and `subject`), imported by both apps
    - _Requirements: 17.9, 5.3, 11.10_

  - [ ]\* 16.2 Write property test for contract schemas
    - **Property 36: Contract schema round trip**
    - **Validates: Requirements 17.9, 11.10, 5.3**

  - [x] 16.3 Implement the shared shell in `packages/ui`
    - `<Shell>` with `useMe()` (TanStack Query, `X-Zogo-Tenant` header only, no `tenant_id` or `app_id` in bodies); loading (`role="status"`, text `Loading`), success, 401 sign-in prompt, 403 or 5xx `role="alert"` with `error.message` and `error.correlation_id`, and empty apps message `No apps are installed for this tenant`
    - `AuthProvider` interface with a local-test implementation and an OIDC redirect placeholder; identity comparison uses the pair (`issuer`, `subject`) from `/me`; `nav`, `main`, native `button` and `a`, visible `:focus-visible`
    - _Requirements: 17.1, 17.2, 17.3, 17.4, 17.5, 17.6, 17.7, 17.10_

  - [x] 16.4 Wire `apps/cloud-web` and `apps/home-web`
    - Each app has its own Vite config, `.env.example`, build command and deploy configuration; each builds with the other's directory absent
    - _Requirements: 9.8, 17.1, 17.9_

  - [x] 16.5 Write Vitest component tests
    - Loading, success, 401, 403, 5xx, empty apps, request bodies free of `tenant_id` and `app_id`, tenant selection only through the header, and two identities with the same `subject` but different `issuer` compared as different
    - _Requirements: 17.1, 17.2, 17.3, 17.4, 17.5, 17.7, 17.10_

  - [x] 16.6 Write Playwright and accessibility tests
    - Keyboard-only traversal, visible focus, landmarks, axe scan with zero serious or critical violations; build of each frontend with the other absent
    - _Requirements: 9.8, 17.6_

- [x] 17. CI and scanning
  - [x] 17.1 Implement `scripts/check_vuln_allowlist.py` and the allowlist file
    - Filter high and critical findings through `docs/security/vulnerability-allowlist.md`; entries need advisory ID, package, justification, owner, entry date and expiry; an entry past expiry, or with expiry more than 90 days after its entry date, is treated as absent
    - _Requirements: 15.3, 15.4_

  - [x] 17.2 Write property test for allowlist expiry
    - **Property 35: Vulnerability allowlist expiry**
    - **Validates: Requirements 15.3, 15.4**

  - [x] 17.3 Add CI workflows
    - `fresh-clone-setup` on Windows and Linux; `quality` (ruff, `mypy --strict`, `tsc --noEmit`, ESLint, pytest unit, contract and integration, Vitest, Playwright); `scan` (pip-audit on `uv.lock`, `pnpm audit`, secret scan of PR diff and working tree, frontend bundle scan, allowlist filter, artifact retention of at least 30 days)
    - PostgreSQL installed on the runner; no Docker service containers or Docker-based actions
    - _Requirements: 1.6, 15.1, 15.2, 15.3, 15.5, 15.8, 15.9, 15.10, 17.8_

  - [x] 17.4 Add the secret-scanner configuration and pre-commit
    - Shared scanner rules for CI, pre-commit and the bundle scan; `.pre-commit-config.yaml` runnable with `uv run pre-commit run --all-files`
    - _Requirements: 2.2, 15.5, 15.6_

  - [x] 17.5 Write scanner and workflow tests
    - Synthetic credential written to a temporary file is reported; `.env.example` yields zero findings; workflow files contain no Docker service containers
    - _Requirements: 2.2, 15.7, 15.9_

- [x] 18. Documentation and compatibility
  - [x] 18.1 Record tested versions in `docs/compatibility.md`
    - Python, Node.js, pnpm, uv, PostgreSQL, FastAPI, Pydantic, SQLAlchemy, Alembic and Strands Agents SDK, after compatibility testing; commit `uv.lock` and `pnpm-lock.yaml`; re-run `validate_workspace.py`
    - _Requirements: 1.8, 1.9, 1.10_

  - [x] 18.2 Write the local setup and deployment documentation
    - Root `README.md` "Local setup" with ordered commands (Windows and Linux copy commands); `docs/DEPLOYMENT.md` stating `ZOGO_AUTH_MODE=oidc` in `staging` and `production`, the transitional status of the Composition_Root `services/api/app_modules.py` (used by no app in the reference set, kept for unmigrated apps), how an app declares a `zogo.apps` entry point and ships its own `env.example`, the per-app setting naming convention, prefix-scoped storage credential policy, and worker tenant context from the persisted work row; provider quotas left unverified per `docs/hosting-matrix.md`
    - _Requirements: 1.1, 1.2, 4.4, 8.20, 8.23, 9.7, 9.10, 16.4_

- [-] 19. Final checkpoint - full suite and evidence
  - Ensure all tests pass, ask the user if questions arise.

## Notes

- Tasks marked with `*` are optional tests and can be skipped for a faster MVP; each correctness property from `design.md` has its own optional sub-task.
- Each task cites requirement numbers for traceability. Property sub-tasks cite the property number and the clauses it validates.
- Nothing here is complete. A task is marked complete only with executed test output.
- Database-backed tests need `ZOGO_TEST_DATABASE_URL`; they fail loudly when it is unset.
- Waves keep tasks that touch the same schema, shared interfaces or package boundaries in separate waves. Within a wave, tasks write to different files and only read shared definitions created in earlier waves. Parent tasks are omitted from the graph.

## Task Dependency Graph

```json
{
  "waves": [
    { "id": 0, "tasks": ["1.1"] },
    { "id": 1, "tasks": ["1.2"] },
    { "id": 2, "tasks": ["2.1", "2.5"] },
    { "id": 3, "tasks": ["2.2", "2.3", "2.4", "2.6", "2.7", "2.8", "2.9"] },
    { "id": 4, "tasks": ["3"] },
    { "id": 5, "tasks": ["4.1"] },
    { "id": 6, "tasks": ["4.2"] },
    { "id": 7, "tasks": ["4.3"] },
    { "id": 8, "tasks": ["4.4", "4.5", "4.6", "4.7", "4.8", "4.9", "4.10"] },
    { "id": 9, "tasks": ["5"] },
    { "id": 10, "tasks": ["6.1"] },
    { "id": 11, "tasks": ["6.2", "6.3"] },
    { "id": 12, "tasks": ["6.4", "6.5", "6.6", "6.7", "6.8"] },
    { "id": 13, "tasks": ["7.1"] },
    { "id": 14, "tasks": ["7.2", "7.3", "7.4", "7.5"] },
    { "id": 15, "tasks": ["8.1"] },
    { "id": 16, "tasks": ["8.2", "8.3"] },
    { "id": 17, "tasks": ["8.4"] },
    { "id": 18, "tasks": ["8.5", "8.6"] },
    { "id": 19, "tasks": ["8.7", "8.8", "8.9"] },
    { "id": 20, "tasks": ["8.10", "8.11", "8.12", "8.13"] },
    { "id": 21, "tasks": ["9"] },
    { "id": 22, "tasks": ["10.1"] },
    { "id": 23, "tasks": ["10.2"] },
    { "id": 24, "tasks": ["10.3", "10.4", "10.5", "10.6", "10.7"] },
    { "id": 25, "tasks": ["11.1"] },
    { "id": 26, "tasks": ["11.2"] },
    { "id": 27, "tasks": ["11.3", "11.4", "11.5", "11.6", "11.7"] },
    { "id": 28, "tasks": ["12"] },
    { "id": 29, "tasks": ["13.1"] },
    { "id": 30, "tasks": ["13.2", "13.3", "13.4"] },
    { "id": 31, "tasks": ["14.1"] },
    { "id": 32, "tasks": ["14.2", "14.3"] },
    { "id": 33, "tasks": ["15.1"] },
    { "id": 34, "tasks": ["15.2"] },
    { "id": 35, "tasks": ["16.1"] },
    { "id": 36, "tasks": ["16.2", "16.3"] },
    { "id": 37, "tasks": ["16.4"] },
    { "id": 38, "tasks": ["16.5", "16.6"] },
    { "id": 39, "tasks": ["17.1", "17.4"] },
    { "id": 40, "tasks": ["17.2", "17.3"] },
    { "id": 41, "tasks": ["17.5"] },
    { "id": 42, "tasks": ["18.1"] },
    { "id": 43, "tasks": ["18.2"] },
    { "id": 44, "tasks": ["19"] },
    { "id": 45, "tasks": ["20.1", "21.1"] },
    { "id": 46, "tasks": ["20.3", "20.5", "20.8", "20.9", "20.10", "21.2"] },
    { "id": 47, "tasks": ["20.11", "20.12", "21.3", "21.4"] },
    {
      "id": 48,
      "tasks": ["20.2", "20.4", "20.13", "21.5", "22.1", "22.2", "22.3"]
    },
    { "id": 49, "tasks": ["20.6", "20.7", "20.14", "22.4", "23.1", "23.5"] },
    { "id": 50, "tasks": ["22.5", "22.6", "23.2", "23.4"] },
    { "id": 51, "tasks": ["23.3"] },
    { "id": 52, "tasks": ["23.6", "24.1"] },
    { "id": 53, "tasks": ["24.2"] },
    { "id": 54, "tasks": ["24.3"] },
    { "id": 55, "tasks": ["24.4"] },
    { "id": 56, "tasks": ["24.5"] },
    { "id": 57, "tasks": ["24.6"] },
    { "id": 58, "tasks": ["25.1", "25.4", "26.1"] },
    { "id": 59, "tasks": ["25.2", "25.3", "26.2"] },
    { "id": 60, "tasks": ["27"] },
    { "id": 61, "tasks": ["28.1"] },
    { "id": 62, "tasks": ["28.2", "28.3"] },
    { "id": 63, "tasks": ["28.4"] }
  ]
}
```

---

## Amendment A tasks: built-in authentication, onboarding and Tailwind UI

These sections implement Requirements 19 to 28 and Amendment A of `design.md`. Tasks 1 to 19 are unchanged in intent (the text of 6.2 and 11.1 only drops a vendor-specific remark). Nothing below is complete; a task is marked complete only with executed test output. Tasks marked `*` are optional tests. Task 28 is blocked on the owner. Constraints for every task: no `.env` reading, no Docker, no secrets in the repository, no identity-vendor package, versions pinned only after the compatibility tests of tasks 20.8 (argon2-cffi) and 21.1 (Tailwind and fonts).

Owner decision: ZOGO ships its own authentication stored in its own PostgreSQL database. Historical note: an earlier draft of this amendment used Supabase Auth and was replaced. Migration order: the auth revision (task 20.3) follows the current single head `cloud_security_0003`, and the onboarding revision (task 20.12) follows it.

- [ ] 20. API: built-in authentication, onboarding, invitations, limits
  - [ ] 20.1 Add built-in auth settings and startup validation
    - Settings listed in `design.md` A3 (`ZOGO_AUTH_MODE` with `builtin`, issuer, audience, signing key path or PEM, retired keys path, `ZOGO_AUTH_DATABASE_URL`, lifetimes, password and lockout settings, cookie SameSite, mail and SMTP settings, seed passwords, `ZOGO_CORS_ALLOWED_ORIGINS`, onboarding settings, `ZOGO_RATE_LIMIT_*`, `ZOGO_TRUSTED_PROXY_COUNT`) with defaults, floors and mode-dependent requirements; fail at startup naming the variable without its value; `ZOGO_AUTH_ISSUER` never `zogo-local`; `log` Mail_Sender and `local_test` refused in `staging` and `production`; entries in the root `.env.example` (placeholders only, `ZOGO_AUTH_MODE=builtin`); extend the settings-completeness test; update `ZOGO_DB_PASSWORD_AUTH` handling in `migrations/env.py`
    - _Requirements: 4.4, 20.5, 20.7, 20.15, 22.1, 22.2, 22.3, 22.5, 22.6_

  - [ ]\* 20.2 Write token and credential negative tests
    - Wrong password, unverified email, unknown email, disabled account, locked account with correct credentials, expired and reused Refresh_Token (reuse revokes the session), used, expired and unknown Email_Token, tampered payload and signature, expired Access_Token, future `nbf`, wrong issuer, wrong audience, `alg` none, HS256 with the public key as secret, unknown and missing `kid`, missing `sub`, `iss=zogo-local` in `builtin` mode, missing `X-Zogo-CSRF` and non-allowlisted `Origin` (403 `csrf_failed`); each failure yields the identical body shape; valid token with no Membership returns 403 `no_membership`; cross-tenant 404 and `tenant_not_permitted`; local key set and a local JWKS server for the external `oidc` path
    - _Requirements: 20.18, 20.19_

  - [ ] 20.3 Create the built-in auth migration
    - New Alembic revision at the single head (after `cloud_security_0003`): `platform.user_account`, `auth_session`, `auth_refresh_token`, `auth_email_verification`, `auth_password_reset`, `auth_failed_attempt`, `auth_event` (append-only), CHECK constraints, hash-only token columns, no `tenant_id`; login role `zogo_auth` (`NOSUPERUSER NOBYPASSRLS NOCREATEDB NOCREATEROLE NOINHERIT`, password read from `ZOGO_DB_PASSWORD_AUTH`, never in the file) with DML only on these tables; `REVOKE ALL FROM PUBLIC`; no privilege for `zogo_platform`, `zogo_app_cloud`, `zogo_app_home`, `zogo_identity_lookup`; exemption list entry in the registry test of R6.6 plus a test that these tables hold no `tenant_id`
    - Migration reversible, idempotent on a second `upgrade head`, single `alembic heads`
    - _Requirements: 20.1, 20.2, 14.1, 14.2, 14.3, 14.4, 14.5, 6.6_

  - [ ] 20.4 Implement onboarding service and endpoints
    - `get_identity` dependency (validated Identity, no Request_Context); `GET /onboarding`, `POST /onboarding/workspaces` (name validation, `Idempotency-Key`, owned-tenant limit, optional app install per allow-list), `POST /onboarding/invitations/accept`, `POST /invitations`, `DELETE /invitations/{id}`; service and repository modules, no SQLAlchemy in routes; one `invalid_invitation` response; audit events without code or email; route-enumeration test that only the three onboarding routes use `get_identity`; contracts updated in task 23.5
    - _Requirements: 21.1, 21.2, 21.3, 21.4, 21.5, 21.6, 21.7, 21.8, 21.10, 21.11, 5.9_

  - [ ] 20.5 Implement rate limiting, trusted-proxy address and CORS
    - `platform_core.ratelimit` sliding window with injected clock; 429 `rate_limited` with `Retry-After`; failed-auth limiter per client address, auth-email limiter per address and per email hash, onboarding limiter per Identity_Key, stricter invitation-accept limiter; client address from `ZOGO_TRUSTED_PROXY_COUNT` hops only; exact-origin CORS with `Access-Control-Allow-Credentials: true` for allowlisted origins only and the header list of `design.md` A5; startup refusal of empty or non-https origins in `staging` and `production`; document the single-instance limit (and that lockout is database-backed) in `docs/DEPLOYMENT.md`
    - _Requirements: 22.1, 22.3, 22.4, 22.5_

  - [ ]\* 20.6 Write onboarding integration and privilege tests
    - Cases of Requirement 21.12 including parallel create with one key, parallel accept, expired, revoked, used, email-mismatch, owner-role invitation refused, `member` and `viewer` forbidden, client `tenant_id` rejected, new Tenant invisible to Tenant B under RLS; SQLSTATE `42501` privilege tests for the acceptor function and role; extend the canary log test with token, refresh token, code, password and email
    - _Requirements: 21.9, 21.12, 22.11, 28.1_

  - [ ]\* 20.7 Write property tests 40 to 43 and 46 to 48
    - **Property 40: Invalid tokens never authenticate (built-in shape)**
    - **Property 41: Identity is the pair (issuer, sub)**
    - **Property 42: Workspace creation is idempotent**
    - **Property 43: Invitation single use**
    - **Property 46: Refresh tokens are single use**
    - **Property 47: Password hashes verify and migrate**
    - **Property 48: Generic failure**
    - **Validates: Requirements 20.3, 20.4, 20.5, 20.6, 20.8, 20.12, 20.16, 20.18, 21.3, 21.4, 21.8, 21.10**

  - [ ] 20.8 Implement password policy and hashing
    - `platform_core.auth.password`: NFKC normalisation, length 12 to 128, no composition rules, rejection of the account email, optional offline breached list (SHA-1 hex lines, binary search, startup failure when the configured file is missing); argon2id through `argon2-cffi` (memory 19456 KiB, time cost 2, parallelism 1 as floors, 16-byte salt, 32-byte output) with `check_needs_rehash`; `hashlib.scrypt` fallback (N=2^17, r=8, p=1, explicit `maxmem`) selected by `ZOGO_AUTH_PASSWORD_HASHER`; verification dispatches on the stored prefix; dummy verification for unknown emails; first run the argon2-cffi compatibility test on the repository's Python on Windows and Linux (wheel availability, hash and verify, parameter read-back), record version and result in `docs/compatibility.md`, and only then pin it; if no wheel exists for a supported platform, document that the scrypt fallback is required there
    - Unit tests for each rule, parameter read-back, floor enforcement, cross-algorithm verification and rehash
    - _Requirements: 20.3, 20.4, 1.9, 1.10_

  - [ ] 20.9 Implement the token service, key set and JWKS endpoint
    - `platform_core.auth.tokens`: ES256 signing from `ZOGO_AUTH_SIGNING_KEY_PATH` or `ZOGO_AUTH_SIGNING_KEY_PEM`, thumbprint `kid`, claims of Requirement 20.5, TTL bounds; `LocalKeySet` with retired public keys; `build_auth_adapter` returns the existing `OIDCAdapter` with the local key source in `builtin` mode (algorithm allowlist `ES256`, no HTTP); `GET /api/v1/auth/jwks`; `scripts/generate_auth_key.py` writing a key pair to a git-ignored path; the private key never appears in logs, responses or errors; route-enumeration test updated with the explicit exemption list of Requirement 10.7
    - _Requirements: 20.5, 20.6, 20.7, 20.16, 3.2, 3.3, 10.7_

  - [ ] 20.10 Implement the Mail_Sender
    - `MailSender` Protocol; `LogOutboxMailSender` (git-ignored `build/dev/mail-outbox.log` or console, refused in `staging` and `production`); `SmtpMailSender` on `smtplib` with STARTTLS or TLS and `SecretStr` password; message builders for verification, reset and the no-link notice; link base from the matching request `Origin` or `ZOGO_AUTH_DEFAULT_LINK_BASE_URL`; delivery failures logged by exception class only; tests against a fake local SMTP server; add `build/` to `.gitignore` and a test with `git check-ignore`
    - _Requirements: 20.15, 22.11, 23.7_

  - [ ] 20.11 Implement the auth service and routes
    - `platform_core.auth.service` and thin routes under `/api/v1/auth/` for sign-up (generic 202), verify-email, resend-verification, sign-in (generic 401, lockout 429), refresh (rotation, reuse detection, idle and absolute expiry), sign-out, forgot-password, reset-password (revokes all sessions), change-password (revokes other sessions); progressive lockout in `auth_failed_attempt` per account key (unknown emails included) and per address key; refresh cookie attributes by environment; `Origin` allowlist and `X-Zogo-CSRF` check answering 403 `csrf_failed`; `auth_event` rows without secrets; background mail sending; Pydantic request models forbidding extra fields; engine from `ZOGO_AUTH_DATABASE_URL`; no SQLAlchemy in routes
    - _Requirements: 20.8, 20.9, 20.10, 20.11, 20.12, 20.13, 20.14, 20.17, 22.2, 22.6_

  - [ ] 20.12 Create the onboarding migration
    - New Alembic revision after the auth revision (single head): `platform.invitation` (RLS enabled and forced, `tenant_isolation` policy, role CHECK excludes `owner`, expiry CHECK of at most 7 days, hash columns only), `platform.workspace_creation` (idempotency), `NOLOGIN` role `zogo_invitation_acceptor`, `SECURITY DEFINER` function `platform.accept_invitation` with fixed `search_path`, `EXECUTE` only to `zogo_platform`; verify and document that workspace creation passes the existing policies, otherwise add a `platform.create_workspace` function with equally narrow grants
    - Migration reversible and idempotent on a second `upgrade head`; no password in the file
    - _Requirements: 21.3, 21.7, 21.8, 21.9, 14.1, 14.2_

  - [ ] 20.13 Extend the seed with real test accounts
    - Account step in `zogo.scripts.seed` only for `local` and `test`: accounts `alice@zogo.test`, `bob@zogo.test`, `carol@zogo.test`, `dave@zogo.test` with fixed UUIDs, verified email and Memberships under `ZOGO_AUTH_ISSUER` matching the existing seed (the `zogo-local` Memberships stay); passwords from `ZOGO_SEED_PASSWORD_<NAME>` or generated (at least 20 characters); credentials written once to git-ignored `build/dev/test-credentials.md` and printed once; rerun changes no password, rewrites no file; refusal in `staging` and `production` before any connection; add secret-scanner rules for `ZOGO_SEED_PASSWORD_*` and `ZOGO_E2E_*` assignments
    - _Requirements: 14.6, 14.7, 14.8, 14.14, 23.5, 23.6, 23.7, 23.8_

  - [ ]\* 20.14 Write auth integration and privilege tests
    - Flows of `design.md` A11 (sign-up through change-password, lockout, expiry with an injected clock, cookie attributes, CSRF), `42501` privilege tests for every other role on every auth table, `auth_event` append-only, seed account tests (idempotent, git-ignored output, refusal in `staging` and `production`), canary log test extended with token, refresh token, Email_Token, password, hash, signing key and email; record executed output in `docs/verification/builtin-auth-review.md`
    - _Requirements: 20.2, 20.17, 20.18, 22.2, 22.6, 22.11, 23.5, 23.6, 28.1_

- [ ] 21. Tailwind, fonts, tokens and CSP
  - [x] 21.1 Run the compatibility test and pin versions
    - Tailwind CSS 4.3.5, `@tailwindcss/vite` 4.3.5 and `@fontsource-variable/inter` 5.3.0 are already installed; this task installs nothing further and is the compatibility verification. In a scratch branch of the workspace, build with them on the repository's Node, pnpm, Vite and Vitest versions; confirm `@import` of a workspace package stylesheet, `@source` paths, `@theme inline` with `[data-app]` overrides, font files emitted with `assetsInlineLimit: 0`, and Vitest with CSS; record exact versions, results and any workaround in `docs/compatibility.md`; only then pin the three versions exactly in `package.json` and refresh `pnpm-lock.yaml` if needed; confirm that no identity-vendor package is present in any `package.json` or in `pnpm-lock.yaml` (the auth client is plain `fetch`); run `scripts/validate_workspace.py`
    - _Requirements: 24.1, 1.9, 1.10_

  - [ ] 21.2 Set up Tailwind in the pnpm workspace
    - Dependencies in `packages/ui`; shared helper `packages/ui/vite/tailwind.ts`; shared stylesheet `packages/ui/src/styles/zogo.css` exported as `@zogo/ui/styles.css`; each app imports it and adds its own `@source`; no `tailwind.config.js`; no CDN
    - _Requirements: 24.1, 24.2, 24.3, 27.2_

  - [ ] 21.3 Map design tokens and fonts
    - `@theme inline` entries referencing `tokens.css`; add `--zogo-text-xs`, `--zogo-space-8`, elevation level 3 and weight tokens; Inter variable (latin) and tabular numerals; keep Material Symbols; extend `tokens.test.ts` to cover every Tailwind theme colour pair, control border and focus ring against AA; verify reduced-motion, reduced-transparency, forced-colors and contrast fallbacks
    - _Requirements: 24.2, 24.3, 24.4, 24.5, 24.6, 24.7, 24.9_

  - [ ] 21.4 Update CSP, headers and build config
    - `securityHeaders.ts`: add `font-src 'self'`, keep `connect-src` to `'self'` and the API origin (no identity-provider origin); `build.assetsInlineLimit: 0`; each `amplify.yml` keeps its API origin placeholder and requires `VITE_ZOGO_AUTH_MODE` equal to `builtin`; script that compares `amplify.yml` CSP with `buildCsp`; update `vitePlugins.test.ts`
    - _Requirements: 22.7, 22.8, 24.9_

  - [ ] 21.5 Update design documentation
    - `docs/design/cloud-ux-rationale.md`: surface rule (glass for chrome, solid for content), Tailwind mapping, new tokens, Auth layout, sections 9 and 10 consistent; keep claims limited to what is built
    - _Requirements: 24.4_

- [ ] 22. Shared component library
  - [ ] 22.1 Build form and action primitives
    - `Button` (variants, sizes, loading), `Field`, `TextInput`, `PasswordInput`, `Select`, `Checkbox`, `Card`, `Badge`, `Callout`, `PageHeader` on Tailwind; strict props; no business logic
    - _Requirements: 25.1, 25.2, 25.3_

  - [ ] 22.2 Build Dialog, Drawer and `useModalSurface`
    - Focus trap, Escape, focus return, `inert` background with `aria-hidden` fallback, scroll lock, accessible name; migrate `Sheet` consumers
    - _Requirements: 25.4_

  - [ ] 22.3 Build ToastRegion, Table and state components
    - Live regions, pause on hover and focus, persistent errors; semantic table with scroll container; Empty, Loading and Error states keeping `role` and `data-region-state` contracts
    - _Requirements: 25.5, 25.6_

  - [ ] 22.4 Build AppHeader, FooterPanel, SideNav, AdaptiveGrid and AuthLayout
    - Keep rail, icon rail and bottom bar behaviour of `cloud-ux-rationale.md` sections 3 and 7; footer panel copy without guarantee wording
    - _Requirements: 25.1, 25.7, 25.8, 26.2_

  - [ ] 22.5 Add the development-only component catalogue
    - `/dev/components` mounted only in development and test builds; absent from production bundles (asserted in task 25.4)
    - _Requirements: 25.9_

  - [ ]\* 22.6 Write component tests
    - Vitest per component (render, keyboard, states, names), axe per catalogue section; property-style tests for Dialog focus wrap
    - _Requirements: 25.9, 28.2_

- [ ] 23. Auth client, session and screens
  - [ ] 23.1 Implement the Auth_Client
    - `packages/ui/src/auth/zogoAuthClient.ts` implementing `CredentialAuth` with `fetch` against `/api/v1/auth/` of the configured API base URL; access token in a private field only, no storage; one silent `restoreSession()` on load; shared refresh promise plus Web Locks API; `credentials` and `X-Zogo-CSRF: 1` on refresh and sign-out; Email_Token removed from the URL with `history.replaceState` before the first request; generic outcomes without a reason field; lint rule limiting calls to `/api/v1/auth/` to this module; remove `OidcRedirectAuthProvider`
    - _Requirements: 19.1, 19.2, 19.3, 19.4, 19.5, 19.6, 19.7, 19.13_

  - [ ] 23.2 Update configuration, guard and session provider
    - `parseZogoEnv` returns the mode (`builtin` or `local-test`) and the API base URL; stop requiring `VITE_ZOGO_OIDC_AUTHORIZE_URL`; build guard fails builds with another mode or an invalid API base URL and `amplify.yml` requires `builtin`; each app's Vite dev server proxies `/api` to the API so local development is same origin; `SessionProvider` selects the provider, runs the one silent restore on load, keeps `safeReturnTo`, routes `no_membership` to onboarding; update each app `.env.example`
    - _Requirements: 19.4, 22.5, 22.9, 22.10_

  - [ ] 23.3 Build the Auth_Screens
    - Sign in, sign up, verify email, forgot password, reset password, change password, onboarding (create or join), signed-out; routes added in `ZogoApp` without altering existing app routes; copy per Requirement 26.10; identical failure outcomes
    - _Requirements: 19.8, 19.9, 19.10, 19.11, 19.12, 26.1 to 26.10_

  - [ ] 23.4 Replace seeded one-click sign-in
    - Delete `seedIdentities.ts` and its uses; the sign-in screen always renders the real email and password form and offers no `local_test` control in any mode; keep `local-test` only as a guarded build mode whose `test:<subject>` token comes from a non-persisted test hook absent from `builtin` builds; tenant picker data from the API only; write `docs/auth/local-test.md` (hook usage for automated tests only)
    - _Requirements: 23.1, 23.2, 23.3, 23.4, 23.9_

  - [ ] 23.5 Extend `packages/contracts`
    - Zod schemas and types for the auth requests and responses (sign-up, verify, sign-in token response, reset, change), onboarding responses, invitation create and accept, and the error codes `rate_limited`, `csrf_failed`, `invalid_token`, `workspace_limit_reached` and `invalid_invitation`
    - _Requirements: 17.9, 20.9, 21.2, 21.3, 21.7, 21.8_

  - [ ]\* 23.6 Write Auth_Client and screen tests, property tests 44 and 45
    - Storage and cookie spies, token removed from the URL before the first request, CSRF header on refresh and sign-out, one silent restore, generic failure equality, refresh sharing and Web Locks use, sign-out clearing; per-screen state, validation and focus tests
    - **Property 44: Failure messages are independent of cause**
    - **Property 45: Tokens are never persisted**
    - **Validates: Requirements 19.2, 19.3, 19.8, 19.9, 19.10, 28.2**

- [ ] 24. Migrate the four applications
  - [ ] 24.1 Migrate the shared `ZogoApp` shell
    - Header, footer, navigation and states on the new components; existing shell tests pass or are updated with a note
    - _Requirements: 27.1, 27.4, 27.6_

  - [ ] 24.2 Migrate `apps/status-desk-web`
    - Same routes and behaviour; tests pass
    - _Requirements: 27.1, 27.2, 27.4, 27.5_

  - [ ] 24.3 Migrate `apps/portal-web`
    - First read its source and list its routes; same routes and behaviour; tests pass
    - _Requirements: 27.1, 27.2, 27.4, 27.5_

  - [ ] 24.4 Migrate `apps/home-web`
    - Keep `SIMULATED` labels, Disclaimer_Text and `simulation-banner`; tests pass
    - _Requirements: 27.1, 27.3, 27.4, 27.5_

  - [ ] 24.5 Migrate `apps/cloud-web`
    - Keep scope strip, sample mode, bento grid and `RemoteView` contracts; tests pass
    - _Requirements: 27.1, 27.3, 27.4, 27.5_

  - [ ] 24.6 Remove replaced CSS
    - Delete or reduce `components.css`, `shell.css`, `styles.css` after each replacement has a test
    - _Requirements: 27.6_

- [ ] 25. Accessibility, visual and bundle verification
  - [ ] 25.1 Write Playwright Auth_Screen suites (`builtin-auth`)
    - Run against the local API in `builtin` mode with the seeded accounts of task 20.13 and the `log` Mail_Sender outbox; keyboard-only paths including sign-up, verification, sign-in, reload with silent refresh, reset, lockout and sign-out; axe at 320, 375, 768 and 1280, reduced-motion and forced-colors emulation, unchanged routes of the four apps; report `not run` when the database or credentials file is absent
    - _Requirements: 26.9, 28.3_

  - [ ] 25.2 Add visual regression checks
    - Screenshots per Auth_Screen and per component page at 375, 768 and 1280; baselines on one pinned runner OS after human review of the images; document tolerance
    - _Requirements: 28.4_

  - [ ] 25.3 Write the manual accessibility checklist
    - `docs/verification/ui-a11y-checklist.md`: keyboard order, 200 percent zoom and 400 percent reflow, screen reader spot check; record who ran it and when
    - _Requirements: 26.9_

  - [ ] 25.4 Add bundle and CSP CI checks
    - On the `builtin` build of all four apps: forbidden seed strings (including `@zogo.test`), no PEM private-key header, none of the secret setting names of Requirement 19.14, no JWT at all, no `url(data:font`, no remote `@import`, no `/dev/components` route, CSP parity with `amplify.yml`; secret scanner rules for `ZOGO_E2E_*` and `ZOGO_SEED_PASSWORD_*` assignments (rules created in task 20.13, asserted here)
    - _Requirements: 19.14, 22.7, 22.8, 23.3, 23.6, 28.5_

- [ ] 26. Documentation
  - [ ] 26.1 Write auth documentation
    - `docs/auth/builtin-auth.md` (settings, signing-key generation and rotation, mail sender setup, topologies, cookie and CSRF behaviour, ASVS Level 2 mapping with its gap list, owner checklist of the production items in `design.md` A6, all marked to verify), `docs/auth/test-credentials.md` (variable names, account roles, where the generated file lives, rotation steps, no values), update `docs/DEPLOYMENT.md` (auth mode, topology, limiter scope), `docs/compatibility.md`, the root and app `.env.example` files
    - _Requirements: 19.15, 22.4, 22.5, 22.6, 22.13, 23.7_

  - [ ] 26.2 Update the verification record
    - `docs/verification/builtin-auth-review.md` with executed commands and results only; mark findings F4, F5 and F6 of `ui-auth-security-review.md` closed with the evidence reference
    - _Requirements: 28.1_

- [ ] 27. Checkpoint - Amendment A without the production-only items
  - Run Python unit, contract and integration tests (with `ZOGO_TEST_DATABASE_URL`), `mypy --strict`, `tsc --noEmit`, ESLint, Vitest, Playwright (`builtin-auth` against the local API and the `log` outbox), bundle checks; record results; ask the user if questions arise.

- [ ] 28. Production authentication verification (BLOCKED on the owner)
  - Blocked until the owner has chosen the production SMTP provider and sender domain, supplied the SMTP credentials and the production signing key through the host secret store, fixed the exact web and API origins, and deployed the same-site topology of Requirement 22.5. Do not start, and do not mark complete, before then. Nothing here needs an identity vendor.
  - [ ] 28.1 Confirm production configuration facts
    - Start the API with a `staging` configuration (`builtin`, `smtp`, Secure cookies, https origins) and confirm startup validation passes; fetch `/api/v1/auth/jwks` and confirm the `kid` and algorithm of a real access token (decode without logging it); record non-secret facts (issuer string, audience, algorithm, token lifetimes) in `docs/auth/builtin-auth.md`
    - _Requirements: 20.5, 20.6, 20.7, 19.15_

  - [ ] 28.2 Run the `builtin-auth` suite with real mail
    - Against a hosted preview: sign-up with a mailbox the owner controls, verification link, sign-in, wrong-password generic message, reset request and completion, sign-out, onboarding create and join, cross-tenant check with two accounts; report `not run` items honestly
    - _Requirements: 28.3_

  - [ ] 28.3 Verify the hosted topology, cookie, CORS and CSP
    - On a hosted preview of one app: the refresh cookie carries `__Secure-` name, `HttpOnly`, `Secure`, `SameSite=Strict` and `Path=/api/v1/auth`; `refresh` from a non-allowlisted origin and without `X-Zogo-CSRF` returns 403 `csrf_failed`; credentialed CORS answers only for allowlisted origins; the CSP in the response lists only `'self'` and the API origin; verification and reset links return to the allowlisted URLs
    - _Requirements: 22.5, 22.6, 22.7, 19.12_

  - [ ] 28.4 Final evidence
    - Update `docs/verification/builtin-auth-review.md` with live results and any SMTP provider quota or delivery limit observed, marked as observed on the date
    - _Requirements: 28.1, 28.6_
