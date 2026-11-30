# Requirements Document

## Introduction

Platform Foundation is the domain-neutral base that every later ZOGO spec (missions, policy, evidence, agents, Cloud, Home) builds on. It delivers: reproducible local setup without Docker, authentication through an OIDC adapter plus a deterministic local test auth mode, tenant and membership scoping enforced server-side, an application manifest registry, health and readiness endpoints, structured logging with correlation IDs and secret redaction, OpenTelemetry hooks, an object storage adapter, database migrations with a seed script, a minimal frontend shell, and dependency and secret scanning in CI.

This spec contains no mission, agent, policy-engine or domain logic. Where a decision affects later specs (for example the polling worker with leases), the requirement states only the foundation-level obligation.

Mapped acceptance IDs from `docs/ACCEPTANCE-MATRIX.md`:

- Z-001 Fresh clone reproducible without Docker
- Z-002 Authentication and tenant isolation
- Z-003 Two independent applications (data-boundary and storage-boundary portion)
- Z-014 Observability (foundation portion: correlation IDs, redaction, OpenTelemetry hooks)
- Z-015 Security hygiene (scanning portion)
- Z-004 Mission durability (prerequisite only, Requirement 16)

### Approved decisions encoded

- Tenant isolation uses repository-level tenant scoping on every query plus PostgreSQL Row Level Security (RLS) driven by a transaction-local setting applied on the connection that executes the query. Tenant and app context is derived server-side from validated identity and membership, never from a client-supplied ID.
- The application database connection is direct or session-mode pooled. A transaction-mode pooler is supported only because the setting is applied with `SET LOCAL` inside the same transaction as the dependent queries (Requirement 7).
- Cloud and Home share one PostgreSQL database with separate schemas and separate database roles per app, and separate storage prefixes and credentials.
- Identities are keyed by the pair (issuer, subject). Local_Test_Auth uses the fixed issuer `zogo-local`, so a test subject cannot collide with an OIDC subject (Requirements 4 and 5).
- Memberships are read before the tenant is known only through the `zogo_identity_lookup` role and the `platform.memberships_for_subject` SECURITY DEFINER function, which can read nothing else (Requirement 18).
- Applications are discovered from Python entry points in the `zogo.apps` group, declared in each app's own `domains/<app>/pyproject.toml` and read by one generic loader. Per-app setting names follow the convention `ZOGO_<KIND>_{APP_ID_UPPER}` (Requirements 8 and 9). Cloud and Home are migrated to entry points. The transitional composition root (`services/api/app_modules.py`) remains as a mechanism for unmigrated apps only, and no app in the reference set uses it.
- The root `.env.example` lists platform variables and documents the per-app naming convention without enumerating apps. Each app lists its own variables in its own env template, discovered through the `zogo.apps` entry points (Requirement 2).
- `GET /api/v1/me` returns the `issuer` of the Identity as well as the `subject`, because the Identity_Key is the pair (issuer, subject) (Requirement 5).
- Tool names are underscore names under the mission-engine pattern (mission-engine Requirement 10, criteria 10 and 11), and an App_Manifest that lists tools uses them (Requirement 8).
- The registration endpoint `POST /api/v1/apps/registrations` exists only when `ZOGO_ENV` is `local` or `test` (Requirement 8).
- `platform.tenant` has an `is_demo` flag, and one shared tenant-creation function serves the Seed_Script and later demo provisioning (Requirement 14).
- The mission worker (a later spec) is a polling worker with leases. The foundation supplies configuration, entrypoint and database-role support for it only.
- No Docker and no Kubernetes. JavaScript uses pnpm. Python uses uv.
- The Python version is confirmed against the selected Strands Agents release (Strands requires Python 3.10 or later; `DESIGN.md` targets 3.12 or later). Versions are pinned only after compatibility testing and are recorded in `docs/compatibility.md`.

### Documented constraints (not requirements)

- Supabase free projects pause after approximately 7 days of low activity and allow 2 active projects. ZOGO does not rely on Supabase free-tier availability. Supabase is a reference candidate only, and `docs/hosting-matrix.md` lists the items to verify before launch (pause policy, storage, connection limits, backups, quotas, egress, signed URL support).
- Hosting quotas, sleep behaviour and pricing are unverified until checked against current provider terms.

## Glossary

- **ZOGO_Platform**: The foundation software delivered by this spec, comprising the API, shared packages, migrations, scripts and CI configuration.
- **API**: The FastAPI HTTP application in `services/api/`.
- **Auth_Adapter**: The server-side interface that accepts a bearer token string and returns an Identity or an authentication failure.
- **OIDC_Adapter**: The Auth_Adapter implementation that validates OpenID Connect JWT access tokens against a configured issuer and JWKS.
- **Local_Test_Auth**: A deterministic Auth_Adapter implementation that accepts tokens of the form `test:<subject>`, available only when `ZOGO_ENV` is `local` or `test`.
- **Identity**: The validated subject (`sub`) and issuer returned by an Auth_Adapter, without tenant or app information.
- **Identity_Key**: The pair (issuer, subject) that uniquely identifies a person or service across all Auth_Adapters.
- **Local_Issuer**: The fixed issuer string `zogo-local`, used only by Local_Test_Auth.
- **Tenant**: An organisation boundary that owns data.
- **Tenant_Factory**: The single Python function in `platform_core` that inserts a Tenant row, used by the Seed_Script and by later demo provisioning.
- **Membership**: A record linking one Identity_Key to one Tenant with one Role.
- **Identity_Lookup_Role**: The PostgreSQL role `zogo_identity_lookup` (NOLOGIN) that owns the Identity_Lookup_Function.
- **Identity_Lookup_Function**: The SECURITY DEFINER function `platform.memberships_for_subject(p_issuer, p_subject)`.
- **App_Loader**: The generic function `load_apps` in `platform_core.registry.loader` that discovers application definitions from entry points.
- **Entry_Point_Group**: A Python entry point group name. The only group on the loader's allowlist is `zogo.apps`.
- **App_Definition**: The object returned by an app's `zogo.apps` entry point, holding the app's App_Manifest and its module mapping.
- **Composition_Root**: The transitional file `services/api/app_modules.py` that supplies the App_Definitions of apps not yet migrated to entry points. It supplies none for the reference set (`cloud`, `home`), which declare entry points.
- **App_Env_Template**: The file `domains/<app>/env.example` (or a deployment template named by the App_Definition) that lists the environment variables of one app, one purpose-and-required comment per variable.
- **APP_ID_UPPER**: The `app_id` converted to upper case, used in per-app setting names.
- **Role**: One of `owner`, `admin`, `member`, `viewer`.
- **Request_Context**: The server-derived tuple of subject, `tenant_id`, `app_id` (when the route is app-scoped), role and Correlation_ID for one request.
- **Tenant_Owned_Entity**: Any database table having a `tenant_id` column.
- **Repository**: A Python class implementing a repository interface that is the only code path for reading or writing a Tenant_Owned_Entity.
- **RLS**: PostgreSQL Row Level Security.
- **Tenant_Setting**: The PostgreSQL setting `zogo.tenant_id`, applied with `SET LOCAL` inside the transaction that serves the request.
- **App_Manifest**: A YAML or JSON document describing one registered application.
- **App_Registry**: The in-process registry of validated App_Manifests keyed by `app_id`.
- **Manifest_Schema**: The Pydantic model, versioned by `manifest_version`, that defines valid App_Manifest fields.
- **Module_Allowlist**: The mapping of module names to Python objects that one App_Definition provides for its own manifest. The registry resolves manifest module names only against this mapping.
- **App_Schema**: A PostgreSQL schema dedicated to one app (`app_cloud`, `app_home`).
- **App_Role**: A PostgreSQL login role dedicated to one app, with privileges only on its own App_Schema and the Platform_Schema objects it needs.
- **Platform_Schema**: The PostgreSQL schema `platform`, holding tenants, memberships, app installations and audit events.
- **Storage_Adapter**: The interface for S3-compatible object storage operations (put, get, delete, signed URL).
- **Storage_Prefix**: The object key prefix `{app_id}/{tenant_id}/` under which an app's objects for a Tenant are stored.
- **Correlation_ID**: A string identifier carried by one request and written to every log record and response header for that request.
- **Redactor**: The logging component that replaces secret values with the literal `[REDACTED]`.
- **Error_Envelope**: The JSON error body `{"error": {"code": string, "message": string, "correlation_id": string, "details": array}}` with `Content-Type: application/json`.
- **Health_Endpoint**: `GET /api/v1/health`.
- **Readiness_Endpoint**: `GET /api/v1/ready`.
- **Seed_Script**: The command `uv run python -m zogo.scripts.seed`, which inserts deterministic demo data.
- **Scan_Job**: A CI job running dependency vulnerability scanning and secret scanning.
- **Environment_File**: The root `.env.example`, the committed template listing every platform configuration variable and documenting the per-app naming convention.
- **Shell**: The minimal frontend shell rendered by `apps/cloud-web` and `apps/home-web`.

## Requirements

### Requirement 1: Fresh-clone local setup without Docker

**User Story:** As a developer, I want to run ZOGO locally from a fresh clone without Docker, so that I can start contributing without installing container tooling.

Acceptance: Z-001.

#### Acceptance Criteria

1. THE ZOGO_Platform SHALL provide a root `README.md` section "Local setup" listing, in order, the commands for installing dependencies (`pnpm install`, `uv sync`), configuring the environment (`copy .env.example .env` on Windows, `cp .env.example .env` on Linux), applying migrations, running the Seed_Script, running tests, and starting the API and each frontend.
2. THE ZOGO_Platform SHALL run every documented local setup, test and start command without Docker, Docker Compose, Podman or Kubernetes installed.
3. THE ZOGO_Platform SHALL require only these host prerequisites for local setup: Node.js, pnpm, Python, uv, and a PostgreSQL 15 or later server reachable through `ZOGO_DATABASE_URL`.
4. WHEN the documented install, migration, seed and unit test commands are executed on a fresh clone with a valid `.env`, THE ZOGO_Platform SHALL exit with code 0 for every command.
5. WHEN the documented API start command is issued, THE API SHALL respond to `GET /api/v1/health` with HTTP 200 within 30 seconds.
6. THE ZOGO_Platform SHALL provide a CI job named `fresh-clone-setup` that executes the documented setup commands on a clean checkout on one Windows runner and one Linux runner, and SHALL fail the job if any command exits non-zero.
7. THE `scripts/validate_workspace.py` check SHALL exit non-zero and print the file name WHEN `README.md` setup instructions reference a `Dockerfile`, a `docker-compose*.yml` file or a Kubernetes manifest.
8. IF the `requires-python` value in `pyproject.toml` is lower than the minimum Python version required by the selected Strands Agents release, THEN THE `scripts/validate_workspace.py` check SHALL exit non-zero and print both versions.
9. THE ZOGO_Platform SHALL record the tested versions of Python, Node.js, pnpm, uv, PostgreSQL, FastAPI, Pydantic, SQLAlchemy, Alembic and the Strands Agents SDK in `docs/compatibility.md`, and SHALL commit the lockfiles `uv.lock` and `pnpm-lock.yaml`.
10. IF a dependency version is pinned in `pyproject.toml` or `package.json` and is absent from `docs/compatibility.md`, THEN THE `scripts/validate_workspace.py` check SHALL exit non-zero and print the dependency name.

### Requirement 2: Environment configuration template

**User Story:** As a developer, I want a complete `.env.example` and strict configuration validation, so that misconfiguration is detected at startup instead of at runtime.

Acceptance: Z-001, Z-015.

#### Acceptance Criteria

1. THE ZOGO_Platform SHALL provide `.env.example` listing every platform environment variable read by the API and the worker, with one comment line per variable stating its purpose and whether it is required, and documenting the per-app naming convention `ZOGO_DATABASE_URL_{APP_ID_UPPER}`, `ZOGO_STORAGE_ACCESS_KEY_{APP_ID_UPPER}`, `ZOGO_STORAGE_SECRET_KEY_{APP_ID_UPPER}` and `ZOGO_APPROVAL_TTL_SECONDS_{APP_ID_UPPER}` without enumerating any app.
2. THE `.env.example` file SHALL contain placeholder values only, and SHALL produce zero findings when scanned with the secret-scanner rules configured for the Scan_Job.
3. WHEN the API starts, THE API SHALL load configuration into a typed Pydantic settings model.
4. IF a required environment variable is missing or fails validation at startup, THEN THE API SHALL exit with a non-zero exit code before binding a network port and SHALL write one log record per invalid variable that names the variable and omits its value.
5. IF an environment variable is defined in the settings model and is absent from `.env.example`, or is required by the per-app naming convention of Requirement 9 for an app discovered through the `zogo.apps` entry points and is absent from that app's App_Env_Template, THEN THE test suite SHALL fail with a message naming the variable and the template file; and THE test suite SHALL require no edit to `.env.example` when an app is added.
6. THE settings model SHALL accept `ZOGO_ENV` values `local`, `test`, `staging` and `production` only, and SHALL treat any other value as a startup configuration error.
7. THE `.gitignore` file SHALL exclude `.env` and `.env.*` and SHALL include `!.env.example`.

### Requirement 3: Authentication through an OIDC adapter

**User Story:** As a user, I want to sign in through an OIDC-compatible provider, so that ZOGO does not store my password and works with any compliant identity provider.

Acceptance: Z-002.

#### Acceptance Criteria

1. THE API SHALL authenticate every protected request through the Auth_Adapter interface, passing the value of the `Authorization: Bearer <token>` header.
2. THE OIDC_Adapter SHALL validate the token signature against keys fetched from the JWKS URL of the configured issuer, and SHALL verify that `iss` equals `ZOGO_OIDC_ISSUER`, that `aud` contains `ZOGO_OIDC_AUDIENCE`, that `exp` is in the future and that `nbf`, when present, is not in the future, allowing a clock skew of at most 60 seconds.
3. THE OIDC_Adapter SHALL accept only the signing algorithms listed in `ZOGO_OIDC_ALLOWED_ALGS`, whose default value is `RS256,ES256`, and SHALL reject tokens with `alg` equal to `none` or to any HMAC algorithm.
4. IF the `Authorization` header is absent, malformed, or carries a token that fails validation, THEN THE API SHALL respond with HTTP 401, the header `WWW-Authenticate: Bearer`, and an Error_Envelope whose `error.code` is `unauthenticated`.
5. IF the token is valid and the Identity has no Membership in any Tenant, THEN THE API SHALL respond with HTTP 403 and an Error_Envelope whose `error.code` is `no_membership`.
6. IF the JWKS endpoint is unreachable and no cached key set younger than `ZOGO_OIDC_JWKS_CACHE_SECONDS` (default 3600) exists, THEN THE API SHALL reject the token and respond with HTTP 503 and an Error_Envelope whose `error.code` is `auth_provider_unavailable`.
7. THE Error_Envelope for authentication failures SHALL NOT contain the token value, the expected audience, the issuer URL or the exception text of the validation library.
8. THE OIDC_Adapter SHALL depend on no Supabase-specific package, and Supabase Auth SHALL be usable by setting only the `ZOGO_OIDC_*` variables.
9. THE ZOGO_Platform SHALL provide contract tests that run the same cases against the OIDC_Adapter (using a locally generated key pair and a local test JWKS server) and against Local_Test_Auth, covering valid token, expired token, wrong audience, wrong issuer, disallowed algorithm and tampered signature, and each failing case SHALL yield HTTP 401 with `error.code` equal to `unauthenticated`.

### Requirement 4: Deterministic local test authentication

**User Story:** As a developer, I want deterministic test authentication that cannot run in production, so that I can write repeatable tests without an external identity provider.

Acceptance: Z-002, Z-015.

#### Acceptance Criteria

1. WHERE `ZOGO_AUTH_MODE` equals `local_test`, THE API SHALL authenticate bearer tokens of the form `test:<subject>` for subjects present in the seed data, and SHALL reject every other token with HTTP 401 and `error.code` equal to `unauthenticated`.
2. IF `ZOGO_AUTH_MODE` equals `local_test` and `ZOGO_ENV` is `staging` or `production`, THEN THE API SHALL exit with a non-zero exit code before binding a network port and SHALL log the error code `insecure_auth_mode`.
3. WHERE `ZOGO_ENV` is `staging` or `production`, THE API SHALL respond with HTTP 401 to any `test:<subject>` token.
4. THE `.env.example` file SHALL set `ZOGO_AUTH_MODE=local_test` and `ZOGO_ENV=local`, and `docs/DEPLOYMENT.md` SHALL state that `ZOGO_AUTH_MODE=oidc` is required in `staging` and `production`.
5. THE ZOGO_Platform SHALL provide a test that starts the API with `ZOGO_ENV=production` and `ZOGO_AUTH_MODE=local_test` and asserts that the process exits non-zero and opens no listening socket.
6. WHEN Local_Test_Auth authenticates a request, THE API SHALL write a log record at level `WARNING` with the field `auth_mode` equal to `local_test`.
7. WHEN Local_Test_Auth authenticates a token, THE Local_Test_Auth SHALL return an Identity whose issuer equals the Local_Issuer `zogo-local`, so that its Identity_Key differs from the Identity_Key of any OIDC Identity with the same subject.
8. IF `ZOGO_OIDC_ISSUER` equals the Local_Issuer, THEN THE settings validation SHALL fail naming `ZOGO_OIDC_ISSUER`, and THE OIDC_Adapter SHALL reject any token whose `iss` equals the Local_Issuer.

### Requirement 5: Tenants, memberships and roles

**User Story:** As a tenant administrator, I want each user to hold one role within my tenant, so that access is limited to what the user needs.

Acceptance: Z-002.

#### Acceptance Criteria

1. THE ZOGO_Platform SHALL persist Tenants and Memberships in the Platform_Schema with a uniqueness constraint on (`tenant_id`, `issuer`, `subject`) for Memberships, and SHALL match Memberships to an Identity by its Identity_Key.
2. THE ZOGO_Platform SHALL restrict Role values to `owner`, `admin`, `member` and `viewer` with a database CHECK constraint.
3. WHEN `GET /api/v1/me` is requested with a valid token, THE API SHALL respond with HTTP 200 and a JSON body containing `issuer`, `subject`, `tenant_id`, `tenant_name`, `role` and `apps` (the list of `app_id` values installed for that Tenant).
4. WHEN an Identity holds Memberships in more than one Tenant and the request header `X-Zogo-Tenant` names a Tenant in which the Identity holds a Membership, THE API SHALL use that Tenant.
5. IF the `X-Zogo-Tenant` header names a Tenant in which the Identity holds no Membership, THEN THE API SHALL respond with HTTP 403 and `error.code` equal to `tenant_not_permitted`.
6. WHEN an Identity holds exactly one Membership and no `X-Zogo-Tenant` header is present, THE API SHALL use that Membership's Tenant.
7. IF an Identity holds more than one Membership and no `X-Zogo-Tenant` header is present, THEN THE API SHALL respond with HTTP 400 and `error.code` equal to `tenant_selection_required`.
8. THE API SHALL derive the Request_Context only from the validated Identity, the persisted Memberships, the `X-Zogo-Tenant` selector and the route, and SHALL ignore any `tenant_id` or `app_id` found in a request body or query string when deriving it.
9. IF a request body or query string contains a `tenant_id` field whose value differs from the Request_Context `tenant_id`, THEN THE API SHALL respond with HTTP 422 and `error.code` equal to `client_tenant_id_rejected` and SHALL execute no handler logic.
10. IF a Role lacks the permission required by an endpoint, THEN THE API SHALL respond with HTTP 403 and `error.code` equal to `forbidden`.
11. THE ZOGO_Platform SHALL define the Role-to-permission matrix in one versioned Python module, and a unit test SHALL assert every Role-permission pair in the matrix.
12. WHEN a Membership is created, a Membership role is changed, a Membership is deleted or an app installation changes, THE API SHALL insert one row into `platform.audit_event` recording actor subject, tenant_id, action, target identifier, UTC timestamp and Correlation_ID.

### Requirement 6: Repository-level tenant isolation

**User Story:** As a tenant member, I want every data access scoped to my tenant in application code, so that a coding mistake in one route cannot expose another tenant's data.

Acceptance: Z-002.

#### Acceptance Criteria

1. THE Repository base class SHALL require a Request_Context at construction, SHALL add the predicate `tenant_id = Request_Context.tenant_id` to every SELECT, UPDATE and DELETE statement, and SHALL set `tenant_id` from the Request_Context on every INSERT.
2. THE API SHALL execute queries against a Tenant_Owned_Entity only through a Repository, and a CI lint test SHALL fail IF a module under `services/api/routes/` imports a SQLAlchemy session or engine.
3. WHEN a Repository receives an entity identifier that exists in a different Tenant, THE API SHALL respond with HTTP 404 and `error.code` equal to `not_found`, with status code and body shape identical to the response for a nonexistent identifier.
4. IF a caller attempts to INSERT or UPDATE a row with a `tenant_id` that differs from the Request_Context `tenant_id`, THEN THE Repository SHALL raise `TenantMismatchError` before executing the statement, and THE API SHALL respond with HTTP 403 and `error.code` equal to `forbidden`.
5. THE ZOGO_Platform SHALL provide, for every Tenant_Owned_Entity, a negative test that creates a row in Tenant A, authenticates as a member of Tenant B only, and asserts that read, update and delete of that row each return HTTP 404, that list returns zero rows from Tenant A, and that the Tenant A row is unchanged afterwards.
6. THE ZOGO_Platform SHALL provide a registry test that enumerates every table having a `tenant_id` column and fails, naming the table, IF the table has no cross-tenant negative test.
7. WHEN a list endpoint is requested, THE API SHALL return only rows whose `tenant_id` equals the Request_Context `tenant_id`, SHALL apply a default page size of 50, and SHALL respond with HTTP 422 and `error.code` equal to `validation_error` when `limit` exceeds 200.

### Requirement 7: PostgreSQL Row Level Security

**User Story:** As a security reviewer, I want the database to enforce tenant boundaries independently of application code, so that a missed repository filter cannot leak data.

Acceptance: Z-002.

#### Acceptance Criteria

1. THE ZOGO_Platform SHALL enable RLS and `FORCE ROW LEVEL SECURITY` on every Tenant_Owned_Entity, with a policy that permits a row only WHEN `tenant_id = current_setting('zogo.tenant_id', true)::uuid`.
2. WHEN the API begins a database transaction for a request, THE API SHALL execute `SET LOCAL zogo.tenant_id` with the Request_Context `tenant_id` as the first statement of that transaction.
3. THE API SHALL apply the Tenant_Setting only with `SET LOCAL` and SHALL NOT use session-level `SET`, so that the value is discarded at COMMIT or ROLLBACK and cannot persist on a reused connection.
4. IF the Tenant_Setting is unset, empty or not a valid UUID, THEN every SELECT on a Tenant_Owned_Entity SHALL return zero rows and every INSERT, UPDATE and DELETE SHALL fail or affect zero rows, and a test SHALL assert this for each Tenant_Owned_Entity.
5. THE API SHALL connect as an application role that is not a superuser, does not own the tables and lacks the `BYPASSRLS` attribute, and a startup check SHALL exit non-zero WHEN `rolsuper` or `rolbypassrls` is true for the connected role.
6. THE ZOGO_Platform SHALL run migrations with a migration role distinct from the application role, selected by `ZOGO_MIGRATION_DATABASE_URL`.
7. WHERE the database connection passes through a transaction-mode pooler, THE ZOGO_Platform SHALL keep the Tenant_Setting and every dependent query in one transaction, and SHALL provide a test that serves interleaved requests for Tenant A and Tenant B on one reused connection and asserts that neither request observes the other Tenant's rows.
8. THE ZOGO_Platform SHALL provide a database-level test that bypasses all Repository code, connects as the application role, sets `zogo.tenant_id` to Tenant B and selects from every Tenant_Owned_Entity, and asserts zero rows belonging to Tenant A for each.
9. THE ZOGO_Platform SHALL provide an RLS-only test in which the Repository tenant predicate is removed through a test double, and the test SHALL assert zero cross-tenant rows.

### Requirement 8: App manifest schema and registry

**User Story:** As an application owner, I want to register Cloud, Home or a new application through a validated manifest, so that a new app can be added without editing core packages.

Acceptance: Z-003.

#### Acceptance Criteria

1. THE Manifest_Schema SHALL be a Pydantic model with `extra="forbid"`, a required integer `manifest_version`, and required fields `app_id`, `display_name`, `description`, `modules`, `required_permissions` and `storage_prefix`.
2. THE Manifest_Schema SHALL require `app_id` to match the regular expression `^[a-z][a-z0-9_]{2,31}$`.
3. WHEN a valid App_Manifest is loaded, THE App_Registry SHALL store it under its `app_id` and return it by `app_id` with field values equal to the loaded values.
4. IF an App_Manifest contains a field not defined in the Manifest_Schema, THEN THE App_Registry SHALL reject it with `error.code` equal to `invalid_manifest` and list each unknown field path in `error.details`, and the registration endpoint SHALL respond with HTTP 422.
5. IF an App_Manifest has a `manifest_version` outside the supported set, THEN THE App_Registry SHALL reject it with `error.code` equal to `unsupported_manifest_version` and list the supported versions in `error.details`.
6. IF an App_Manifest names a module absent from the Module_Allowlist of its own App_Definition, THEN THE App_Registry SHALL reject it with `error.code` equal to `unknown_module`.
7. IF an App_Manifest has an `app_id` already present in the App_Registry, THEN THE App_Registry SHALL reject it with `error.code` equal to `duplicate_app_id`, and the registration endpoint SHALL respond with HTTP 409.
8. THE App_Registry SHALL resolve modules only through the Module_Allowlist, and a CI static check SHALL fail IF any module of the registry package other than `platform_core/registry/loader.py` contains a call to `eval`, `exec`, `importlib.import_module`, `importlib.metadata.entry_points` or `__import__`, or IF `loader.py` contains a call to `eval`, `exec`, `importlib.import_module` or `__import__`, or IF `loader.py` loads an entry point whose group is not in the Entry_Point_Group allowlist.
9. IF an App_Manifest contains a key named `secret`, `password`, `token` or `api_key` at any nesting level, THEN THE App_Registry SHALL reject it with `error.code` equal to `invalid_manifest`.
10. THE ZOGO_Platform SHALL provide valid manifests for `cloud` and `home`, and a test fixture distribution for a third app `reference_third`, declaring its own `zogo.apps` entry point in its own `pyproject.toml`, that passes validation and registers with zero changed files under `packages/`, `services/api/`, `domains/cloud`, `domains/home` and the root `.env.example`.
11. FOR ALL valid App_Manifest objects, serialising to JSON and parsing the result through the Manifest_Schema SHALL produce an object equal to the original (round-trip property).
12. IF any manifest fails validation while the App_Registry loads manifests at API startup, THEN THE API SHALL exit with a non-zero exit code before binding a network port and SHALL log the manifest file path and each validation error.
13. WHEN `GET /api/v1/apps` is requested, THE API SHALL respond with HTTP 200 and a list containing only the apps installed for the Request_Context Tenant, each with `app_id`, `display_name` and `manifest_version`.
14. IF a client requests an app-scoped endpoint for an `app_id` not installed for the Request_Context Tenant, THEN THE API SHALL respond with HTTP 404 and `error.code` equal to `not_found`.
15. WHERE `ZOGO_ENV` is `local` or `test`, THE API SHALL mount `POST /api/v1/apps/registrations`, which requires the `app.install` permission, accepts an App_Manifest body, and responds with HTTP 201 on success.
16. IF `ZOGO_ENV` is `staging` or `production`, THEN THE API SHALL respond to `POST /api/v1/apps/registrations` with HTTP 404 and `error.code` equal to `not_found`, and SHALL register no manifest.
17. WHEN the API starts, THE App_Loader SHALL discover App_Definitions from the installed distributions' entry points in each Entry_Point_Group on the allowlist, and SHALL register each App_Manifest through the App_Registry.
18. THE App_Loader SHALL load entry points only from installed distribution metadata and only for group names on the allowlist, and SHALL NOT import a module named by a manifest field or by a request value.
19. THE ZOGO_Platform SHALL require no edit to `packages/`, `services/api/` or the Module_Allowlist of any other app in order to add an app that declares a `zogo.apps` entry point.
20. THE `cloud` and `home` apps SHALL each declare a `zogo.apps` entry point in their own `domains/<app>/pyproject.toml`; WHERE an app is not yet migrated to an entry point, THE Composition_Root SHALL supply its App_Definition to the App_Registry; and THE ZOGO_Platform SHALL document in `docs/DEPLOYMENT.md` that the Composition_Root is transitional, is used by no app in the reference set, and is retained as a mechanism for unmigrated apps.
21. IF an entry point fails to load or returns an invalid App_Definition, THEN THE API SHALL exit with a non-zero exit code before binding a network port and SHALL log the distribution name, the entry point name and each validation error.
22. WHERE an App_Manifest contains the optional field `tools`, THE Manifest_Schema SHALL require each entry to match `^[a-zA-Z0-9_-]{1,64}$` and to contain no dot, and THE App_Registry SHALL reject any other entry with `error.code` equal to `invalid_manifest`.
23. THE App_Definition SHALL name its App_Env_Template, and THE ZOGO_Platform SHALL provide `domains/cloud/env.example` and `domains/home/env.example`.

### Requirement 9: App data and storage boundaries

**User Story:** As an application owner, I want Cloud and Home data separated by database and storage boundaries, so that one app's credentials cannot read the other app's data.

Acceptance: Z-003.

#### Acceptance Criteria

1. THE ZOGO_Platform SHALL use one PostgreSQL database with the schemas `platform`, `app_cloud` and `app_home`.
2. THE ZOGO_Platform SHALL create the App_Roles `zogo_app_cloud` and `zogo_app_home`, where each holds USAGE and DML privileges on its own App_Schema and holds no privilege on the other App_Schema.
3. WHEN the API handles a request routed to `app_id` `cloud`, THE API SHALL execute app-schema statements through the `zogo_app_cloud` connection, and WHEN routed to `home`, through the `zogo_app_home` connection.
4. THE ZOGO_Platform SHALL provide a test that connects as `zogo_app_cloud` and asserts SQLSTATE `42501` for `SELECT` on every table in `app_home`, and the mirrored test for `zogo_app_home` against `app_cloud`.
5. THE ZOGO_Platform SHALL read the App_Role connection string of each app from the variable `ZOGO_DATABASE_URL_{APP_ID_UPPER}` (for example `ZOGO_DATABASE_URL_CLOUD` and `ZOGO_DATABASE_URL_HOME`), so that one app deployment can be configured with only its own credentials.
6. THE Storage_Adapter SHALL write every object under the Storage_Prefix, and each app SHALL use its own storage credentials from `ZOGO_STORAGE_ACCESS_KEY_{APP_ID_UPPER}` and `ZOGO_STORAGE_SECRET_KEY_{APP_ID_UPPER}` (for example the `_CLOUD` and `_HOME` variants).
7. WHERE the storage provider supports prefix-scoped credentials, `docs/DEPLOYMENT.md` SHALL describe the credential policy that limits each app credential to its `{app_id}/` prefix.
8. THE ZOGO_Platform SHALL give `apps/cloud-web` and `apps/home-web` each their own Vite environment template, build command and deploy configuration, and a build of one frontend SHALL exit with code 0 with the other frontend's directory absent.
9. THE API SHALL resolve `app_id` from the validated route and the Tenant's installed apps, and SHALL NOT use an `app_id` in a request body to select a database connection or Storage_Prefix.
10. THE ZOGO_Platform SHALL derive per-app setting names, database role names and schema names from `app_id` only through one function, so that for every valid `app_id` the names are `ZOGO_DATABASE_URL_{APP_ID_UPPER}`, `ZOGO_STORAGE_ACCESS_KEY_{APP_ID_UPPER}`, `ZOGO_STORAGE_SECRET_KEY_{APP_ID_UPPER}`, `ZOGO_APPROVAL_TTL_SECONDS_{APP_ID_UPPER}`, `zogo_app_{app_id}` and `app_{app_id}`. The foundation only names the approval TTL setting. Its meaning, default and validation are defined by mission-engine Requirement 11 (criterion 14), and it is not a required variable for startup under criterion 11.
11. IF a setting required by the naming convention for a discovered app is missing or invalid, THEN THE API SHALL exit with a non-zero exit code before binding a network port and SHALL log the variable name without its value.

### Requirement 10: Health and readiness endpoints

**User Story:** As an operator, I want liveness and readiness endpoints that disclose no configuration, so that hosting platforms can monitor ZOGO without leaking secrets.

Acceptance: Z-014, Z-015.

#### Acceptance Criteria

1. WHEN `GET /api/v1/health` is requested without an `Authorization` header, THE API SHALL respond with HTTP 200 and the body `{"status": "ok"}` without querying the database, with a 95th percentile latency at or below 200 ms over 100 requests in the local test run.
2. WHEN `GET /api/v1/ready` is requested without an `Authorization` header, the database answers `SELECT 1` within 2 seconds, the database is at the Alembic head revision, and the App_Loader has loaded every discovered App_Definition, THE API SHALL respond with HTTP 200 and the body `{"status": "ready", "checks": {"database": "ok", "migrations": "ok", "apps": "ok"}}`.
3. IF the database does not answer `SELECT 1` within 2 seconds, THEN THE API SHALL respond to `GET /api/v1/ready` with HTTP 503 and a body whose `status` is `not_ready` and whose `checks.database` is `fail`.
4. IF the database is not at the Alembic head revision, THEN THE API SHALL respond to `GET /api/v1/ready` with HTTP 503 and a body whose `checks.migrations` is `fail`.
5. THE health and readiness response bodies SHALL contain only the keys `status` and `checks`, and SHALL NOT contain an environment variable value, connection string, hostname, exception text, dependency version or stack trace.
6. THE ZOGO_Platform SHALL provide a test that sets every secret environment variable to a unique canary string, requests both endpoints in passing and failing database states, and asserts that no canary string appears in any response body or header.
7. IF no valid `Authorization` header is present, THEN THE API SHALL respond with HTTP 401 to every `/api/v1/` route other than the Health_Endpoint and Readiness_Endpoint, and a test SHALL enumerate the OpenAPI routes and assert this for each.
8. WHERE `ZOGO_ENV` is `local` or `test`, THE API SHALL serve the OpenAPI document at `/api/v1/openapi.json`, and WHERE `ZOGO_ENV` is `production`, THE API SHALL respond to that path with HTTP 404.
9. IF the App_Loader has not loaded every discovered App_Definition, THEN THE API SHALL respond to `GET /api/v1/ready` with HTTP 503 and a body whose `checks.apps` is `fail`.

### Requirement 11: Structured JSON logging, correlation IDs and redaction

**User Story:** As an operator, I want structured logs with correlation IDs and no secrets, so that I can trace a request without exposing credentials.

Acceptance: Z-014.

#### Acceptance Criteria

1. THE API SHALL write each log record to standard output as one single-line JSON object containing the keys `timestamp` (RFC 3339, UTC), `level`, `logger`, `message` and `correlation_id`, plus `tenant_id`, `app_id` and `subject_hash` when known.
2. WHEN a request carries the header `X-Correlation-ID` matching `^[A-Za-z0-9._-]{8,64}$`, THE API SHALL use that value as the Correlation_ID, and OTHERWISE THE API SHALL generate a UUID version 4 value.
3. THE API SHALL return the Correlation_ID in the response header `X-Correlation-ID` and in `error.correlation_id` of every Error_Envelope, on every response including 4xx and 5xx responses.
4. THE API SHALL include the Correlation_ID in every log record written while handling the request, including records written by background tasks started by that request.
5. THE Redactor SHALL replace with `[REDACTED]` the value of any log field or nested key whose name matches, case-insensitively, `authorization`, `cookie`, `set-cookie`, `password`, `secret`, `token`, `api_key`, `access_key`, `private_key` or `client_secret`.
6. THE Redactor SHALL replace with `[REDACTED]` any substring of a log message that equals the value of a configured secret environment variable (a variable whose name matches `ZOGO_*_SECRET*`, `ZOGO_*_KEY*`, `ZOGO_*_TOKEN*` or `ZOGO_DATABASE_URL*`) and any substring matching the JWT pattern `eyJ[A-Za-z0-9_-]+\.[A-Za-z0-9_-]+\.[A-Za-z0-9_-]*`.
7. THE ZOGO_Platform SHALL provide a test that injects canary secret values into request headers, request bodies, exception messages and settings, and asserts that the captured log output contains zero occurrences of any canary value.
8. THE API SHALL log the Identity `subject` only as a SHA-256 hash in the field `subject_hash`.
9. IF an unhandled exception occurs during a request, THEN THE API SHALL respond with HTTP 500 and an Error_Envelope with `error.code` equal to `internal_error` and `error.message` equal to `Internal server error`, and SHALL log the stack trace through the Redactor at level `ERROR`.
10. THE API SHALL emit the Error_Envelope shape for every 4xx and 5xx response, including framework-generated 404, 405 and 422 responses, and a contract test SHALL assert this for each of those cases.
11. IF request validation fails, THEN THE API SHALL respond with HTTP 422, `error.code` equal to `validation_error`, and `error.details` holding one entry per violation with the keys `loc` and `msg` and without the submitted input values.

### Requirement 12: OpenTelemetry hooks

**User Story:** As an operator, I want optional OpenTelemetry instrumentation, so that I can export traces when a collector exists and still run without one.

Acceptance: Z-014.

#### Acceptance Criteria

1. THE `packages/observability` package SHALL provide a function that starts a span with the attributes `zogo.correlation_id`, `zogo.tenant_id` and `zogo.app_id`, for use by later specs at mission, task, agent and tool boundaries.
2. THE API SHALL create one server span per HTTP request carrying the attributes `http.request.method`, `http.route`, `http.response.status_code` and `zogo.correlation_id`.
3. WHERE `OTEL_EXPORTER_OTLP_ENDPOINT` is set, THE API SHALL export spans to that endpoint through the OTLP exporter.
4. WHILE `OTEL_EXPORTER_OTLP_ENDPOINT` is unset, THE API SHALL start, serve requests and pass all tests while opening zero outbound OpenTelemetry connections.
5. IF the OTLP endpoint is unreachable, THEN THE API SHALL continue serving requests with unchanged status codes and SHALL write at most one WARNING record per 60 seconds that names the failure class and omits endpoint credentials.
6. THE ZOGO_Platform SHALL provide a test using an in-memory span exporter and canary secrets that asserts no span attribute value is changed by, or matches, a Redactor rule.
7. THE ZOGO_Platform SHALL run, test and deploy without Grafana, and no module under `services/api/` or `packages/` SHALL import a Grafana-specific package.

### Requirement 13: Object storage adapter

**User Story:** As a developer, I want an S3-compatible storage adapter with tenant and app prefixes, so that I can store files without coupling code to one provider.

Acceptance: Z-003, Z-002.

#### Acceptance Criteria

1. THE Storage_Adapter SHALL define the operations `put(key, data, content_type)`, `get(key)`, `delete(key)` and `signed_url(key, method, expires_seconds)`, and SHALL be implemented for any S3-compatible endpoint configured by `ZOGO_STORAGE_ENDPOINT`, `ZOGO_STORAGE_BUCKET` and `ZOGO_STORAGE_REGION`.
2. THE Storage_Adapter SHALL build every object key as `{app_id}/{tenant_id}/{relative_key}` from the Request_Context and SHALL accept only `relative_key` from callers.
3. IF a `relative_key` contains `..`, begins with `/`, contains a backslash or NUL character, or exceeds 512 bytes, THEN THE Storage_Adapter SHALL raise `InvalidStorageKeyError`, and THE API SHALL respond with HTTP 422 and `error.code` equal to `invalid_storage_key`.
4. WHEN a signed URL is requested, THE Storage_Adapter SHALL return a URL that expires after the requested `expires_seconds`, and SHALL raise `ValueError` for any value that is not an integer from 1 to 900.
5. IF content passed to `put` exceeds `ZOGO_STORAGE_MAX_OBJECT_BYTES` (default 26214400), THEN THE API SHALL respond with HTTP 413 and `error.code` equal to `payload_too_large` and SHALL write no object.
6. THE Storage_Adapter SHALL compute a SHA-256 checksum for every object written and SHALL return it from `put`.
7. THE ZOGO_Platform SHALL provide an in-memory Storage_Adapter fake and one contract test suite that runs against the fake and, WHERE `ZOGO_STORAGE_CONTRACT_ENDPOINT` is set, against an S3-compatible endpoint.
8. THE ZOGO_Platform SHALL provide a negative test asserting that a request authenticated in Tenant B receives HTTP 404 with `error.code` equal to `not_found` when it attempts to `get`, `delete` or sign a URL for an object under Tenant A's prefix.
9. FOR ALL byte strings stored with `put`, a subsequent `get` of the same key SHALL return identical bytes (round-trip property).
10. IF the storage endpoint is unreachable or returns a 5xx status, THEN THE API SHALL respond with HTTP 503 and `error.code` equal to `storage_unavailable`, with no endpoint URL in the response.
11. THE Storage_Adapter SHALL depend on no Supabase-specific package.

### Requirement 14: Migrations and seed data

**User Story:** As a developer, I want deterministic migrations and a seed script, so that any environment can be built from an empty database.

Acceptance: Z-001, Z-002.

#### Acceptance Criteria

1. WHEN `uv run alembic upgrade head` runs against an empty PostgreSQL database using the migration role, THE ZOGO_Platform SHALL create the schemas `platform`, `app_cloud` and `app_home`, the App_Roles, the Platform_Schema tables, the RLS policies and the grants, and SHALL exit with code 0.
2. WHEN `uv run alembic upgrade head` runs a second time on the same database, THE ZOGO_Platform SHALL change no schema object and SHALL exit with code 0.
3. THE ZOGO_Platform SHALL provide a CI test that runs `alembic upgrade head`, `alembic downgrade base` and `alembic upgrade head` on an empty database, asserts exit code 0 for each, and asserts a schema dump difference of zero lines between the first and last state.
4. THE CI SHALL fail IF `alembic heads` outputs more than one revision.
5. THE migration files SHALL contain no App_Role password, and the migration command SHALL read each role password from a `ZOGO_*` environment variable.
6. WHEN the Seed_Script runs on a migrated database, THE Seed_Script SHALL insert the Tenants `tenant_alpha` and `tenant_beta` through the Tenant_Factory with `is_demo` equal to true, the Memberships `alice` (owner of alpha), `bob` (member of alpha), `carol` (owner of beta) and `dave` (member of alpha and beta), each with issuer equal to the Local_Issuer, and installations of `cloud` and `home` in both Tenants, using fixed UUIDs.
7. WHEN the Seed_Script runs twice, THE Seed_Script SHALL leave the row count of every seeded table unchanged by the second run and SHALL exit with code 0 (idempotence).
8. IF `ZOGO_ENV` is `staging` or `production`, THEN THE Seed_Script SHALL exit non-zero without writing any row.
9. THE ZOGO_Platform SHALL provide a migration test that asserts RLS is enabled and forced on every Tenant_Owned_Entity and fails naming any table where it is not.
10. IF integration tests are selected and `ZOGO_TEST_DATABASE_URL` is unset, THEN THE test run SHALL fail with a message naming `ZOGO_TEST_DATABASE_URL`, and no integration test SHALL be skipped silently.
11. THE `platform.tenant` table SHALL have a column `is_demo` of type boolean, NOT NULL, with default false.
12. THE ZOGO_Platform SHALL create every Tenant row through the Tenant_Factory, which accepts the tenant identifier, the name and an optional `is_demo` value, SHALL set `is_demo` to false when the value is omitted, and SHALL leave an existing row with the same identifier unchanged.
13. IF the Seed_Script is run when `ZOGO_ENV` is `staging` or `production`, THEN THE Seed_Script SHALL still exit non-zero without writing any row, and THE Tenant_Factory SHALL NOT be called by it.

### Requirement 15: Dependency and secret scanning in CI

**User Story:** As a security reviewer, I want automated dependency and secret scans in CI, so that vulnerable packages and committed credentials are caught before merge.

Acceptance: Z-015.

#### Acceptance Criteria

1. THE CI workflow SHALL run the Scan_Job on every pull request and every push to the default branch.
2. THE Scan_Job SHALL scan `uv.lock` for Python vulnerabilities and `pnpm-lock.yaml` for JavaScript vulnerabilities.
3. IF a scan reports a vulnerability of severity `high` or `critical` with no matching entry in `docs/security/vulnerability-allowlist.md`, THEN THE Scan_Job SHALL exit non-zero.
4. THE allowlist file SHALL record, per accepted vulnerability, the advisory identifier, affected package, justification, owner and an expiry date no later than 90 days after the entry date, and THE Scan_Job SHALL treat an entry past its expiry date as absent.
5. THE Scan_Job SHALL run a secret scanner over the pull request diff and the working tree, and SHALL exit non-zero IF the scanner reports one or more findings.
6. THE ZOGO_Platform SHALL provide a pre-commit configuration that runs the same secret scanner through `uv run pre-commit run --all-files`.
7. THE ZOGO_Platform SHALL provide a test that writes a synthetic credential matching the scanner rules to a temporary file and asserts that the scanner reports it.
8. THE CI workflow SHALL run unit tests, the integration tests of Requirements 6, 7, 9 and 14, `mypy --strict` on Python public interfaces, `tsc --noEmit` with `strict` enabled, and linters, and SHALL fail IF any exits non-zero.
9. THE CI workflow SHALL use no Docker service container and no Docker-based action for tests, and SHALL provision PostgreSQL as a server installed on the runner.
10. THE Scan_Job SHALL upload its report as a workflow artifact retained for at least 30 days.

### Requirement 16: Worker-readiness hooks for later specs

**User Story:** As a platform engineer, I want the foundation to prepare for a polling worker with leases, so that the mission spec can add durable execution without rework.

Acceptance: Z-004 (prerequisite only).

#### Acceptance Criteria

1. THE settings model SHALL provide `ZOGO_WORKER_POLL_INTERVAL_SECONDS` (default 5, integer 1 to 60) and `ZOGO_WORKER_LEASE_SECONDS` (default 60, integer 10 to 900), validated at startup of any process that loads settings.
2. THE ZOGO_Platform SHALL provide the entrypoint `workers/mission-worker/` that loads settings, loads App_Definitions through the same App_Loader as the API, connects to PostgreSQL as the application role, applies the Tenant_Setting per unit of work, and exits non-zero IF configuration validation or app loading fails.
3. IF `ZOGO_WORKER_LEASE_SECONDS` is less than or equal to `ZOGO_WORKER_POLL_INTERVAL_SECONDS` multiplied by 2, THEN THE settings validation SHALL fail with a message naming both variables.
4. THE ZOGO_Platform SHALL document in `docs/DEPLOYMENT.md` that the worker obtains tenant context from the persisted work row and not from a message payload.

### Requirement 17: Frontend shell baseline

**User Story:** As a user, I want a minimal accessible application shell that shows loading, empty, error and success states, so that sign-in and tenant context are visible and usable.

Acceptance: Z-003, Z-002.

#### Acceptance Criteria

1. WHEN the Shell loads, THE Shell SHALL call `GET /api/v1/me` and, on HTTP 200, display the subject, the Tenant name and the Role.
2. WHILE the `GET /api/v1/me` request is pending, THE Shell SHALL display an element with `role="status"` and the text `Loading`.
3. IF `GET /api/v1/me` returns HTTP 401, THEN THE Shell SHALL display a sign-in prompt.
4. IF `GET /api/v1/me` returns HTTP 403 or a 5xx status, THEN THE Shell SHALL display an element with `role="alert"` containing `error.message` and `error.correlation_id` from the Error_Envelope.
5. IF the `apps` list in the response is empty, THEN THE Shell SHALL display the message `No apps are installed for this tenant`.
6. THE Shell SHALL be operable by keyboard alone, with every interactive element reachable by Tab, a visible focus indicator, and semantic elements (`nav`, `main`, `button`, `a`), verified by a Playwright test and an automated accessibility check that reports zero serious or critical violations.
7. THE Shell SHALL NOT send `tenant_id` or `app_id` in any request body, and SHALL convey tenant selection only through the `X-Zogo-Tenant` header.
8. THE Scan_Job SHALL scan the built frontend bundles for the configured secret patterns and exit non-zero on any finding.
9. THE `packages/contracts` package SHALL define the TypeScript types and Zod schemas of the Error_Envelope and the `/api/v1/me` response once, and both frontends SHALL import them from that package.
10. WHERE the Shell compares two identities, THE Shell SHALL compare the pair of `issuer` and `subject` from the `/api/v1/me` response and SHALL NOT compare `subject` alone.

### Requirement 18: Identity lookup before tenant context

**User Story:** As a security reviewer, I want membership lookup before the tenant is known to run through one narrow database path, so that Row Level Security stays forced on every tenant table.

Acceptance: Z-002.

#### Acceptance Criteria

1. THE ZOGO_Platform SHALL create the Identity_Lookup_Role as `NOLOGIN NOSUPERUSER NOBYPASSRLS NOCREATEDB NOCREATEROLE`.
2. THE Identity_Lookup_Function SHALL be owned by the Identity_Lookup_Role, SHALL be `SECURITY DEFINER` with a fixed `search_path` of `platform, pg_temp`, and SHALL return only `tenant_id`, `tenant_name` and `role` for Memberships whose `issuer` and `subject` equal its two arguments.
3. THE Identity_Lookup_Role SHALL hold `SELECT` only on the columns `tenant_id`, `issuer`, `subject` and `role` of `platform.membership` and the columns `id` and `name` of `platform.tenant`, and SHALL hold no privilege on any other table or schema.
4. THE ZOGO_Platform SHALL revoke `EXECUTE` on the Identity_Lookup_Function from `PUBLIC` and SHALL grant it only to `zogo_platform`, plus `zogo_app_cloud` and `zogo_app_home` as accepted in mission-engine decision 2.
5. THE API SHALL call the Identity_Lookup_Function only with the issuer and subject of an Identity returned by the Auth_Adapter, and no request header, body or query value SHALL be passed as an argument.
6. THE ZOGO_Platform SHALL provide a negative test asserting that, using the privileges of the Identity_Lookup_Role, a `SELECT` on `platform.app_installation`, on `platform.audit_event`, on every table in `app_cloud` and `app_home`, and on any other column of `platform.membership` or `platform.tenant` fails with SQLSTATE `42501`.
7. THE ZOGO_Platform SHALL provide a test asserting that `zogo_app_cloud` and `zogo_app_home` may execute the Identity_Lookup_Function (mission-engine decision 2), that `PUBLIC` and the Supabase roles fail with SQLSTATE `42501`, and that the function returns zero rows for an unknown Identity_Key and no row of another Identity_Key for a known one.
8. THE ZOGO_Platform SHALL keep `FORCE ROW LEVEL SECURITY` enabled on `platform.membership` and `platform.tenant`, with the Identity_Lookup_Role granted access by a dedicated policy and `zogo_platform` still limited to the `tenant_isolation` policy.

## Traceability to the acceptance matrix

| Acceptance ID                                 | Requirements                  |
| --------------------------------------------- | ----------------------------- |
| Z-001 Fresh clone reproducible without Docker | 1, 2, 14, 15                  |
| Z-002 Authentication and tenant isolation     | 3, 4, 5, 6, 7, 13, 14, 17, 18 |
| Z-003 Two independent applications            | 8, 9, 13, 17                  |
| Z-014 Observability (foundation portion)      | 10, 11, 12                    |
| Z-015 Security hygiene (scanning portion)     | 2, 4, 10, 15                  |
| Z-004 Mission durability (prerequisite only)  | 16                            |
