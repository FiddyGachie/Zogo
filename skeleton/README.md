# ZOGO skeleton

The skeleton is the shared core that every ZOGO application runs on. The applications in
[`apps/`](../apps/) register into it through the `zogo.apps` entry point group; the skeleton never
imports an application package. `scripts/validate_workspace.py` and
`scripts/check_import_boundaries.py` fail if skeleton code imports application code.

| Folder | Package | What it holds |
| --- | --- | --- |
| `api/` | `zogo-api` (`zogo_api`) | FastAPI HTTP application (`zogo_api.main:create_app_from_env`, port 8001 locally) and the composition root `app_modules.py`. |
| `worker/` | `zogo-mission-worker` (`zogo_worker`) | Mission worker: claims missions with a lease, runs tasks and verifies results. Console script `zogo-mission-worker`. |
| `migrations/` | | Root Alembic tree (`alembic.ini` at the repository root points here). It holds the `platform` and mission engine revisions and, today, the Cloud (`cloud_security_*`) and Home (`home_safety_*`) revisions. Status Desk keeps its own tree in `apps/status-desk/domain/`. |
| `packages/platform_core/` | `zogo-platform-core` | Auth adapter, request context, tenant resolution, database engine and guards, app registry and manifest validation, settings, seed. |
| `packages/mission-core/` | `zogo-mission-core` | Mission state machine, task graph, scheduler, approvals, action receipts, evidence service, verification engine, tool registry. |
| `packages/policy/` | `zogo-policy` | Deterministic, deny-by-default policy evaluation. |
| `packages/evidence/` | `zogo-evidence` | Evidence ingestion and provenance helpers. |
| `packages/agent-runtime/` | `zogo-agent-runtime` | `AgentRuntime` interface, tool broker, output validation and the Strands adapter (the only place Strands is imported). |
| `packages/model-gateway/` | `zogo-model-gateway` | Provider-neutral `ModelGateway` interface, fake gateway, retry and rate limiting, provider adapters. |
| `packages/observability/` | `zogo-observability` | Correlation ids, redaction, OpenTelemetry hooks. |
| `packages/contracts/` | `@zogo/contracts` | TypeScript API contracts shared by the frontends. |
| `packages/ui/` | `@zogo/ui` | Shared React shell: sign-in, tenant picker, app switcher, layout, tokens and styles. See [packages/ui/README.md](packages/ui/README.md). |
| `template/` | | Unrendered scaffold for a new app, used by `scripts/new_app.py`. It contains `{{...}}` tokens, so it is excluded from the uv workspace, ruff and mypy. |

## How the pieces are wired

- The Python packages, `api/` and `worker/` are members of the uv workspace in the root
  `pyproject.toml`, next to every `apps/*/domain`. `uv sync --all-packages` installs them.
- `contracts/` and `ui/` are pnpm workspace packages (`pnpm-workspace.yaml`); app frontends depend
  on them with `workspace:*`.
- Run commands from the repository root. Setup and the local stack are in
  [QUICK_START.md](../QUICK_START.md); architecture and conventions are in
  [DEVELOPERS.md](../DEVELOPERS.md).

## Adding an application

Scaffold a new domain package from `template/` into its own app folder:

```text
uv run python scripts/new_app.py --app-id my_app --title "My App" --out apps/my-app/domain
```

Then follow [docs/NEW-DOMAIN-GUIDE.md](../docs/NEW-DOMAIN-GUIDE.md). A new app adds files under
`apps/my-app/` (and its own tests and docs) and changes nothing in `skeleton/`.
