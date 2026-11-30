# ZOGO Acceptance Matrix

| ID | Requirement | Evidence required |
|---|---|---|
| Z-001 | Fresh clone reproducible without Docker | Clean setup transcript and CI |
| Z-002 | Authentication and tenant isolation | Positive and cross-tenant denial tests |
| Z-003 | Two independent applications | Separate URLs, deployments and data credentials |
| Z-004 | Mission durability | Restart/resume integration test |
| Z-005 | Tool least privilege | Denied tool invocation test |
| Z-006 | Approval gates | Unapproved action is blocked |
| Z-007 | Action idempotency | Duplicate request does not repeat side effect |
| Z-008 | Evidence provenance | Every finding links to source/locator |
| Z-009 | Verification truthfulness | Failed verifier prevents success |
| Z-010 | Predictive security | Seeded attack-path scenario with explainable risk factors |
| Z-011 | Home simulator honesty | Simulated state/action clearly labelled |
| Z-012 | Third-party reuse | Third app built without core edits |
| Z-013 | Model adapter portability | Second provider passes adapter contract tests |
| Z-014 | Observability | Mission traces/logs with correlation IDs and redaction |
| Z-015 | Security hygiene | Dependency/secret scan and security review report |

A requirement is accepted only with executable evidence. A screenshot or generated narrative alone is insufficient for behavior that can be tested.

## Mission-engine execution status

- Z-004, Z-006, Z-007, Z-008, Z-009: integration evidence is blocked locally because
  `ZOGO_TEST_DATABASE_URL` is unset.
- Z-014: unit evidence passed for mission/agent spans, correlation attributes, redacted payload
  overflow, and terminal-state logging.
