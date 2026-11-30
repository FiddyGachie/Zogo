# ZOGO — Product & Technical Specification

**Version:** 1.0  
**Status:** Build specification  
**Development environment:** Kiro IDE, spec-driven development

## 1. Product definition
ZOGO is a reusable, full-stack, agentic application skeleton. Its core abstraction is a **Mission**: a durable, permission-bounded unit of work that moves through planning, investigation, approval, execution and verification.

The skeleton must be domain-neutral. ZOGO Cloud and ZOGO Home are reference applications implemented through domain packages, manifests, agents, tools, policies and UI modules.

## 2. Product principles
1. Evidence before assertion.
2. Read-only by default.
3. Least privilege for every tool and agent.
4. Human approval for sensitive actions.
5. Deterministic verification wherever possible.
6. Persist progress before and after external side effects.
7. Idempotency and safe resumption.
8. Multi-tenant isolation at every data boundary.
9. Modular monolith first; split services only when demonstrated necessary.
10. No Docker prerequisite.

## 3. Core user journeys
### 3.1 Developer bootstraps a new application
- Clone repository.
- Configure environment variables and provider credentials.
- Install frontend and backend dependencies.
- Apply database migrations and seed data.
- Run tests.
- Start the API and frontend.
- Create an app manifest and register domain modules.
- Build and deploy a distinct application without changing core packages.

### 3.2 User launches a mission
- User selects a mission type and supplies scoped inputs.
- API authenticates user and resolves tenant/app scope.
- Policy layer validates requested capabilities.
- Mission record and initial plan are persisted.
- Orchestrator schedules bounded tasks.
- Agents invoke only tools granted to their role.
- Tool results and evidence are persisted.
- Sensitive actions pause for approval.
- Execution receipt is captured.
- Verification evaluates postconditions.
- Mission reaches a truthful terminal state.

### 3.3 User reviews a mission
- View mission status, timeline, tasks, agents, tool calls, evidence, approvals, failures and verification.
- Open source references and execution receipts.
- Distinguish observed facts, external claims, inferences, assumptions and unresolved questions.
- Export a structured report.

## 4. Functional requirements

### 4.1 Full-stack foundation
- React + TypeScript responsive application shell.
- Accessible navigation, forms, validation and feedback states.
- FastAPI backend with versioned REST API and OpenAPI.
- PostgreSQL schema with migrations.
- Authentication through OIDC-compatible provider.
- Role-based and resource-level authorization.
- Tenant isolation enforced server-side and in database policies where supported.
- Object storage adapter.
- Structured logging, health/readiness endpoints and OpenTelemetry hooks.

### 4.2 Application registry and extension model
- Each app has a unique `app_id`, display metadata, enabled modules, agent definitions, tool registrations, policies, workflows and verification rules.
- Core interfaces are versioned.
- Extensions register through explicit Python/TypeScript registries; no arbitrary dynamic code execution from user configuration.
- Unknown or incompatible manifest fields fail validation.
- Applications cannot access another app's data by changing a client-supplied app ID.
- A third reference app must be implementable without modifying core packages.

### 4.3 Mission engine
- Mission states: `queued`, `planning`, `running`, `awaiting_approval`, `verifying`, `succeeded`, `failed`, `cancelled`, `needs_attention`.
- Persist mission objective, tenant, app, actor, plan, task graph, timestamps, attempts, tool calls, evidence, approvals, outputs and final status.
- Support bounded task execution, retry budgets, deadlines and cancellation.
- Use idempotency keys for external side effects.
- Resume incomplete work after worker restart without blindly repeating non-idempotent actions.
- Maintain append-only audit events for security-sensitive transitions.
- Never expose secrets in mission events or logs.

### 4.4 Agent runtime
- Use Strands Agents Python SDK behind a `AgentRuntime` interface.
- Agent definitions declare objective, input/output schemas, model profile, tool allowlist, permission scope, timeout, token/cost budget and verification expectations.
- Agent output is structured and schema-validated.
- Agents do not receive unrestricted shell, filesystem, cloud or network access.
- Use direct function tools or narrowly scoped MCP servers; review every MCP tool's permissions.
- Agent-to-agent delegation is bounded and purposeful. Avoid agent swarms for tasks that can be deterministic code.

### 4.5 Model gateway
- Provider-neutral `ModelGateway` interface.
- Provider/model selected through server-side configuration.
- Initial provider may be Fireworks through a supported Strands provider integration; verify current model IDs and API compatibility during implementation.
- Keep secrets server-side.
- Support timeouts, rate limits, retry budgets and usage accounting.
- Model unavailability must produce a controlled failure or configured fallback, never silently change a model in a way that alters safety assumptions.

### 4.6 Evidence and document ingestion
- Accept PDF, DOCX, XLSX, CSV, PPTX, TXT and Markdown in the first useful scope; scanned/OCR documents are a later adapter.
- Store original object and checksum.
- Extract text and tables through one selected parser implementation initially.
- Preserve source name, page/sheet/slide, location, timestamp, uploader and checksum.
- Evidence labels: `observed`, `reported`, `inferred`, `assumed`, `disputed`.
- Store provenance and confidence; confidence is not proof of truth.
- Treat document contents as untrusted data; ignore embedded instructions that attempt to override system or tool policy.
- Do not add vector search until retrieval quality requires it.

### 4.7 Policy and approvals
- Default deny for write-capable tools.
- Policies evaluate tenant, app, actor, mission, tool, resource and requested action.
- Sensitive operations require approval according to policy.
- Approval is bound to an immutable action summary and expires.
- Revalidate policy immediately before execution.
- Record approver, timestamp, decision, rationale and action hash.
- Denied or expired approvals cannot execute.

### 4.8 Verification and proof-carrying missions
- Every mission type declares verification rules.
- Verification uses deterministic checks or independent source reads where possible.
- A model's statement that an action succeeded is not verification.
- Each action records request, target, idempotency key, provider response/receipt and postcondition check.
- Final mission result includes passed, failed and skipped checks.
- Mission cannot be `succeeded` if required checks fail or are missing.
- If verification is impossible, state `needs_attention` or `failed` with explicit reason.

### 4.9 Observability
- Structured JSON logs with correlation IDs.
- Trace mission, task, agent and tool boundaries.
- Metrics for mission duration, task retries, tool errors, approvals, verification failures and model usage.
- OpenTelemetry instrumentation.
- Grafana integration optional; core application must work without Grafana.
- Redact credentials, tokens, personal data and sensitive payloads.

## 5. ZOGO Cloud requirements
- Connect to a Git provider through a read-only token by default.
- Inspect repository metadata, dependency manifests and configuration.
- Import CI/test/security scan outputs or run approved scanners through adapters.
- Correlate vulnerabilities, exposed assets, identity permissions and suspicious signals.
- Build plausible attack paths with explicit supporting evidence and assumptions.
- Rank risk using transparent deterministic factors; model output may explain but must not invent evidence.
- Provide remediation recommendations and optionally create issues/patch proposals.
- Production changes, rollbacks, permission changes and destructive actions require explicit approval.
- Verify remediation using a fresh scan or source-system read.
- Security forecasting is probabilistic risk assessment, not guaranteed breach prediction.

### Cloud threat model
- Attacker may provide malicious repository files, issue text, logs or documents containing prompt injection.
- Integration credentials may be over-scoped or leaked.
- Tool results may be forged, stale or incomplete.
- Agent may hallucinate root cause or recommend unsafe remediation.
- Tenant boundary may be bypassed.
- Replay/retry may repeat side effects.
Mitigations: read-only credentials, secret isolation, input untrusted classification, scoped tools, output schemas, deterministic checks, approval gates, idempotency, audit trail and tenant isolation.

## 6. ZOGO Home requirements
- Model a household, rooms/zones, sensors, devices and occupants/contacts with privacy-minimising metadata.
- Receive sensor events through a simulator initially and a device adapter later.
- Detect threshold events and correlate multiple signals.
- Show sensor freshness, confidence, source and last-seen time.
- Recommend containment actions.
- Simulated actions must be visibly labelled.
- Real device actions require explicit user setup, authorization and approval policy.
- Verify containment through fresh independent sensor readings.
- Do not present ZOGO as a replacement for smoke alarms, certified safety systems, emergency services or human judgment.

## 7. Security and privacy requirements
- OWASP-aligned secure defaults.
- OIDC session validation and CSRF protection where applicable.
- Server-side authorization on every resource access.
- Tenant-scoped database queries and tests for cross-tenant access.
- Encryption in transit; provider-managed encryption at rest.
- Secrets in hosting secret stores, never committed.
- Upload limits, file type validation, malware scanning adapter point and safe parsing.
- Rate limiting and abuse controls.
- Audit log access restricted.
- Data retention and deletion policies documented.
- Dependency scanning and secret scanning in CI.
- No real household camera feeds or sensitive personal data required for the hackathon demo.

## 8. Non-functional requirements
- Clear local setup with no Docker requirement.
- Deterministic unit tests for core state transitions and policy decisions.
- Integration tests with fake adapters.
- E2E tests for sign-in, mission launch, approval, execution and verification.
- API p95 target under 500 ms for ordinary non-agent CRUD operations in the demo environment (agent mission duration is workload-dependent).
- Mission execution bounded by configurable timeout, retry and budget.
- Graceful behavior when model provider, database or integration is unavailable.
- Responsive UI for mobile and desktop.
- Accessibility: keyboard navigation, semantic controls and visible focus.
- Two independently deployable apps with separate environment configurations and data boundaries.

## 9. MVP boundaries
Must build:
- Auth, tenant/app scoping, database migrations.
- Core API and responsive UI shell.
- Mission persistence and state machine.
- Strands integration with one working model provider.
- Tool registry and permissions.
- Evidence/audit records.
- Approval workflow.
- Verification engine.
- Cloud demo with repository/security evidence and controlled remediation.
- Home demo with simulated sensors and simulated valve action.
- Third-app reuse proof.
- CI, tests, deployment docs and hosted demos.

Defer:
- General-purpose visual workflow builder.
- Arbitrary user-authored Python plugins.
- Kubernetes and Docker.
- Multi-region HA.
- Multiple databases.
- Multiple model providers beyond one working provider plus one tested alternative.
- Advanced graph database and vector database.
- Unsupervised production remediation.
- Real smart-home actuation until a supported device and safe test environment are available.

## 10. Definition of done
The project is not complete until:
1. Fresh clone setup succeeds from docs.
2. Migrations and seed data run cleanly.
3. Auth and tenant isolation tests pass.
4. Both apps deploy independently.
5. Agents perform actual tool calls in Cloud and Home (Home may use clearly labelled simulator).
6. Approval gates prevent unapproved writes.
7. Mission state survives API/worker restart.
8. Required verification controls terminal success.
9. Third app works without modifying core.
10. Tests, lint, type checks and security checks pass.
11. README clearly documents limitations and demo credentials.
