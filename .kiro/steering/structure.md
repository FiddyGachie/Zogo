---
inclusion: always
---
# Repository Structure and Boundaries

- `apps/` contains separately deployable frontends.
- `services/api/` contains the HTTP application.
- `workers/` contains mission execution entrypoints.
- `packages/` contains reusable technical capabilities.
- `domains/cloud/` and `domains/home/` contain domain-specific policies, agents, tools, workflows and verifiers.
- `migrations/` contains database migrations.
- `tests/` contains unit, integration, contract and E2E tests.
- `.kiro/` contains committed Kiro project instructions and specs.

Keep business logic out of UI components and route handlers. Use service/domain functions and repository interfaces. Do not duplicate core code between applications.
