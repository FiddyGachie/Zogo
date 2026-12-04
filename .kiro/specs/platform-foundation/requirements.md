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

1. THE ZOGO*Platform SHALL provide `.env.example` listing every platform environment variable read by the API and the worker, with one comment line per variable stating its purpose and whether it is required, and documenting the per-app naming convention `ZOGO_DATABASE_URL*{APP*ID_UPPER}`, `ZOGO_STORAGE_ACCESS_KEY*{APP*ID_UPPER}`, `ZOGO_STORAGE_SECRET_KEY*{APP*ID_UPPER}`and`ZOGO_APPROVAL_TTL_SECONDS*{APP_ID_UPPER}` without enumerating any app.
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
8. THE OIDC*Adapter SHALL depend on no Supabase-specific package, and Supabase Auth SHALL be usable by setting only the `ZOGO_OIDC*\*` variables.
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
2. THE Manifest*Schema SHALL require `app_id` to match the regular expression `^[a-z]a-z0-9*]{2,31}$`.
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
22. WHERE an App*Manifest contains the optional field `tools`, THE Manifest_Schema SHALL require each entry to match `^[a-zA-Z0-9*-]{1,64}$`and to contain no dot, and THE App_Registry SHALL reject any other entry with`error.code`equal to`invalid_manifest`.
23. THE App_Definition SHALL name its App_Env_Template, and THE ZOGO_Platform SHALL provide `domains/cloud/env.example` and `domains/home/env.example`.

### Requirement 9: App data and storage boundaries

**User Story:** As an application owner, I want Cloud and Home data separated by database and storage boundaries, so that one app's credentials cannot read the other app's data.

Acceptance: Z-003.

#### Acceptance Criteria

1. THE ZOGO_Platform SHALL use one PostgreSQL database with the schemas `platform`, `app_cloud` and `app_home`.
2. THE ZOGO_Platform SHALL create the App_Roles `zogo_app_cloud` and `zogo_app_home`, where each holds USAGE and DML privileges on its own App_Schema and holds no privilege on the other App_Schema.
3. WHEN the API handles a request routed to `app_id` `cloud`, THE API SHALL execute app-schema statements through the `zogo_app_cloud` connection, and WHEN routed to `home`, through the `zogo_app_home` connection.
4. THE ZOGO_Platform SHALL provide a test that connects as `zogo_app_cloud` and asserts SQLSTATE `42501` for `SELECT` on every table in `app_home`, and the mirrored test for `zogo_app_home` against `app_cloud`.
5. THE ZOGO*Platform SHALL read the App_Role connection string of each app from the variable `ZOGO_DATABASE_URL*{APP_ID_UPPER}`(for example`ZOGO_DATABASE_URL_CLOUD`and`ZOGO_DATABASE_URL_HOME`), so that one app deployment can be configured with only its own credentials.
6. THE Storage*Adapter SHALL write every object under the Storage_Prefix, and each app SHALL use its own storage credentials from `ZOGO_STORAGE_ACCESS_KEY*{APP*ID_UPPER}`and`ZOGO_STORAGE_SECRET_KEY*{APP_ID_UPPER}`(for example the`\_CLOUD`and`\_HOME` variants).
7. WHERE the storage provider supports prefix-scoped credentials, `docs/DEPLOYMENT.md` SHALL describe the credential policy that limits each app credential to its `{app_id}/` prefix.
8. THE ZOGO_Platform SHALL give `apps/cloud-web` and `apps/home-web` each their own Vite environment template, build command and deploy configuration, and a build of one frontend SHALL exit with code 0 with the other frontend's directory absent.
9. THE API SHALL resolve `app_id` from the validated route and the Tenant's installed apps, and SHALL NOT use an `app_id` in a request body to select a database connection or Storage_Prefix.
10. THE ZOGO*Platform SHALL derive per-app setting names, database role names and schema names from `app_id` only through one function, so that for every valid `app_id` the names are `ZOGO_DATABASE_URL*{APP*ID_UPPER}`, `ZOGO_STORAGE_ACCESS_KEY*{APP*ID_UPPER}`, `ZOGO_STORAGE_SECRET_KEY*{APP*ID_UPPER}`, `ZOGO_APPROVAL_TTL_SECONDS*{APP*ID_UPPER}`, `zogo_app*{app*id}`and`app*{app_id}`. The foundation only names the approval TTL setting. Its meaning, default and validation are defined by mission-engine Requirement 11 (criterion 14), and it is not a required variable for startup under criterion 11.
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
5. THE migration files SHALL contain no App*Role password, and the migration command SHALL read each role password from a `ZOGO*\*` environment variable.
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

---

# Amendment A: Real sign-in with Supabase Auth, onboarding and the Tailwind UI foundation

This amendment adds Requirements 19 to 28. It does not change Requirements 1 to 18. Where it supersedes a criterion, the criterion is named in "Relationship to earlier requirements" at the end. Supabase Auth stays the reference OIDC provider behind the provider-neutral adapter (tech rule). Nothing here claims that the system is secure by itself. Each claim is tied to a test or to a documented provider setting that the owner must verify.

## Amendment A Glossary

- **Supabase_Auth**: The hosted Supabase Auth service (GoTrue) of one Supabase project, used as the reference OIDC provider. Its issuer is `https://<project-ref>.supabase.co/auth/v1`.
- **Auth_Client**: The single browser module in `packages/ui/src/auth/` that imports the Supabase auth client library. No other module imports it.
- **Public_Auth_Config**: The two public values `VITE_ZOGO_SUPABASE_URL` and `VITE_ZOGO_SUPABASE_ANON_KEY`. The key is the project's anon or publishable key, which is public by design and grants no access without Supabase policies.
- **Auth_Session**: The access token, refresh token and expiry held by the Auth_Client for one browser tab.
- **Workspace**: The user-facing word for a Tenant. Workspace ids are never shown for entry or sent by the client as scope.
- **Invitation**: A server-side record that lets one Identity join one Tenant with one Role (not `owner`) by presenting an Invitation_Code.
- **Invitation_Code**: A random secret of at least 128 bits, shown once to the inviter, stored only as a SHA-256 hash.
- **Onboarding_State**: The server-derived answer to "which first step may this signed-in Identity take", computed from the validated Identity and its Memberships.
- **Test_Credentials**: Email and password of Supabase test accounts that the owner creates. They are supplied through environment variables or a secret store and are never committed.
- **Design_Tokens**: The CSS custom properties in `packages/ui/src/tokens.css` and the Tailwind theme entries that reference them.
- **Component_Library**: The shared React components in `packages/ui` listed in Requirement 25.
- **Auth_Screen**: One of sign in, sign up, verify email, forgot password, reset password, onboarding, signed-out.

## Requirements (Amendment A)

### Requirement 19: Sign-in, sign-up and session handling through Supabase Auth

**User Story:** As a new or returning user, I want to create an account, verify my email, sign in, reset my password and sign out, so that I can use ZOGO with my own identity.

Acceptance: Z-002.

#### Acceptance Criteria

1. WHERE `VITE_ZOGO_AUTH_MODE` equals `oidc`, THE Auth_Client SHALL provide sign up with email and password, sign in with email and password, password reset by email, sign out and session refresh through Supabase_Auth, configured only from the Public_Auth_Config.
2. THE Auth_Client SHALL configure the PKCE flow for every flow that returns to the application by redirect (email verification and password reset), and SHALL NOT use the implicit flow or read an access token from a URL fragment or query string.
3. THE Auth_Client SHALL keep the access token and refresh token in memory of the current tab only, and SHALL NOT write either token, or any value derived from them other than the non-secret expiry, to `localStorage`, `sessionStorage`, cookies, IndexedDB, logs or telemetry. The PKCE code verifier MAY be held in `sessionStorage` for the duration of one redirect and SHALL be removed after the code exchange or failure.
4. WHEN the page is reloaded or the tab is closed, THE Auth_Client SHALL treat the user as signed out and the application SHALL show the sign-in screen with the original path preserved through `safeReturnTo`.
5. WHEN a token is within 60 seconds of expiry, THE Auth_Client SHALL refresh it once through the refresh token before the next API call, and IF the refresh fails, THEN THE application SHALL clear the Auth_Session and the query cache and show the sign-in screen with the message `Your session is no longer valid. Sign in again to continue.`.
6. WHEN the user signs out, THE Auth_Client SHALL revoke the session at Supabase_Auth for the current tab only, clear the Auth_Session, clear `zogo.session.*` keys and the React Query cache, and navigate to the signed-out screen.
7. THE Auth_Client SHALL send the access token only in the `Authorization: Bearer` header of requests to the configured API base URL, and SHALL NOT attach it to any other origin.
8. WHEN sign up succeeds or the email already exists, THE application SHALL show the same `Check your email` screen with identical wording and timing behaviour, and SHALL NOT reveal whether the address was already registered.
9. WHEN a password reset is requested for any syntactically valid email, THE application SHALL show the same confirmation message whether or not an account exists.
10. IF sign-in fails for any reason reported by Supabase_Auth (wrong password, unknown email, unconfirmed email, rate limit), THEN THE application SHALL show one generic message `The email or password is not correct, or the account is not ready. Try again or reset your password.` and a separate always-visible `Resend verification email` action, and SHALL NOT vary text, focus target or response time by failure reason; a rate-limit response MAY additionally show `Too many attempts. Wait a minute and try again.` without naming an account.
11. THE application SHALL enforce a client-side password policy of at least 12 characters on sign up and reset, SHALL show validation messages linked to the field with `aria-describedby`, and SHALL treat the server-side Supabase_Auth policy as authoritative.
12. IF the PKCE code exchange fails (for example the verification link was opened in a different browser or tab so the verifier is missing, or the code expired), THEN THE application SHALL show a screen that states the link could not be completed and offers `Back to sign in` and `Resend verification email`, and SHALL NOT sign the user in.
13. THE Auth_Client SHALL be the only module that imports a Supabase package, and a lint test SHALL fail when another module under `packages/ui/src/` or `apps/*/src/` imports one.
14. THE application SHALL NOT include a Supabase service-role key, secret key, JWT secret or database URL in any frontend bundle, and the bundle scan of Requirement 17.8 SHALL fail on `sb_secret_` keys and on any embedded JWT whose `role` claim is not `anon`.
15. THE ZOGO_Platform SHALL document the Supabase project settings that this flow depends on in `docs/auth/supabase-setup.md`: email confirmation required, anonymous sign-ins disabled, exact redirect URL allowlist without wildcards, asymmetric JWT signing keys enabled, password policy, custom SMTP for production use, and provider rate limits (marked unverified until the owner checks the current project values).

### Requirement 20: API validation of Supabase access tokens

**User Story:** As a security reviewer, I want the API to accept only well-formed access tokens issued by the configured Supabase project for signed-in users, so that forged, expired or misdirected tokens are rejected.

Acceptance: Z-002.

#### Acceptance Criteria

1. WHERE `ZOGO_AUTH_MODE` equals `oidc`, THE OIDC_Adapter SHALL validate the signature against the JWKS of `ZOGO_OIDC_ISSUER`, with `ZOGO_OIDC_JWKS_URL` defaulting to `<issuer>/.well-known/jwks.json`, and SHALL apply the checks of Requirement 3.2 and 3.3 unchanged (issuer, audience, expiry, `nbf`, algorithm allowlist, key ID, non-empty `sub`).
2. THE ZOGO_Platform SHALL document `ZOGO_OIDC_AUDIENCE=authenticated` and `ZOGO_OIDC_ALLOWED_ALGS=ES256,RS256` for a Supabase project that uses asymmetric signing keys, and SHALL state that a project that signs access tokens with a shared HS256 secret is not supported because Requirement 3.3 rejects HMAC algorithms.
3. THE OIDC_Adapter SHALL accept an optional settings value `ZOGO_OIDC_REQUIRED_CLAIMS` (comma-separated `name=value` pairs, default empty, documented as `role=authenticated` for Supabase) and SHALL reject a token whose claim differs or is absent.
4. WHERE `ZOGO_OIDC_REJECT_ANONYMOUS` is `true` (the default in `staging` and `production`), THE OIDC_Adapter SHALL reject a token whose `is_anonymous` claim is `true`.
5. THE OIDC_Adapter SHALL return an Identity whose issuer equals `ZOGO_OIDC_ISSUER` exactly and whose subject equals `sub`, and THE API SHALL map the Identity to Memberships only through the Identity_Key (issuer, subject) of Requirement 5.1, so that no new identity table is required.
6. THE API SHALL NOT use the `email`, `user_metadata` or `app_metadata` claims to select a Tenant, a Role or a permission. THE API MAY read the `email` claim only to compare it with an Invitation bound to an email address (Requirement 21.7).
7. THE API SHALL accept credentials only in the `Authorization: Bearer` header, SHALL ignore cookies for authentication, and SHALL answer cross-origin requests only for the exact origins in `ZOGO_CORS_ALLOWED_ORIGINS` (no wildcard, no `Access-Control-Allow-Credentials`).
8. THE ZOGO_Platform SHALL provide negative contract tests, run against a locally generated key pair and a local JWKS server, that each yield HTTP 401 with `error.code` equal to `unauthenticated` and no detail about the cause for: a tampered payload, a tampered signature, an expired token, a token with `nbf` in the future beyond skew, a wrong issuer, a wrong audience, `alg` equal to `none`, an HS256 token signed with the public key as secret, an unknown `kid`, a missing `kid`, a missing `sub`, `role` equal to `anon`, `is_anonymous` equal to `true`, and a token whose `iss` is `zogo-local` presented in `oidc` mode.
9. THE ZOGO_Platform SHALL provide tests showing that a valid token for an Identity with no Membership yields HTTP 403 `no_membership` on `/api/v1/me` and on every tenant-scoped route, and that a valid token for a member of Tenant B receives HTTP 404 for a Tenant A row and HTTP 403 `tenant_not_permitted` when `X-Zogo-Tenant` names Tenant A.

### Requirement 21: Onboarding without a pre-existing Membership

**User Story:** As a newly signed-up user, I want to create my own workspace or join one by invitation, so that I can start without an administrator creating my access by hand.

Acceptance: Z-002.

#### Acceptance Criteria

1. WHEN an Identity is authenticated and holds no Membership, THE API SHALL grant it access only to the onboarding endpoints of this requirement, `GET /api/v1/me` returning 403 `no_membership` (Requirement 3.5), and the Health_Endpoint and Readiness_Endpoint, and SHALL grant no tenant data.
2. THE API SHALL provide `GET /api/v1/onboarding`, requiring only a valid token, returning `{ "state": "no_workspace" | "has_workspace", "can_create_workspace": boolean }` computed server-side from the Identity_Key, without a Tenant identifier of any other Identity.
3. THE API SHALL provide `POST /api/v1/onboarding/workspaces` with a body containing only `name` (1 to 80 characters, trimmed, no control characters) and the header `Idempotency-Key`, which SHALL create one Tenant through the Tenant_Factory with `is_demo` equal to false and one Membership with Role `owner` for the calling Identity_Key, in one transaction with one `audit_event`, and SHALL return HTTP 201 with the Workspace name and Role but not as an input to later scoping.
4. THE API SHALL generate the Tenant identifier server-side, SHALL reject a body or query containing `tenant_id` or `app_id` with 422 `client_tenant_id_rejected` (Requirement 5.9), and SHALL return the same response for a repeated request with the same `Idempotency-Key` and Identity_Key without creating a second Tenant.
5. THE API SHALL limit the number of Tenants an Identity can own to `ZOGO_ONBOARDING_MAX_OWNED_TENANTS` (default 1), and SHALL answer an excess request with HTTP 409 `workspace_limit_reached`.
6. WHEN a workspace is created through the web application of app `X`, THE API SHALL install on it only the app named by the validated route or `X-Zogo-App` header IF that app is registered and listed in `ZOGO_ONBOARDING_INSTALLABLE_APPS`, and OTHERWISE SHALL install no app and the owner SHALL install apps through the `app.install` permission.
7. THE API SHALL provide `POST /api/v1/invitations` (permission `membership.manage`), which creates an Invitation for a Role other than `owner`, with optional `email` binding, a lifetime of at most `ZOGO_INVITATION_TTL_HOURS` (default 72, maximum 168), and returns the Invitation_Code exactly once; and `DELETE /api/v1/invitations/{id}` to revoke. An `admin` SHALL NOT create an Invitation for the Role `admin` or higher unless the permission matrix allows it.
8. THE API SHALL provide `POST /api/v1/onboarding/invitations/accept` with a body containing only `invitation_code`, which, through one narrow database function (Requirement 21.9), adds a Membership for the calling Identity_Key to the Tenant of the Invitation with the stored Role, marks the Invitation used, and writes an `audit_event`, IF the Invitation exists, is unexpired, unrevoked and unused, and its bound email, when present, equals the case-folded `email` claim of the validated token.
9. THE ZOGO_Platform SHALL implement Invitation lookup before the Tenant is known only through a `SECURITY DEFINER` function owned by a dedicated `NOLOGIN` role with a fixed `search_path`, granted `EXECUTE` only to `zogo_platform`, taking the SHA-256 hash of the code and the validated Identity_Key as arguments, returning only the Tenant identifier and Role needed to create the Membership, and held to the same negative tests as Requirement 18.6 and 18.7.
10. THE API SHALL answer an unknown, expired, revoked, used or email-mismatched Invitation_Code with one identical response (HTTP 400 `invalid_invitation`), SHALL store only the hash of the code, and SHALL never log or audit the code.
11. THE API SHALL write an `audit_event` for workspace creation, Invitation creation, revocation and acceptance, recording actor Identity_Key hash, Tenant, action, target identifier and Correlation_ID, without the Invitation_Code or the email address.
12. THE ZOGO_Platform SHALL provide negative tests for: a new Identity reading any Tenant row before onboarding, creating a workspace twice with different keys beyond the limit, replaying an Invitation_Code, an expired Invitation, a revoked Invitation, an Invitation bound to another email, an Invitation_Code of Tenant A used to read Tenant B, a client-supplied `tenant_id`, a `viewer` or `member` creating an Invitation, an Invitation for Role `owner`, and a second Identity guessing codes (rate limit, Requirement 22.4).
13. THE ZOGO_Platform SHALL document that the foundation sends no email: the inviter shares the Invitation_Code out of band, and email delivery of invitations is outside this amendment.

### Requirement 22: Abuse resistance, CSRF, headers and configuration

**User Story:** As a security reviewer, I want sign-in, onboarding and configuration to resist enumeration, automation and leakage, so that real accounts do not weaken the tenant boundary.

Acceptance: Z-002, Z-015.

#### Acceptance Criteria

1. THE ZOGO_Platform SHALL document that credential requests (sign up, sign in, reset, resend) go from the browser directly to Supabase_Auth, so that rate limiting and bot protection of those calls are provided by Supabase_Auth settings (and CAPTCHA if the owner enables it), and SHALL NOT claim that the ZOGO API rate-limits them.
2. THE application SHALL disable the submit control while a credential request is pending, SHALL apply an exponential client-side delay after consecutive failures in one tab (this reduces accidental hammering and is not a security control), and SHALL return focus to the form heading or first invalid field after a failed submit in the same way for every failure reason.
3. THE API SHALL apply a rate limit of `ZOGO_RATE_LIMIT_AUTH_FAILURES_PER_MINUTE` (default 30) failed authentications per client address and `ZOGO_RATE_LIMIT_ONBOARDING_PER_MINUTE` (default 10) onboarding calls per Identity_Key, SHALL answer excess requests with HTTP 429 `rate_limited` and a `Retry-After` header, and SHALL derive the client address only from the configured number of trusted proxy hops `ZOGO_TRUSTED_PROXY_COUNT`.
4. THE API SHALL apply a stricter limit of `ZOGO_RATE_LIMIT_INVITATION_ACCEPT_PER_HOUR` (default 10) to Invitation acceptance per Identity_Key and per client address.
5. THE ZOGO_Platform SHALL document that the in-process limiter protects one API instance only, and that a multi-instance deployment needs a shared store or an edge rate limit, which is outside this amendment.
6. THE ZOGO_Platform SHALL document that, because authentication uses a bearer header and no cookie, cross-site request forgery against the API does not apply to authenticated routes, and that login CSRF and code injection into the redirect are addressed by PKCE and by the Supabase redirect URL allowlist.
7. THE Content-Security-Policy built by `packages/ui/vite/securityHeaders.ts` and written in each `amplify.yml` SHALL add the single origin of `VITE_ZOGO_SUPABASE_URL` to `connect-src`, SHALL add `font-src 'self'`, SHALL add no other origin, SHALL keep `script-src 'self'`, `style-src 'self'`, `frame-ancestors 'none'`, `base-uri 'none'` and `object-src 'none'`, and SHALL add no `unsafe-inline` to the strict (preview and hosted) policy. The Auth_Client SHALL use only the auth client library so that no Supabase realtime WebSocket origin is needed.
8. THE production build SHALL set `build.assetsInlineLimit` so that no font is inlined as a `data:` URI, so that `font-src 'self'` suffices.
9. THE frontend SHALL read Supabase configuration only from `VITE_ZOGO_SUPABASE_URL` and `VITE_ZOGO_SUPABASE_ANON_KEY`, SHALL validate the URL as https without credentials (http only for loopback) and SHALL name only the variable, never the value, in configuration errors. WHEN `VITE_ZOGO_AUTH_MODE` equals `oidc` and either variable is absent, THE build guard SHALL fail the build.
10. THE guard of `guardAuthMode.ts` SHALL continue to refuse a `local-test` build unless `VITE_ZOGO_ALLOW_LOCAL_TEST_BUILD` equals `1`, and each `amplify.yml` SHALL continue to fail unless `VITE_ZOGO_AUTH_MODE` equals `oidc`.
11. THE API and the logs SHALL NOT contain an access token, refresh token, Invitation_Code, password or email address of a user in any log record, audit event or error body, and the canary test of Requirement 11.7 SHALL include these values.
12. THE sign-in, sign-up, verify, reset and onboarding responses rendered in the UI SHALL show `error.correlation_id` only for API errors (Requirement 17.4) and SHALL NOT show provider error text.

### Requirement 23: Local test sign-in without preconfigured identities

**User Story:** As a developer, I want local and automated tests to keep working without Supabase, and as a user I do not want to see a list of ready-made accounts.

Acceptance: Z-002, Z-015.

#### Acceptance Criteria

1. THE sign-in screen SHALL NOT render a list, card, button or hint naming a seeded identity, a seeded Tenant, a Role or a tenant UUID in any mode.
2. WHERE `VITE_ZOGO_AUTH_MODE` equals `local-test`, THE sign-in screen SHALL render the same form layout as the `oidc` mode with one field `Test username`, the visible notice `Local test sign-in. Development only.`, and no password field, because Local_Test_Auth has no password; the valid usernames SHALL be documented only in `docs/auth/local-test.md` and the README.
3. THE ZOGO_Platform SHALL delete `packages/ui/src/auth/seedIdentities.ts` and its imports, so that an `oidc` build contains none of the strings `alice`, `bob`, `carol`, `dave`, `tenant_alpha`, `tenant_beta`, `zogo_handoff` or `Sign in as` (closing findings F4 and F5 of `docs/verification/ui-auth-security-review.md`), and a CI check on `dist/` SHALL assert it.
4. THE tenant picker in `local-test` mode SHALL obtain the list of Workspaces from the API (`/me` and the Request_Context error responses), not from client-side constants.
5. THE ZOGO_Platform SHALL document the Test_Credentials in `docs/auth/test-credentials.md` as variable names, role of each account (for example one account without a workspace, one workspace owner, one second-workspace owner for cross-tenant tests), the steps the owner follows in the Supabase dashboard to create them, and where the values live (hosting secret store and CI secrets), and SHALL contain no password, token or email address belonging to a real person.
6. THE secret scanner SHALL include a rule that fails on assignments of a value to `ZOGO_E2E_*` password variables in any committed file, and a test SHALL assert that `docs/auth/test-credentials.md` yields zero findings.
7. THE existing `local_test` authentication of Requirements 4.1 to 4.8 SHALL remain unchanged on the API.

### Requirement 24: Design system on Tailwind CSS

**User Story:** As a user, I want a calm, professional light interface that is consistent in all four applications, so that the product looks trustworthy and works on any screen.

Acceptance: Z-003.

#### Acceptance Criteria

1. THE ZOGO_Platform SHALL build the web UI with Tailwind CSS v4 through its Vite plugin, installed in `packages/ui` and in each app that builds CSS, with exact versions pinned only after the compatibility test of task 21.1 and recorded in `docs/compatibility.md`.
2. THE Design_Tokens SHALL remain defined once in `packages/ui/src/tokens.css` with hex or `rgba()` literals, and the Tailwind theme SHALL reference them through `@theme inline` entries, so that the per-app `[data-app]` accent override and the contrast test of `tokens.test.ts` keep working.
3. THE UI SHALL use a self-hosted variable text font from an npm package (`@fontsource-variable/inter`, latin subset) and the existing self-hosted Material Symbols, and SHALL load no stylesheet, font or script from a third-party origin.
4. THE UI SHALL follow the design direction of `design.md` section "Design direction": one light theme, solid surfaces for dense content (tables, forms), glass only for chrome (header, rail, bottom bar, sheets), per-app accent through `[data-app]`, and a type scale, spacing scale, elevation levels and motion durations defined as tokens.
5. WHILE `prefers-reduced-motion: reduce` is set, THE UI SHALL disable transitions, animations and smooth scrolling, and SHALL keep every state change visible without motion.
6. WHILE `prefers-reduced-transparency: reduce`, `prefers-contrast: more` or `forced-colors: active` is set, or WHERE `backdrop-filter` is unsupported, THE UI SHALL fall back to opaque surfaces, dark borders and system colours as `tokens.css` does today, and focus indicators SHALL stay visible.
7. EVERY text and background pair, and every control border and focus ring against its background, in the Tailwind theme SHALL meet WCAG 2.2 AA (4.5:1 text, 3:1 large text and non-text), verified by an extended `tokens.test.ts`.
8. THE UI SHALL be responsive at the existing breakpoints (below 48rem, 48rem to below 80rem, 80rem and above) and SHALL show no horizontal page scroll at a 320 CSS pixel viewport width, except inside tables with their own scroll container.
9. THE built CSS SHALL contain no `url()` to a third-party origin, no `@import` of a remote file and no inline style needed by the strict CSP.

### Requirement 25: Shared component library

**User Story:** As a developer, I want one set of accessible components in `packages/ui`, so that apps do not duplicate UI code.

Acceptance: Z-003.

#### Acceptance Criteria

1. THE Component_Library SHALL provide: app header, footer panel, collapsible side navigation (rail, icon rail, bottom bar), adaptive grid, button (primary, secondary, ghost, destructive; sizes; loading state), form field (label, hint, error, required, `aria-describedby`, `aria-invalid`), text input, password input with a show-hide toggle, select, checkbox, modal dialog, drawer, toast region, card, table, badge, page header, and empty, loading and error states.
2. EACH Component_Library component SHALL be typed with strict TypeScript props, SHALL contain no business logic and no data fetching, and SHALL be exported from `packages/ui/src/index.ts`.
3. THE button in loading state SHALL set `aria-busy="true"`, SHALL keep its width, SHALL be disabled for activation without being removed from the tab order unexpectedly, and SHALL announce the pending state to assistive technology.
4. THE modal dialog and drawer SHALL: move focus into the surface on open, trap Tab and Shift+Tab inside it, close on Escape and on the close button, return focus to the opener on close, mark the rest of the page `inert` (and `aria-hidden` fallback) while open, lock body scroll, and have an accessible name and `aria-modal="true"`.
5. THE toast region SHALL use a polite live region for success and information and an assertive one for errors, SHALL keep error toasts until dismissed, SHALL pause auto-dismiss on hover and focus, and SHALL never be the only place a form error appears.
6. THE table component SHALL use semantic `table`, `th scope`, a caption or accessible name, a keyboard-reachable scroll container when it overflows, and explicit empty, loading and error states.
7. THE collapsible side navigation SHALL keep Requirement 17.6 and the rail behaviours documented in `docs/design/cloud-ux-rationale.md` section 7 (`aria-current`, arrow-key movement, collapse toggle with `aria-expanded`, 44px targets on tablet and mobile).
8. THE footer panel SHALL show the product name, a link to the documentation of limitations, and the scope statement of the app, and SHALL contain no claim of guaranteed protection or prediction.
9. THE ZOGO_Platform SHALL provide Vitest tests for every component (rendering, keyboard, states, accessible names), an axe check with zero serious or critical violations per component story, and a component catalogue page at `/dev/components` mounted only in development and test builds.

### Requirement 26: Authentication screens

**User Story:** As a user on any device, I want clear sign-in, sign-up, verification, reset and onboarding screens, so that I can reach my workspace without help.

Acceptance: Z-002, Z-003.

#### Acceptance Criteria

1. THE application SHALL provide the routes `/sign-in`, `/sign-up`, `/verify-email`, `/forgot-password`, `/reset-password`, `/auth/callback`, `/onboarding` and a signed-out state, rendered by `packages/ui` for all four apps, and SHALL NOT change any existing route of any app.
2. EACH Auth_Screen SHALL render the app header and the footer panel, one `h1`, a `main` landmark, a skip link, and labelled fields with visible labels (placeholder text is not a label).
3. THE sign-in screen SHALL offer links to sign up and to forgot password, SHALL submit on Enter, SHALL set `autocomplete` to `email`, `current-password`, `new-password` and `one-time-code` as appropriate, and SHALL allow paste into the password field.
4. THE verify-email screen SHALL show the address the message was sent to only when it was typed in the same tab, SHALL offer a resend action with a visible cooldown, and SHALL move focus to its heading on load.
5. THE reset-password screen SHALL be reachable only through a completed PKCE exchange of a recovery link, and SHALL otherwise redirect to `/forgot-password` with a non-revealing message.
6. THE onboarding screen SHALL offer two paths, `Create a workspace` (name field) and `Join with an invitation code`, SHALL show no Workspace identifier, and SHALL after success navigate to the stored `returnTo` or to `/`.
7. THE signed-out state SHALL be shown after sign-out and after session expiry, SHALL state which of the two happened, and SHALL offer `Sign in`.
8. THE Auth_Screens SHALL provide explicit loading, error, empty (where relevant) and success states, SHALL show validation errors inline linked to fields, SHALL summarise multiple errors in a focusable region, and SHALL never rely on colour alone.
9. THE Auth_Screens SHALL be operable by keyboard alone, SHALL have a visible focus indicator, SHALL meet WCAG 2.2 AA, and SHALL be verified at viewport widths 320, 375, 768 and 1280 by Playwright with axe (zero serious or critical violations) and screenshot checks (Requirement 28.4).
10. THE Auth_Screens SHALL use copy that describes ZOGO accurately (bounded, evidence-first, read-only by default) and SHALL NOT use the words `guarantee`, `guaranteed`, `unbreakable` or `100%`; a test SHALL grep UI strings for them.

### Requirement 27: Migration of all four applications

**User Story:** As a maintainer, I want every app to use the shared components without behaviour changes, so that the interface is consistent and tests keep their value.

Acceptance: Z-003.

#### Acceptance Criteria

1. THE ZOGO_Platform SHALL migrate `apps/cloud-web`, `apps/home-web`, `apps/status-desk-web` and `apps/portal-web` to the Tailwind-based Component_Library, with every existing route, URL, data call, permission check and visible behaviour unchanged.
2. EACH app SHALL keep its own env template, build command and deploy configuration (Requirement 9.8), SHALL import the shared stylesheet from `@zogo/ui`, and SHALL build with the other apps' directories absent.
3. THE migration SHALL keep Home's `SIMULATED` labelling and Disclaimer_Text, Cloud's scope strip and sample mode, and every `role="status"`, `role="alert"` and `data-region-state` contract used by existing tests.
4. THE existing Vitest and Playwright tests SHALL pass after migration, OR SHALL be updated in the same change with a note in the change description of what selector or text changed and why, and a test SHALL NOT be deleted to make a build pass.
5. THE migration SHALL be done one app at a time, each leaving the repository building and its tests passing, in the order `status-desk-web`, `portal-web`, `home-web`, `cloud-web`.
6. THE migration SHALL remove replaced hand-written CSS only after the replacing component has a test, and the old `components.css`, `shell.css` and `styles.css` rules SHALL be deleted or reduced to the minimum that Tailwind utilities cannot express (container-query bento grid, glass fallbacks).

### Requirement 28: Verification of the amendment

**User Story:** As a reviewer, I want executed evidence for the claims of this amendment, so that nothing is marked complete on assumption.

Acceptance: Z-002, Z-015.

#### Acceptance Criteria

1. THE ZOGO_Platform SHALL provide the API negative tests of Requirements 20.8, 20.9 and 21.12, and SHALL record their executed output in `docs/verification/supabase-auth-review.md`.
2. THE ZOGO_Platform SHALL provide Vitest tests asserting that no token or refresh token is written to `localStorage`, `sessionStorage` or `document.cookie` during sign up, sign in, refresh and sign out (spying on `Storage.prototype.setItem` and the cookie setter), that the Auth_Client is configured for the PKCE flow, and that failure messages are identical across failure reasons.
3. THE ZOGO_Platform SHALL provide a Playwright suite against `local-test` mode that covers the Auth_Screen keyboard paths and the unchanged routes of the four apps, and a second suite against a real Supabase project, marked `live-auth`, that runs only when the Test_Credentials variables are set, and that is reported as `not run` (not as passed) when they are absent.
4. THE ZOGO_Platform SHALL provide visual checks: Playwright screenshot comparisons for each Auth_Screen and each shared component at widths 375, 768 and 1280, in normal, reduced-motion and forced-colors modes, with baselines committed after a human review of the images.
5. THE CI SHALL run the bundle checks of Requirements 19.14, 22.7 and 23.3 on the `oidc` build output of all four apps.
6. NO task of Amendment A SHALL be marked complete without executed test output, and the final task (28 in `tasks.md`) SHALL stay blocked until the owner has created the Supabase project and Test_Credentials.

## Relationship to earlier requirements (Amendment A)

| Earlier criterion                                                     | Effect of Amendment A                                                                                    |
| --------------------------------------------------------------------- | -------------------------------------------------------------------------------------------------------- |
| R3.8 (no Supabase package in the OIDC_Adapter)                        | Kept for the API. The browser Auth_Client is the only module that imports a Supabase package (R19.13).   |
| R3.5, R5.3 (`no_membership` 403)                                      | Kept. The UI sends a `no_membership` user to onboarding (R21, R26.6).                                    |
| R4.1 to R4.8 (local test auth)                                        | Kept on the API (R23.7).                                                                                 |
| R17.3 (401 shows a sign-in prompt)                                    | Refined: the prompt is the sign-in screen of R26.                                                        |
| R17.6 and R17.7                                                       | Kept and extended to the Auth_Screens. R21.3 body contains `name` only, never `tenant_id` or `app_id`.   |
| R9.8, R17 (two apps)                                                  | Extended to four apps in R27.                                                                            |
| Findings F4, F5, F6 of `docs/verification/ui-auth-security-review.md` | Closed by R23.3 and R19.6.                                                                               |
| `VITE_ZOGO_OIDC_AUTHORIZE_URL`                                        | No longer needed for the Supabase flow; the placeholder `OidcRedirectAuthProvider` is replaced (design). |

## Traceability addendum

| Acceptance ID                             | Added requirements         |
| ----------------------------------------- | -------------------------- |
| Z-002 Authentication and tenant isolation | 19, 20, 21, 22, 23, 26, 28 |
| Z-003 Two independent applications        | 24, 25, 26, 27             |
| Z-015 Security hygiene                    | 22, 23, 28                 |
