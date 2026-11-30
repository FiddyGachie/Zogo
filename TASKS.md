# ZOGO Build Roadmap

This is the top-level sequence. Detailed tasks live in `.kiro/specs/*/tasks.md`.

## Phase 0 — Repository and Kiro setup
- [ ] Create repository structure and package manifests.
- [ ] Commit `.kiro/steering`, `.kiro/specs`, `.kiro/hooks`, `.kiro/agents`.
- [ ] Configure formatting, linting, type checking and CI.
- [ ] Add `.env.example`, secret policy and local setup documentation.
- [ ] Confirm Python, Node and Strands compatibility; pin versions.

## Phase 1 — Full-stack foundation
- [ ] Create React/TypeScript application shell.
- [ ] Create FastAPI service and OpenAPI contract.
- [ ] Add PostgreSQL models and Alembic migrations.
- [ ] Add OIDC auth adapter and local test auth strategy.
- [ ] Implement tenant membership, roles and authorization.
- [ ] Add object storage adapter.
- [ ] Add health/readiness, structured logs and correlation IDs.

## Phase 2 — Reusable core
- [ ] Implement app manifest schema and registry.
- [ ] Implement mission state machine and persistence.
- [ ] Implement task dependency model and worker claim/lease.
- [ ] Implement tool registry and permission declarations.
- [ ] Implement policy evaluator and approval records.
- [ ] Implement evidence and audit event stores.
- [ ] Implement verification engine.
- [ ] Add mission timeline and report UI.

## Phase 3 — Agent runtime
- [ ] Integrate Strands Python SDK.
- [ ] Implement provider-neutral model gateway.
- [ ] Configure one working inference provider.
- [ ] Implement structured agent definitions and output validation.
- [ ] Implement bounded orchestration, retries, timeouts and usage budgets.
- [ ] Add fake model/runtime tests.
- [ ] Demonstrate provider adapter replacement with a second provider.

## Phase 4 — ZOGO Cloud
- [ ] Implement Git repository read-only adapter.
- [ ] Implement dependency/security scan import or scanner adapter.
- [ ] Implement asset/vulnerability/exposure data model.
- [ ] Implement evidence-backed attack-path analysis.
- [ ] Implement transparent risk scoring and forecast report.
- [ ] Implement approved remediation proposal/action.
- [ ] Implement fresh-state verification.
- [ ] Seed a reproducible security scenario and evaluate expected findings.

## Phase 5 — ZOGO Home
- [ ] Implement household, room, sensor and device models.
- [ ] Implement sensor event simulator.
- [ ] Implement deterministic threshold and correlation logic.
- [ ] Implement hazard investigation agent.
- [ ] Implement simulated valve/device action.
- [ ] Implement approval and action receipt.
- [ ] Implement independent sensor readback verification.
- [ ] Label all simulated events/actions clearly.

## Phase 6 — Reuse proof
- [ ] Create a third minimal application using manifest and extension contracts.
- [ ] Confirm no edits to ZOGO core are needed.
- [ ] Document extension authoring guide.
- [ ] Add compatibility/contract tests.
- [ ] Publish sample app template.

## Phase 7 — Security, testing and deployment
- [ ] Unit tests for state machine, policy and risk scoring.
- [ ] Integration tests for database, auth, storage and adapters.
- [ ] E2E tests for both reference apps.
- [ ] Tenant isolation and authorization negative tests.
- [ ] Prompt-injection and malicious document tests.
- [ ] Dependency and secret scanning.
- [ ] Deploy Cloud and Home independently.
- [ ] Verify worker restart/resumption behavior.
- [ ] Add observability dashboards and alerts.
- [ ] Prepare reproducible demo scenarios and limitations.

## Release gate
Do not call ZOGO complete until all required acceptance tests in `.kiro/specs/reuse-validation/` pass and both hosted applications are independently usable.

## Phase-to-spec mapping and execution order

The phases above are the product-level sequence. Each phase is implemented by the detailed task lists under `.kiro/specs/<spec>/tasks.md`. Those lists are the source of truth; a phase checkbox here is ticked only when every mapped spec task is done with executed test evidence.

| Phase | Primary spec | Supporting specs | Notes |
|---|---|---|---|
| 0. Repository and Kiro setup | `platform-foundation` | `reuse-validation` (CI, scanning) | Monorepo, pnpm and uv, `.env.example`, CI skeleton, `docs/compatibility.md` |
| 1. Full-stack foundation | `platform-foundation` | none | Auth adapter, tenant context, repositories, forced RLS, manifest registry, `zogo.apps` loader, health, logging, OpenTelemetry hooks, storage adapter |
| 2. Reusable core | `mission-engine` | `platform-foundation` | State machine, leases and outbox, tool registry, approvals, evidence, audit, verification, mission UI |
| 3. Agent runtime | `agent-runtime` | `mission-engine` | Fake runtime and gateway first; Strands only after compatibility probes pass; contract-level portability claim |
| 4. ZOGO Cloud | `cloud-security` | `agent-runtime`, `mission-engine` | Seeded scenario and evaluation thresholds |
| 5. ZOGO Home | `home-safety` | `agent-runtime`, `mission-engine` | Simulator only; every record and action labelled simulated |
| 6. Reuse proof | `reuse-validation` | all | Third app (Status Desk) with zero core edits |
| 7. Security, testing and deployment | `reuse-validation` | all | Evidence register, release gate, hosted verification |

Acceptance IDs from `docs/ACCEPTANCE-MATRIX.md` are owned as follows: Z-001, Z-002, Z-003 (data boundary), Z-014 and Z-015 in `platform-foundation`; Z-004 to Z-009 in `mission-engine` and `agent-runtime`; Z-010 in `cloud-security`; Z-011 in `home-safety`; Z-012, Z-013 and the aggregate evidence for all Z items in `reuse-validation`.

### Execution order

1. `platform-foundation`
2. `mission-engine`
3. `agent-runtime`
4. `cloud-security`
5. `home-safety`
6. `reuse-validation`

Run tasks in the dependency waves defined in each spec's `tasks.md`. Do not run tasks in parallel when they modify the same database migration, shared interface or package boundary. Specs 4 and 5 depend on specs 1 to 3 and may be interleaved only at spec level, not within a shared migration.

### Rules for ticking tasks

- Tick a task only with executed test or demonstration evidence.
- Update the spec when implementation changes it, before ticking the dependent task.
- Compatibility facts (Strands, Python, provider model IDs, hosting quotas) are recorded only after being verified, with date and source.

### Human-verified items that must not be invented

- CI action commit SHAs (`docs/ci-action-pins.md`).
- Hosting quotas and pricing (`docs/hosting-matrix.md`).
- Live model-provider results (portability stays at contract level until recorded).
- Strands probe results (C1 to C8), before Strands is pinned.
