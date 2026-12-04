---
inclusion: always
---

# Repository Structure and Boundaries

The repository has two top-level code folders: `apps/` (one folder per application) and `skeleton/` (the shared core).

- `apps/<app>/` contains one application: `README.md`, `web/` and, for apps with a backend, `domain/`.
  - `apps/zogo-cloud/` is ZOGO Cloud; `apps/zogo-home/` is ZOGO Home; `apps/status-desk/` is the third-app reuse proof; `apps/portal/` is the static homepage (`web/` only).
  - `apps/<app>/web/` contains the app's separately deployable frontend.
  - `apps/<app>/domain/` contains the app's domain-specific policies, agents, tools, workflows, verifiers, manifest and settings.
- `skeleton/api/` contains the HTTP application.
- `skeleton/worker/` contains the mission execution entrypoint.
- `skeleton/packages/` contains reusable technical capabilities (Python packages plus `@zogo/contracts` and `@zogo/ui`).
- `skeleton/migrations/` contains the root database migrations. An app with its own Alembic tree keeps it in `apps/<app>/domain/`.
- `skeleton/template/` contains the unrendered app scaffold used by `scripts/new_app.py`.
- `tests/` contains unit, integration, contract and E2E tests.
- `scripts/`, `docs/` and `config/` stay at the repository root.
- `.kiro/` contains committed Kiro project instructions and specs.

Keep business logic out of UI components and route handlers. Use service/domain functions and repository interfaces. Do not duplicate core code between applications. Skeleton code must not import application code, and one app must not import another app.
