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
`apps/<app-id>/domain/`. Per-app database and storage settings use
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

The `skeleton/api/app_modules.py` Composition_Root is transitional. Neither reference app uses
it after entry-point registration; it remains only for applications that have not migrated to
`zogo.apps`.

The worker derives tenant context from the persisted work row after it claims that work. It must
not accept tenant context from a queue or message payload.

## ZOGO Cloud deployment

Cloud is discovered through the `zogo.apps` entry point `cloud = zogo_cloud.app:get_app`.
The `skeleton/api/app_modules.py` Composition_Root is not edited by Cloud. Use
`ZOGO_DATABASE_URL_CLOUD`, `ZOGO_STORAGE_ACCESS_KEY_CLOUD` and
`ZOGO_STORAGE_SECRET_KEY_CLOUD` for app-scoped resources.

Cloud does not execute scanners. Issue creation uses a separate
`ZOGO_CLOUD_ISSUE_CREDENTIAL_REF`; classic GitHub tokens cannot be narrowed to issues only, so
the deployment must accept that broader scope limitation and record operator attestation
(`ZOGO_CLOUD_ISSUE_CREDENTIAL_ATTESTED=true`).

### Git providers

Four providers exist in code: `github`, `gitlab`, `local_fixture` and `local_checkout`. The
`github` and `gitlab` adapters send real HTTPS requests, so they are live-capable. Both are not
verified live: no dated live check is recorded in `docs/compatibility.md`, and no evidence file
exists under `docs/evidence/`. Treat every behavior described below as what the code does, not as
something observed against the live service.

All provider reads go through one client. It sends only `GET` and `HEAD`, follows no redirects,
ignores proxy environment variables, verifies TLS against the system trust store, and caps
response size, page count and total time per operation (`ZOGO_CLOUD_GIT_*` variables in
`.env.example`).

#### Credential types per provider

| Provider         | Credential the code accepts                                                                                                                                                      | How the secret is sent                                                                                         |
| ---------------- | -------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- | -------------------------------------------------------------------------------------------------------------- |
| `github`         | A token read from the environment variable named by the Credential_Ref. A classic personal access token reports scopes; a fine-grained token or app installation token does not. | `Authorization: Bearer <token>`, plus `X-GitHub-Api-Version: 2022-11-28` (one constant, `GITHUB_API_VERSION`). |
| `gitlab`         | A personal, project or group access token read from the environment variable named by the Credential_Ref.                                                                        | `PRIVATE-TOKEN: <token>`; paths start with `/api/v4`; no version header.                                       |
| `local_fixture`  | None.                                                                                                                                                                            | Not applicable.                                                                                                |
| `local_checkout` | None. Reads a directory on the API host.                                                                                                                                         | Not applicable.                                                                                                |

The credential value is read from the environment for each request, registered with the Redactor
while the request runs, and never stored, logged or returned. A Credential_Ref that is missing,
empty, or contains a line break or NUL character is answered as `credential_ref_unknown`.

#### Shared operator credential namespace

`ZOGO_CLOUD_CREDENTIAL_REFS` lists the operator's credential names for the whole deployment, not
per tenant. Entries are comma-separated:

- `NAME` or `NAME=github` binds the name to GitHub.
- `NAME=gitlab/{label}` binds the name to one GitLab instance label (`gitlab-com` or a label from
  `ZOGO_CLOUD_GITLAB_BASE_URLS`).

`NAME` must match `[A-Z][A-Z0-9_]{2,63}` and appear once. A binding names exactly one provider
(and instance). A request that names the right credential for the wrong provider or instance is
answered like an unlisted name. Because the namespace is shared, any tenant admin or owner
(the roles that may connect a repository) can choose any listed name for the provider it is bound to. Bind each
credential only to a repository set that every tenant of the deployment may read, and use one
credential per provider instance. The startup settings check names an invalid variable but never
echoes its value.

Example, `FiddyGachie/Zogo` (public, default branch `main`). Connecting it is **not verified live**:
1. Create a fine-grained GitHub token limited to that one repository with `Contents: read` and `Metadata: read`.
2. Put it in `.env` as `ZOGO_CLOUD_GITHUB_TOKEN_ZOGO=...` (never commit it).
3. Add `ZOGO_CLOUD_GITHUB_TOKEN_ZOGO=github` to `ZOGO_CLOUD_CREDENTIAL_REFS` and restart the API.
4. In Cloud, connect `github` / `FiddyGachie/Zogo` with credential variable name `ZOGO_CLOUD_GITHUB_TOKEN_ZOGO` and the read-only attestation ticked. Fine-grained tokens do not report scopes, so the attestation is required.

#### Scope-detection limits

- GitHub: the scope list comes from the `X-OAuth-Scopes` response header. An empty list or a list
  of only `read:` scopes is accepted as `read_only_verified`. Any other scope is rejected as
  `credential_write_scope_detected`. If the header is absent (fine-grained and installation tokens
  do not send it), the check cannot see the scopes. The connection is accepted only with an
  operator attestation, is recorded as `scope_undetectable_attested`, and carries a limitation.
  Whether a live response carries the header is probe P1 and is not verified live.
- GitLab: before the first read the adapter calls `GET /api/v4/personal_access_tokens/self`. Only
  `read_api`, `read_repository` and `read_user` are accepted. An unknown scope name is treated as
  write-capable. An inactive, revoked or expired token is rejected as
  `provider_credential_rejected`. If the endpoint answers 401, 403 or 404, or returns an empty
  scope list, nothing is verified, and the attestation is required (`credential_scope_unverified`).
  Whether each instance exposes this endpoint is probe P9 and is not verified live.
- After an adapter sees a write scope, it sends nothing further with that credential in the same
  assessment. The check is repeated at the start of every GitLab assessment.
- Attestation is the operator's statement. ZOGO cannot prove that an attested token is read-only.

#### Minimum permissions

Grant the least the adapter reads. These are the permissions the code needs, not a verified list
for any provider account.

| Provider                                           | Reads                                                                      | Minimum                                                                                                                                                                                                                                                                                                                                                                     |
| -------------------------------------------------- | -------------------------------------------------------------------------- | --------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| `github`                                           | Repository metadata, commits, Git trees, blobs, issues and rate limit      | A fine-grained token limited to the selected repositories with read-only Contents and Metadata, and read-only Issues if marker search is used; or a classic token with no scopes (public repositories only). Any classic scope that does not start with `read:`, including `repo` and `public_repo`, is rejected, so a classic token cannot read a private repository here. |
| `gitlab`                                           | Project, commits, repository tree and blobs, issues, token self-inspection | `read_api` or `read_repository` (add `read_user` only if required). Never `api` or `write_repository`.                                                                                                                                                                                                                                                                      |
| issue creation (`ZOGO_CLOUD_ISSUE_CREDENTIAL_REF`) | Creates an issue on approval                                               | A separate credential that can create issues. Do not reuse a read credential.                                                                                                                                                                                                                                                                                               |

#### GitLab instance allowlist (`ZOGO_CLOUD_GITLAB_BASE_URLS`)

`gitlab.com` is always available under the label `gitlab-com` and cannot be listed. Self-managed
instances are reachable only from this allowlist: comma-separated `label=https://host[/prefix]`,
at most 10 entries.

- A label matches `[a-z][a-z0-9-]{0,31}`, is unique, and is never `gitlab-com`.
- The URL has no query, fragment or user information, uses a DNS name (no IP address), and uses
  `https`. Path-prefix segments may hold letters, digits, `.`, `_` and `-`.
- In `local` and `test`, `http` is allowed only for `localhost` and `127.0.0.1`. In `staging` and
  `production` neither is allowed.
- A stored connection holds only the label. A request cannot supply a URL, and a label that is
  not in the allowlist is `provider_not_enabled`.

#### Address guard and private self-managed GitLab

Before every connection the client resolves the host once, checks every returned address, and
connects to a checked address. In `staging` and `production` the guard refuses loopback, private
(RFC 1918), unique-local, shared-address, documentation and benchmark ranges, link-local,
multicast and reserved ranges, and IPv4 addresses embedded in IPv6 forms. A refusal is
`provider_base_url_not_allowed` (HTTP 503), and no host or address appears in the response.
`local` and `test` refuse only the always-blocked ranges (unspecified, link-local, multicast,
reserved).

Consequence: a self-managed GitLab that resolves to a private address is not reachable in
`staging` or `production`. Publish it on an address outside those ranges, or do not connect it.
At startup in those environments the API resolves every allowlist host and `ZOGO_CLOUD_GIT_API_BASE_URL`,
refuses to start if one resolves to a blocked range, and logs a warning (variable name only) if a
host does not resolve. The guard narrows server-side request forgery but does not remove it (see
`docs/THREAT-MODEL.md`).

#### `local_checkout` is for development only

`local_checkout` reads a working copy on the API host. It is enabled only when `ZOGO_ENV` is
`local` or `test`; otherwise it is `provider_not_enabled`. `ZOGO_CLOUD_LOCAL_CHECKOUT_ROOT` is
rejected at startup unless `ZOGO_ENV` is `local` or `test`, so leave it and
`ZOGO_CLOUD_LOCAL_CHECKOUT_MAX_DEPTH` unset in `staging` and `production`. It never lists or opens `.env` files or the
excluded directories (`.git`, `node_modules`, `.venv` and similar), runs two fixed `git` commands (`rev-parse HEAD` and
`status --porcelain`) with a scrubbed environment, and returns no absolute paths. See
`docs/THREAT-MODEL.md` for the host-wide read.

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
| API           | `ZOGO_ENV`, `ZOGO_AUTH_MODE`, `ZOGO_OIDC_ISSUER`, `ZOGO_OIDC_AUDIENCE`, `ZOGO_OIDC_JWKS_URL`, `ZOGO_DATABASE_URL` (platform role), `ZOGO_DATABASE_URL_CLOUD`, `ZOGO_DATABASE_URL_HOME`, storage endpoint, bucket and per-app storage keys from `apps/<app>/domain/env.example`, model profile and provider key names from `.env.example` |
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
pnpm --filter @zogo/cloud-web build     # output: apps/zogo-cloud/web/dist
pnpm --filter @zogo/home-web build      # output: apps/zogo-home/web/dist
```

`pnpm build` at the repository root builds every workspace package. Build one app per deployment
with its own `VITE_*` values from `apps/<app>/.env.example`. `VITE_*` values are public: they hold
the API base URL and the app ID, never a credential. Do not set `VITE_ZOGO_AUTH_MODE=local-test`
in a hosted build.

`vite build` refuses `local-test` (and `local_test`) through the `guardAuthMode` plugin in `skeleton/packages/ui/vite`,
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
