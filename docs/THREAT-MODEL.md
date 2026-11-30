# ZOGO Threat Model (Initial)

## Assets
- User identities and sessions.
- Tenant data and uploaded documents.
- Integration credentials.
- Mission plans, tool calls and action receipts.
- Household sensor/device metadata.
- Cloud repository and security findings.

## Trust boundaries
- Browser ↔ API.
- API ↔ database/object storage.
- Mission worker ↔ model provider.
- Agent ↔ tool adapter / MCP server.
- ZOGO ↔ Git/CI/security/observability providers.
- ZOGO Home ↔ sensor/device integration.

## Threats and controls
| Threat | Controls |
|---|---|
| Cross-tenant data access | Server-derived tenant context, DB policies, negative tests |
| Prompt injection in repository/docs/logs | Treat retrieved text as untrusted data; tool policy is outside model control |
| Overprivileged agent | Tool allowlists, scoped credentials, deny-by-default |
| Unauthorized side effect | Policy revalidation, immutable approval, action hash |
| Duplicate side effect on retry | Idempotency key, action receipt, reconciliation state |
| Forged/stale evidence | Provenance, timestamps, checksums, fresh verification |
| Secret leakage | Secret store, redaction, no prompt/browser exposure |
| Malicious file/parser exploit | Size limits, type validation, sandboxed parser strategy, dependency updates |
| Model hallucination | Structured outputs, evidence IDs, deterministic checks |
| Unsafe home actuation | Simulator-first, explicit capability/approval, physical readback |

## Security review gates
- Before external integration credentials are accepted.
- Before any write-capable tool is enabled.
- Before real device actuation.
- Before public demo deployment.
- Before making claims about the demonstrated reliability of risk analyses.

## Agent runtime prompt-injection boundary

Retrieved documents, repository text, logs, tickets and tool output are untrusted data. The
runtime separates instructions from boundary-delimited untrusted segments. Delimiters reduce
prompt-injection risk but do not remove it. Allowlists, JSON schemas, policy evaluation,
budgets, tenant/app scoping and independent verification remain authoritative outside the model.

Write-capable tools and approval-mandatory tools do not execute inside an agent run. The
mission engine alone evaluates approval and policy, persists the action intent and idempotency
receipt, and verifies external state.

## ZOGO Home

ZOGO Home is simulator-only in the first scope. Structural controls are the defence: every
reading, incident, action and receipt carries `simulated = true`, the only provider is
`simulator`, `home_valve_close` requires approval and fenced execution, and readback verification
uses persisted fresh sensor readings rather than provider or model assertions. Prompt-injection
delimiters reduce model influence but do not remove the risk of hostile registry text or scenario
annotations.

No real device credential, real valve command or live household readback is implemented. A
simulated readback proves only simulated world state and must not be described as physical
containment.

## ZOGO Cloud

Cloud repository, issue and scan text is untrusted. Findings, graph edges, scores and remediations
are produced by deterministic code; model text is explanatory and citation-validated. Repository
credential values are never stored or placed in prompts. The GitHub provider is read-only and
remediation writes are limited to issue creation or a stored patch proposal, both approval-gated.

Fresh independent verification is required before `resolved_verified`. The seeded Cloud evidence
command reports fixture metrics only; it does not verify live GitHub or real-world breach rates.
