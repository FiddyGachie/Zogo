---
inclusion: fileMatch
fileMatchPattern: ["skeleton/packages/agent-runtime/**/*", "skeleton/packages/mission-core/**/*", "apps/*/domain/**/*", "skeleton/worker/**/*"]
---
# Agent and Mission Design

A mission is a persisted, bounded unit of work. Agent definitions declare objective, schemas, model profile, tool allowlist, permissions, timeout, retry and usage budgets, and verification expectations.

Use Strands as the runtime SDK, not as a substitute for ZOGO's persistence, authorization, policy or verification layers.

Prefer deterministic workflow steps for known sequences. Delegate to agents only where interpretation or uncertain investigation is needed. Tool interfaces must be narrow and testable. Agent outputs must be structured and validated.

Mission success requires required verifiers to pass. An LLM response saying "done" is not proof.
