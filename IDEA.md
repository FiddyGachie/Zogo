# ZOGO — Product Idea

## One-line description
ZOGO is a reusable full-stack foundation for building applications in which AI agents perform bounded real-world work and return verifiable outcomes.

## The problem
Most application starters provide UI, authentication, database and API scaffolding. Most agent frameworks provide agent loops, tools and orchestration. Developers still have to assemble the application lifecycle around them: tenant isolation, mission persistence, permissions, approvals, evidence provenance, deterministic verification, integrations, auditability, deployment and product-specific UX.

ZOGO packages those foundations behind a small set of stable contracts so developers can build domain applications without rewriting the operational core.

## The product promise
Build an application whose agents can:
1. Receive a bounded mission.
2. Plan work and declare dependencies.
3. Use explicitly granted tools.
4. Persist progress and evidence.
5. Request approval for sensitive actions.
6. Execute permitted work.
7. Verify the actual external outcome.
8. Produce an auditable result and resume safely after interruption.

## What makes ZOGO distinct
ZOGO is not claiming that agents, multi-agent workflows, model switching, document ingestion or observability are individually novel. Its intended differentiation is the integrated, reusable application architecture around **proof-carrying missions**: every mission has a durable execution record, evidence provenance, policy decisions, action receipts and explicit verification results.

The claim must be proven by:
- Two materially different reference applications.
- A third sample application built without modifying ZOGO core.
- Real tool execution and independent verification.
- Reproducible setup, tests and deployment instructions.

## Reference applications

### ZOGO Cloud
A software and infrastructure reliability application. It connects to repositories, CI systems, security scanners and observability sources. It investigates failures and security exposure, correlates signals, ranks plausible attack paths, recommends mitigations and coordinates approved recovery.

Initial demo scope:
- Connect a public/demo Git repository.
- Inspect repository metadata and dependency manifests.
- Import or run a dependency/security scan through a documented integration.
- Read deployment/test results from a controlled source.
- Analyse a seeded vulnerable configuration and synthetic suspicious signals.
- Produce an evidence-backed risk assessment and remediation plan.
- Execute only safe, explicitly approved demo actions.
- Verify the post-action state.

### ZOGO Home
A household hazard investigation and response application. It receives sensor events, investigates affected zones and proposes or performs authorised containment through device adapters.

Initial demo scope:
- Simulated leak, smoke/temperature and power anomaly sensors.
- Household/room model and device registry.
- Correlation and severity assessment.
- Simulated valve or power-isolation action.
- Human approval and action audit.
- Verification against subsequent sensor readings.

Simulation must be clearly labelled. Do not imply a simulated device action physically protected a real home.

## Target users
- Developers building agentic applications.
- Small product teams that need a production-minded full-stack starting point.
- Operators who need auditable automation.
- Organisations building domain-specific investigation and response products.

## Non-goals
- A general-purpose agent marketplace in the MVP.
- A new foundation model or agent SDK.
- A universal no-code workflow builder.
- Guaranteed prediction of future cyberattacks.
- Unsupervised destructive actions.
- Kubernetes, Docker or a microservice-per-module architecture.
- Replacing specialist security tools, emergency services or human operators.

## Success criteria
ZOGO succeeds when a developer can create a third domain application using documented extension points and configuration, without editing ZOGO core, while retaining authentication, tenant isolation, mission execution, evidence, policy enforcement, verification, tests and deployment patterns.
