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
