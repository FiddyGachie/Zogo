# ZOGO — System Design

## 1. Architecture decision
Use a **modular monolith plus a bounded agent worker** initially. The web API, mission domain, policy engine, evidence store and application registry are modular packages. A worker process executes long-running agent missions. They may deploy as separate processes from the same Python codebase, avoiding a premature microservice estate.

The frontends are separate Vite applications. Cloud and Home use shared UI/core packages but have separate app manifests, routes, branding, environment variables and data boundaries.

## 2. Logical architecture

```text
ZOGO Cloud UI                 ZOGO Home UI
      |                             |
      +----------- HTTPS API -------+
                     |
              FastAPI gateway
                     |
       AuthN / Tenant / App Context
                     |
          Application Registry
                     |
              Mission API
                     |
       PostgreSQL mission store
                     |
              Mission Worker
                     |
          Strands Agent Runtime
          /        |          \
      Tools     ModelGateway   Evidence
       |            |             |
 Git/CI/Scanner   Fireworks    Object Store
 Grafana/API      (initial)    + PostgreSQL
       |
 Policy Engine -> Approval Service -> Action Executor
                                      |
                                External systems
                                      |
                                Verification
```

## 3. Repository layout

```text
zogo/
├── .kiro/
│   ├── steering/
│   ├── specs/
│   ├── hooks/
│   └── agents/
├── apps/
│   ├── cloud-web/
│   └── home-web/
├── services/
│   └── api/
├── workers/
│   └── mission-worker/
├── packages/
│   ├── contracts/
│   ├── mission-core/
│   ├── policy/
│   ├── evidence/
│   ├── agent-runtime/
│   ├── model-gateway/
│   ├── integrations/
│   ├── observability/
│   └── ui/
├── domains/
│   ├── cloud/
│   └── home/
├── migrations/
├── tests/
│   ├── unit/
│   ├── integration/
│   ├── contract/
│   └── e2e/
├── docs/
├── scripts/
├── .env.example
├── pyproject.toml
├── package.json
├── pnpm-workspace.yaml
├── SPEC.md
├── DESIGN.md
├── CLAUDE.md
├── IDEA.md
├── TASKS.md
└── README.md
```

Keep package boundaries logical. Do not create a separate deployed service for every package.

## 4. Runtime technology
- Frontend: React, TypeScript, Vite, TanStack Router or React Router, TanStack Query, Zod, accessible component primitives.
- Backend: Python 3.12+ (confirm supported version against selected Strands release), FastAPI, Pydantic v2.
- Agent runtime: Strands Agents Python SDK.
- Database: PostgreSQL with Alembic migrations and SQLAlchemy 2.x or SQLModel (choose one, do not mix patterns).
- Auth: OIDC provider adapter; Supabase Auth as first reference.
- Storage: S3-compatible adapter; Supabase Storage as first reference.
- Tests: pytest, Vitest, Playwright; contract tests for adapters.
- Observability: OpenTelemetry SDK and OTLP exporter.
- Package management: pnpm for JS, uv for Python.
- No Docker requirement.

Pin versions in lockfiles after Kiro verifies compatibility. Do not invent or hardcode stale model IDs. Record tested versions in `docs/compatibility.md`.

## 5. Core domain model

### Tenant and app
- `tenant`: organisation boundary.
- `application`: registered domain application.
- `membership`: user-to-tenant role.
- `app_installation`: enabled app modules and configuration, secrets referenced by secret-store key only.

### Mission
- `mission`: objective, app, tenant, actor, state, idempotency key, timestamps, summary.
- `mission_task`: task graph node, dependency IDs, status, attempt count, input/output references.
- `agent_run`: agent identity, model profile, start/end, token/usage metadata, outcome.
- `tool_invocation`: tool name/version, input hash, redacted input summary, result reference, status, duration.
- `evidence_item`: source, locator, checksum, classification, freshness, confidence, content reference.
- `approval`: action hash, requester, approver, status, expiry, rationale.
- `action_receipt`: target system, operation, idempotency key, provider receipt, result.
- `verification_check`: rule, expected state, observed state, result, evidence references.
- `audit_event`: append-only security-relevant event.

Every tenant-owned row carries `tenant_id`; app-specific rows also carry `app_id`. Enforce tenant scope in repository layer and database policies where supported.

## 6. Key interfaces (conceptual contracts)

```python
class AgentRuntime(Protocol):
    async def execute(self, request: AgentRequest) -> AgentResult: ...


class ModelGateway(Protocol):
    async def generate(self, request: ModelRequest) -> ModelResponse: ...


class ToolAdapter(Protocol):
    name: str
    input_schema: dict
    output_schema: dict
    permissions: set[str]

    async def execute(self, context: ToolContext, payload: dict) -> ToolResult: ...


class PolicyEvaluator(Protocol):
    async def authorize(self, context: ActionContext) -> PolicyDecision: ...


class EvidenceSource(Protocol):
    async def collect(self, query: EvidenceQuery) -> list[EvidenceItem]: ...


class Verifier(Protocol):
    async def verify(self, context: VerificationContext) -> VerificationResult: ...
```

These are design contracts. Kiro should refine types and error models before implementation.

## 7. Mission lifecycle

```text
QUEUED -> PLANNING -> RUNNING -> VERIFYING -> SUCCEEDED
                         |           |
                         |           +-> FAILED / NEEDS_ATTENTION
                         |
                         +-> AWAITING_APPROVAL -> RUNNING
                         |
                         +-> FAILED / CANCELLED
```

- State transitions are validated in one domain service.
- Persist state before dispatching external work.
- Use an outbox or equivalent durable dispatch record to avoid DB/queue dual-write loss.
- A worker claims work with lease/heartbeat.
- Task attempts are bounded.
- External writes require idempotency keys and action receipts.
- On restart, expired leases are reclaimed and only safe-to-retry tasks resume.
- Do not automatically retry an operation with uncertain side effects; move it to `needs_attention` for reconciliation.

## 8. Proof-carrying mission result
A final mission result contains:
- Mission objective and scope.
- Plan and task graph.
- Evidence register with source locators.
- Tool invocation summaries.
- Policy decisions and approvals.
- Actions attempted and provider receipts.
- Verification checks and results.
- Uncertainties, assumptions and unresolved items.
- Final state and recommendation.

A model-generated narrative is not the source of truth. Structured records and external receipts are.

## 9. Security intelligence design (Cloud)
- Ingest repository, dependency, CI and telemetry facts through adapters.
- Normalise assets, identities, vulnerabilities, exposures and observations.
- Build an attack-path graph from explicit relationships.
- Score risk using transparent factors such as exposure, exploitability evidence, privilege, asset criticality and confidence.
- Keep time and freshness on every signal.
- Separate confirmed facts from inferred edges.
- A language model may explain and prioritise but cannot fabricate graph edges or CVE facts.
- Forecast output includes scenario, evidence, assumptions, time horizon, confidence and recommended controls.
- Evaluate using seeded scenarios and false-positive/false-negative reporting.

## 10. Home design
- Event simulator publishes timestamped readings with source/device IDs.
- Rules engine handles deterministic thresholds.
- Correlation agent investigates multi-signal events.
- Device adapter exposes narrowly scoped actions.
- Simulator action provider is default for demo.
- A real device provider must implement explicit capability discovery, authentication, approval, action receipt and post-action readback.
- UI displays `SIMULATED` prominently for simulated events/actions.

## 11. API outline
- `GET /api/v1/health`
- `GET /api/v1/me`
- `GET /api/v1/apps`
- `POST /api/v1/missions`
- `GET /api/v1/missions/{mission_id}`
- `GET /api/v1/missions/{mission_id}/events`
- `POST /api/v1/missions/{mission_id}/cancel`
- `POST /api/v1/approvals/{approval_id}/decision`
- `GET /api/v1/missions/{mission_id}/evidence`
- `GET /api/v1/missions/{mission_id}/report`

All endpoints require authentication except health. Tenant/app context is resolved server-side, never trusted from an arbitrary client-supplied ID.

## 12. Deployment topology
- `cloud-web`: independent static frontend deployment.
- `home-web`: independent static frontend deployment.
- `api`: managed Python web service.
- `worker`: managed Python background process if provider supports it; otherwise a bounded job execution mechanism with durable state.
- Separate database projects or rigorously isolated schemas/roles for Cloud and Home during hackathon.
- Separate object-storage prefixes/buckets and credentials.
- Separate environment secrets.
- CI deploys each frontend independently and backend/worker after tests.
- Hosting free tiers are not guaranteed; verify quotas, sleep behavior, persistent process support, egress, build limits and billing before selecting providers.

## 13. Architecture decisions
- Do not use Docker as a prerequisite.
- Do not introduce Kubernetes.
- Do not use multiple databases.
- Do not make Grafana mandatory.
- Do not create an independent microservice for each module.
- Do not support arbitrary untrusted plugin code.
- Keep one initial model provider working; prove adapter replacement with a second provider before claiming portability.
