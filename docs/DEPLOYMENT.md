# Deployment Guide (Provider-Neutral)

## Required deployables

1. Cloud frontend.
2. Home frontend.
3. FastAPI service.
4. Mission worker or supported durable background execution process.
5. PostgreSQL database(s).
6. Object storage.
7. Optional OTLP collector / Grafana Cloud.

## Hosting selection checklist

Before selecting a free/low-cost provider, verify:

- Current free-tier eligibility and quotas.
- Service sleep/scale-to-zero behavior.
- Whether a continuously running worker is supported.
- Database persistence, pause policy and backups.
- Build minutes, bandwidth, egress and storage limits.
- Secret management and regional availability.
- Custom domain and TLS support.
- Whether the provider bills for idle resources or overages.

Do not assume a provider's free plan supports durable workers or production availability. Record selected provider, plan, quotas and review date in `docs/hosting-matrix.md`.

## Environment separation

Use distinct environment variables and credentials for Cloud and Home. Never share broad integration tokens. Keep secrets out of repository files. Use separate storage buckets/prefixes and database projects or roles.

## Authentication and app registration

Set `ZOGO_AUTH_MODE=oidc` in `staging` and `production`; `local_test` authentication is only for
local development and tests. Configure the OIDC issuer, audience and JWKS URL through the
deployment secret/configuration store, never through frontend build variables.

An application distribution registers an `AppDefinition` through the `zogo.apps` Python entry
point group. For example, in its `pyproject.toml`:

```toml
[project.entry-points."zogo.apps"]
cloud = "zogo_cloud.app:get_app"
```

The entry point must resolve to an explicitly constructed definition; the registry does not
import module names from manifests or requests. Each app ships its own `env.example` in
`domains/<app-id>/`. Per-app database and storage settings use
`ZOGO_DATABASE_URL_{APP_ID_UPPER}`, `ZOGO_STORAGE_ACCESS_KEY_{APP_ID_UPPER}` and
`ZOGO_STORAGE_SECRET_KEY_{APP_ID_UPPER}`. Storage credentials must be scoped to that app's object
prefix; do not share account-wide write credentials between Cloud and Home.

## ZOGO Home deployment

ZOGO Home loads through `zogo.apps` entry point `home = zogo_home.manifest:get_app_definition`.
It uses `ZOGO_DATABASE_URL_HOME`, `ZOGO_STORAGE_ACCESS_KEY_HOME` and
`ZOGO_STORAGE_SECRET_KEY_HOME` for its app-scoped resources. Set
`ZOGO_APPROVAL_TTL_SECONDS_HOME=300` so the Home rule ceiling remains 300 seconds.

`ZOGO_HOME_ACTION_PROVIDER` must remain `simulator`. The approved deployment does not
connect to or actuate a real valve. Reading retention is controlled by
`ZOGO_HOME_READING_RETENTION_DAYS`; run `uv run python -m zogo.scripts.home_purge` only against
the disposable/test database or an environment with an approved data-retention policy.

The `services/api/app_modules.py` Composition_Root is transitional. Neither reference app uses
it after entry-point registration; it remains only for applications that have not migrated to
`zogo.apps`.

The worker derives tenant context from the persisted work row after it claims that work. It must
not accept tenant context from a queue or message payload.

## ZOGO Cloud deployment

Cloud is discovered through the `zogo.apps` entry point `cloud = zogo_cloud.app:get_app`.
The `services/api/app_modules.py` Composition_Root is not edited by Cloud. Use
`ZOGO_DATABASE_URL_CLOUD`, `ZOGO_STORAGE_ACCESS_KEY_CLOUD` and
`ZOGO_STORAGE_SECRET_KEY_CLOUD` for app-scoped resources.

Cloud import credentials are read-only repository credentials. Issue creation uses a separate
`ZOGO_CLOUD_ISSUE_CREDENTIAL_REF`; classic GitHub tokens cannot be narrowed to issues only, so
the deployment must accept that broader scope limitation and record operator attestation.
Cloud does not execute scanners. GitHub remains fixture/stub-only until a dated live verification
is recorded in `docs/compatibility.md`.

## Deployment order

1. Provision database and storage.
2. Apply migrations.
3. Deploy API and worker.
4. Deploy Cloud frontend.
5. Deploy Home frontend.
6. Configure health checks and telemetry.
7. Run smoke tests and seeded demo missions.

Provider quotas, pricing and free-tier availability remain unverified. Review
[`hosting-matrix.md`](./hosting-matrix.md) and record live provider evidence before selecting a
production plan.

## Running the processes in staging and production

`scripts/dev.py` is a local tool. It refuses to run unless `ZOGO_ENV` is `local` or `test` and
forces `ZOGO_AUTH_MODE=local_test`, so it must never be used to start a hosted environment. Hosted
processes are started directly by the host's process manager from the same Python environment
(`uv sync --frozen --all-packages` in the build step).

### API (one process)

```text
uvicorn zogo_api.main:create_app_from_env --factory --host 0.0.0.0 --port $PORT
```

Set `ZOGO_ENV=staging` or `production` and `ZOGO_AUTH_MODE=oidc`. With `oidc` the API validates
bearer tokens against the issuer's keys and has no local test-token path. Required per process:

| Process       | Variable names                                                                                                                                                                                                                                                                                                                       |
| ------------- | ------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------ |
| API           | `ZOGO_ENV`, `ZOGO_AUTH_MODE`, `ZOGO_OIDC_ISSUER`, `ZOGO_OIDC_AUDIENCE`, `ZOGO_OIDC_JWKS_URL`, `ZOGO_DATABASE_URL` (platform role), `ZOGO_DATABASE_URL_CLOUD`, `ZOGO_DATABASE_URL_HOME`, storage endpoint, bucket and per-app storage keys from `domains/<app>/env.example`, model profile and provider key names from `.env.example` |
| Worker        | The same database, storage and model names as the API. It serves no HTTP and needs no OIDC variables.                                                                                                                                                                                                                                |
| Migration job | `ZOGO_ENV`, `ZOGO_MIGRATION_DATABASE_URL` only. Run `alembic upgrade head` once per release, before the API and worker start.                                                                                                                                                                                                        |

`ZOGO_ENV` must match the environment. The seed command exits non-zero in `staging` and
`production`; demo tenants are created only with the provisioning procedure in the reuse
documentation, never by `dev.py seed`.

### Mission worker (one process, always running)

```text
zogo-mission-worker
```

It claims work with a lease and heartbeat (`ZOGO_WORKER_LEASE_SECONDS`,
`ZOGO_WORKER_POLL_INTERVAL_SECONDS`). Confirm the host supports a continuously running process
before choosing it; see `docs/hosting-matrix.md`.

### Frontends (static builds)

```text
pnpm install --frozen-lockfile
pnpm --filter @zogo/cloud-web build     # output: apps/cloud-web/dist
pnpm --filter @zogo/home-web build      # output: apps/home-web/dist
```

`pnpm build` at the repository root builds every workspace package. Build one app per deployment
with its own `VITE_*` values from `apps/<app>/.env.example`. `VITE_*` values are public: they hold
the API base URL and the app ID, never a credential. Do not set `VITE_ZOGO_AUTH_MODE=local-test`
in a hosted build.

`vite build` refuses `local-test` (and `local_test`) through the `guardAuthMode` plugin in `packages/ui/vite`,
and each `apps/<app>/amplify.yml` preBuild step fails unless `VITE_ZOGO_AUTH_MODE=oidc`. For a deliberate
local or CI build only, set `VITE_ZOGO_ALLOW_LOCAL_TEST_BUILD=1`. Dev servers and E2E are not affected.

Security headers: each `amplify.yml` sets `customHeaders` (CSP with `frame-ancestors 'none'`, `nosniff`,
`Referrer-Policy`, `Permissions-Policy`, HSTS). Before deploying, replace `https://REPLACE-WITH-API-ORIGIN.invalid`
in `connect-src` with the API origin (remove it if the API is same-origin). Another host must send the same
headers. `vite preview` sends the strict policy from `VITE_ZOGO_API_BASE_URL`; `vite` dev sends a relaxed one
(`'unsafe-inline'` scripts and styles, HMR WebSocket) that must not be used in production.

### Secrets

Database URLs, storage keys, model provider keys and the Cloud HMAC key come from the host's
secret store and are injected as environment variables at process start. They are never committed,
never passed through `VITE_*` variables and never printed by the application, `dev.py` or CI. Rotate
a secret by updating the store and restarting the process.
