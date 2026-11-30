# Start Building ZOGO in Kiro IDE

Open the ZOGO repository root in Kiro IDE. Do not start by generating code from the entire README in one pass.

## First prompt to give Kiro

> You are building ZOGO, a reusable full-stack agentic application skeleton. Read `IDEA.md`, `SPEC.md`, `DESIGN.md`, `CLAUDE.md`, `TASKS.md`, all always-included `.kiro/steering/` files, and the relevant feature specs. Do not write application code yet.
>
> First perform a repository and specification audit:
> 1. Summarise the product boundaries and non-goals.
> 2. Identify contradictions, missing decisions, incompatible dependencies, risky assumptions and acceptance criteria that are not testable.
> 3. Verify current official documentation for the selected Strands SDK, Kiro configuration, framework versions and candidate hosting providers before pinning versions.
> 4. Propose a staged implementation plan that preserves the no-Docker requirement and the two distinct applications.
> 5. Identify the smallest vertical slice that proves authentication, tenant isolation, mission persistence, one real tool call, evidence capture and verification.
> 6. Update the relevant `.kiro/specs/*` files if a correction is necessary, explaining every material change.
>
> Do not claim a feature is implemented until code and tests demonstrate it. Do not silently substitute a simulated integration for a real one. Do not mark a mission successful without verification. Wait for my approval before implementing Phase 1.

## After the audit

Use Kiro Specs in this order:
1. `platform-foundation`
2. `mission-engine`
3. `agent-runtime`
4. `cloud-security`
5. `home-safety`
6. `reuse-validation`

For each spec:
- Review requirements and run Kiro's requirements analysis.
- Review design and task dependencies.
- Execute tasks in small dependency-aware batches.
- Run tests after each meaningful change.
- Update task status only when there is test or demonstration evidence.
- Do not parallelise tasks that modify the same database schema, shared interfaces or package boundaries.

## Important
Kiro is the development environment and spec/agent harness. ZOGO's deployed applications do not require Kiro at runtime. The runtime agent system is Strands Agents, not Kiro agents.
