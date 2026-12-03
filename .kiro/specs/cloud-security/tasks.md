# Implementation Plan: Cloud Security Intelligence

## Overview

This plan implements `requirements.md` and `design.md` of the cloud-security spec. All Cloud code goes in `domains/cloud/` (Python, uv, pytest, Hypothesis) and `apps/cloud-web/` (React, TypeScript, Vite, pnpm, Vitest, Playwright). Tasks are ordered by dependency: skeleton and static checks, migration (tables, RLS, grants, triggers), models and repositories, secret detector, Git adapter and demo fixture, parsers, scan importers, evidence and normaliser, rule catalog and ingest, graph, scorer, forecast and claims guard, citation validator and agent, remediation, verifiers, mission types, API, web UI, seeded evaluation, negative security tests, and docs and evidence checks.

### Prerequisites

The specs `.kiro/specs/platform-foundation`, `.kiro/specs/mission-engine` and `.kiro/specs/agent-runtime` are prerequisites. Their code must exist and pass its own tests before the tasks that use it start: `Request_Context`, `scoped_transaction`, `TenantRepository`, `Error_Envelope`, `Redactor`, `Storage_Adapter`, the tenant-table registry, `MissionService`, `EvidenceService`, `ActionExecutor`, `PolicyEvaluator`, `WorkerRunner`, `ToolBroker`, `Tool_Registry`, `AgentRegistry`, `AgentRuntime`, `FakeRuntime`, `FakeModelGateway` and `Stub_Provider_Server`. Tasks must not re-implement these. Cloud code only registers into them. The amended upstream mechanisms must also exist before the tasks that use them start: mission-engine Requirements 25 to 29 (`approval_mandatory`, Terminal_Hooks, FencedTxFactory, agent run persistence, Identity_Key), agent-runtime Requirement 7 criteria 10 to 15 and Requirement 9 criteria 16 to 21, and the platform-foundation entry-point loader (Requirement 8 criteria 17 to 21) and per-app naming function (Requirement 9 criteria 10 and 11). Cloud registers through its own `zogo.apps` entry point and does not edit `services/api/app_modules.py`, which stays in the platform only for apps that are not yet migrated to entry points (platform-foundation Requirement 8 criterion 20).

### Honesty constraints

- ZOGO Cloud imports scan files (SARIF, `pip-audit` JSON, `npm audit` JSON). No task adds a scanner integration, and no document or UI text may claim one (Requirement 7.16).
- The `github` and `gitlab` providers are tested against the Stub_Provider_Server and recorded or synthetic fixtures. No live check has been run. No task, document or UI text may say a provider is "verified against the live service" until the opt-in Live_Tests have written an evidence file with `result` equal to `passed` for that provider and the claim gate accepts it (Requirements 23.11, 29.8, 29.9, 29.11). Fixtures that are not recorded from real tool output must be labelled synthetic in `docs/compatibility.md`.
- The self-assessment script imports results produced by tools the developer runs (`pip-audit`, `pnpm audit`, `ruff`). ZOGO Cloud runs no scanner, and the script never creates an advisory identifier of its own (Requirement 31).
- `local_checkout` is a development-only provider. It exists only WHERE `ZOGO_ENV` is `local` or `test`, and a simulated or local read is never described as a real-provider result (Requirement 30).
- Forecasts are ordinal risk scenarios and never a prediction (Requirements 13.4, 13.8).
- No task is marked complete without executed test evidence (Requirement 23.12).

### Resolved design decisions

All 13 decisions of the Resolved Decisions section of `design.md` are accepted, with D11 and D13 amended. D1 (mandatory approval), D2 (Terminal_Hooks) and D3 (FencedTxFactory) are specified in mission-engine Requirements 25, 26 and 27, so the tasks use them directly. D14 to D18 (live-test inputs, GitLab scope detection, self-managed GitLab addresses, `local_checkout` and `.env`, self-assessment boundary) are proposed by the architect and await owner acceptance. Tasks 35.1 to 35.4 are blocked on owner-provided repositories and credential reference names (D14). See the Notes section for the table, the conflicts and the open questions.

## Tasks

- [x] 1. Domain skeleton, manifest and static boundary checks
  - [x] 1.1 Create the `domains/cloud/zogo_cloud` package skeleton, settings and manifest stub
    - Create the directory layout of the design (providers, ingest, scans, rules, evidence, graph, risk, forecast, agent, remediation, verifiers, missions, report, repositories, services, routes, evaluation)
    - Implement `CloudSettings` with every variable of the Requirement 23 table, range validation, fail-fast startup and per-variable log records that omit values
    - Validate `ZOGO_CLOUD_SECRET_FINGERPRINT_KEY` (base64, at least 32 bytes) and register it with the Redactor
    - Add all variables to `.env.example` with placeholders
    - Create `manifest.py` exporting the six module names `cloud_routes`, `cloud_tools`, `cloud_mission_types`, `cloud_agents`, `cloud_verifiers`, `cloud_policies` and the `cloud` App_Manifest with `storage_prefix` `cloud/`
    - Create `domains/cloud/pyproject.toml` declaring the entry point `cloud = "zogo_cloud.app:get_app"` in the group `zogo.apps`, and `zogo_cloud/app.py` whose `get_app()` returns the App_Definition (manifest plus Module_Allowlist)
    - Read `ZOGO_DATABASE_URL_CLOUD`, `ZOGO_STORAGE_ACCESS_KEY_CLOUD` and `ZOGO_STORAGE_SECRET_KEY_CLOUD` through the platform naming function and list them in `.env.example`
    - Add unit tests for settings ranges, missing key exit, `.env.example` completeness, App_Registry resolution of the six names, `load_apps` discovery of `cloud` with no Cloud entry in `services/api/app_modules.py`, exit on an invalid definition and exit on a missing per-app variable
    - _Requirements: 1.1, 1.5, 1.6, 1.11, 1.12, 1.13, 8.4, 8.5, 23.1, 23.2, 23.14_

  - [x] 1.2 Implement static boundary checks C1 to C7, C9 and C10 in `scripts/validate_workspace.py`
    - Add `scripts/cloud_core_allowlist.txt` (migration file only)
    - Implement C1 (no import or mention of `domains.cloud` or `zogo_cloud` under `packages/`, `workers/` or `services/api/`, including `services/api/app_modules.py`), C2 (Cloud identifiers in `packages/` and `workers/`), C3 (forbidden imports in `domains/cloud/` and `apps/cloud-web/`), C4 (no `eval`, `exec`, `import_module`, `__import__`), C5 (non-GET methods only in `github_issue_writer.py` and `local_fixture.py`), C6 (routes import no database session), C7 (banned phrases and scanner phrases in docs and README)
    - Implement C9 (`domains/cloud/pyproject.toml` declares exactly one entry point, in the group `zogo.apps`) and C10 (`fenced_tx_factory` referenced only in files named in `scripts/cloud_fenced_tx_allowlist.txt`, which lists only modules under `domains/cloud/zogo_cloud/repositories/`)
    - C8 and C11 (Tool_Registry and OpenAPI enumeration, including the `approval_mandatory` and `db_writing` flags) are wired in task 19.3, because they need the registries
    - Each check prints the offending path and exits non-zero
    - _Requirements: 1.2, 1.3, 1.4, 1.10, 1.11, 1.15, 7.16, 17.11, 20.14, 22.18_

  - [x]\* 1.3 Write tests for the static checks
    - One failing fixture and one passing fixture for each of C1 to C7, C9 and C10 in `tests/unit/test_cloud_boundaries.py`
    - _Requirements: 1.2, 1.3, 1.4, 1.10, 1.11, 1.15, 7.16, 17.11, 20.14_

- [ ] 2. `app_cloud` migration, RLS, grants and triggers
  - [ ] 2.1 Create Alembic revision `cloud_security_0001` with tables, constraints and indexes
    - Depends on the agent-runtime head revision
    - Create every Cloud_Entity table of the design in schema `app_cloud` with `tenant_id`, `app_id` CHECK equal to `cloud`, `correlation_id`, composite unique keys, composite foreign keys on (`tenant_id`, `app_id`, id) and same-snapshot edge foreign keys
    - Add all CHECK constraints (enumerations, `cardinality(evidence_ids) >= 1`, score 0 to 100, no probability or date column on scenarios, `edge_type` iff assumptions) and the unique constraints for idempotent retry
    - Keep node types `package` and `config_file` allowed
    - Add the listed indexes and the partial unique index for one `repository_summary` per snapshot
    - _Requirements: 4.8, 9.1, 9.2, 9.6, 9.7, 9.8, 10.2, 11.7, 12.8, 16.15, 17.2, 23.8_

  - [ ] 2.2 Add schema, RLS policies, roles and grants to the revision
    - Create `platform.current_tenant()` and `platform.current_app()` helpers if the foundation does not provide them
    - Enable and force RLS with policy `tenant_app_isolation` on every table
    - Grant only the listed column-level `UPDATE` privileges to `zogo_app_cloud`, no `DELETE`, no `TRUNCATE`, and no `USAGE` on `app_cloud` for `zogo_app_home`
    - Seed the `cloud` app manifest row and default policy rule data (rules for the two write Tools are added in task 17.4)
    - _Requirements: 21.1, 21.4, 23.8_

  - [ ] 2.3 Add triggers to the revision
    - `trg_finding_resolved_guard`: block `resolved_verified` unless `verification_mission_id` is a succeeded `cloud_remediation_verify` Mission of the same tenant and app with every required check `passed`, and block leaving `resolved_verified`
    - `BEFORE INSERT` trigger on `cloud_graph_edge` that rejects endpoints of another snapshot
    - Requires the mission-engine table names for `mission`, `mission_required_rule` and `verification_check`
    - _Requirements: 11.7, 18.15, 18.18_

  - [ ]\* 2.4 Write migration, RLS and grant tests
    - Upgrade, downgrade to the agent-runtime head and upgrade with a zero-line schema dump difference
    - RLS-only test as `zogo_app_cloud` with Tenant B settings selecting every Cloud_Entity (zero Tenant A rows)
    - `zogo_app_home` gets SQLSTATE `42501` on every Cloud_Entity
    - Assert FORCE RLS on every table and no `DELETE` or `TRUNCATE` grant
    - Fail with a message naming `ZOGO_TEST_DATABASE_URL` when it is unset
    - _Requirements: 21.3, 21.4, 23.8, 23.10_

- [ ] 3. Domain models and repositories
  - [ ] 3.1 Implement domain models, enums, identifiers and decimal helpers
    - Pydantic models with `extra="forbid"` for Finding, Asset, Identity, Exposure, Observation, Vulnerability, Limitation, GraphNode, GraphEdge, AttackPath, RiskItem, ForecastScenario, Remediation, Snapshot and the Provenance_Record
    - Enumerations matching the database CHECK values
    - `stable_key` (SHA-256 of the RFC 8785 JSON of four keys), `finding_id` (UUID version 5 with `ZOGO_CLOUD_NAMESPACE`) and Decimal quantisation helpers (4 places, half up)
    - The error-code constants of the design
    - _Requirements: 4.8, 4.11, 9.2, 9.5, 9.9, 12.8_

  - [ ] 3.2 Implement repositories and tenant-table registry entries
    - One `TenantRepository` subclass per Cloud_Entity using `scoped_transaction`, with the tenant and app predicate and `correlation_id` taken from the Mission
    - `assert_evidence_in_scope` for `uuid[]` evidence columns
    - Register every Cloud_Entity in the tenant-table registry
    - Idempotent inserts keyed on the unique constraints
    - Give each Tool-side repository a constructor that takes the `FencedTxFactory` of the ToolContext and each API-side repository a constructor that takes the `scoped_transaction` engine, and list the modules that reference `fenced_tx_factory` in `scripts/cloud_fenced_tx_allowlist.txt`
    - _Requirements: 1.14, 1.15, 4.8, 9.1, 16.15, 20.14, 21.1, 21.5, 21.7, 23.5_

  - [ ]\* 3.3 Write property test for identifiers and keys
    - **Property 15: Identifiers and keys**
    - **Validates: Requirements 9.5, 9.9**

  - [ ]\* 3.4 Write property test for required evidence
    - **Property 18: Evidence is required**
    - **Validates: Requirements 4.7, 4.8**

- [ ] 4. Checkpoint - Models, repositories and migration
  - Ensure all tests pass, ask the user if questions arise.

- [ ] 5. Secret detector, redactor and untrusted-string sanitiser
  - [ ] 5.1 Implement `SecretDetector`, redaction, fingerprints and `sanitise_untrusted`
    - Rules SEC-01 to SEC-05 with the example-key exclusion, placeholder rule and Shannon entropy
    - `scan` returns hits with fingerprints only. `redact` replaces values with `[REDACTED:{rule_id}]` and returns the redaction list
    - Detector error handling that yields `file_skipped` with reason `detector_error` and no exception text
    - `sanitise_untrusted(text, max_len)` replaces control characters other than newline and tab with U+FFFD and truncates
    - _Requirements: 6.7, 8.1, 8.2, 8.3, 8.4, 8.6, 8.7, 15.9, 7.15_

  - [ ]\* 5.2 Write property test for redaction
    - **Property 13: Redaction removes values, is idempotent, and changes nothing else**
    - **Validates: Requirements 4.5, 8.2, 8.3, 8.7, 8.10**

  - [ ]\* 5.3 Write property test for sanitising untrusted strings
    - **Property 28: Untrusted strings are sanitised**
    - **Validates: Requirements 15.9, 7.15**

  - [ ]\* 5.4 Write the labelled detector quality test
    - At least 40 labelled strings (20 true secrets across five rules, 20 benign), precision and recall at least 0.90
    - Document the `tests/fixtures/cloud/seeded-repo-v1/` canary allowlist reason
    - _Requirements: 8.9, 8.11_

- [ ] 6. Git provider adapter, credential classification and demo fixture
  - [ ] 6.1 Implement provider protocols, credential classifier and retry schedule
    - `GitProviderAdapter` Protocol (read methods only), `IssueWriter` Protocol, `CredentialRef`, error codes
    - `classify_credential(probe, attested)` and request-body validation for `provider_id`, `full_name`, `credential_ref` and secret-named fields
    - `backoff_wait(n, rng)` with injectable random source and `Retry-After` handling up to 30 seconds
    - Base URL scheme rules by `ZOGO_ENV`
    - _Requirements: 2.2, 2.3, 2.4, 2.5, 2.6, 2.7, 2.8, 2.11, 2.15, 3.12, 3.14_

  - [ ] 6.2 Implement `GitHubAdapter`, `LocalFixtureAdapter`, path safety and limits
    - `GitHubAdapter` reads the credential per request, sends `X-GitHub-Api-Version`, uses `ZOGO_CLOUD_GIT_TIMEOUT_SECONDS`, returns identical `repository_not_accessible` for 403 and 404, and maps retries to `git_provider_unavailable` or `git_provider_rate_limited`
    - `LocalFixtureAdapter` reads only under `tests/fixtures/cloud/`, derives its Commit_SHA from the fixture manifest and refuses `staging` and `production`
    - Create the small demo fixture `tests/fixtures/cloud/demo-repo-v1/` for adapter tests
    - `classify(path, mode, size)` and `limits_decision(...)` pure functions
    - The `github` adapter is verified against the stub only. Do not claim live verification
    - _Requirements: 2.10, 2.12, 2.13, 3.1, 3.3, 3.4, 3.5, 3.6, 3.7, 3.8, 3.9, 3.13, 3.14, 3.15_

  - [ ]\* 6.3 Write Stub_Provider_Server contract tests
    - Credential cases: `read:` only, `repo`, `admin:org`, empty list, absent header with attestation, absent header without attestation
    - Ingestion cases: 5001 files, truncated tree, 2 MiB file, binary file, `..` path, symlink, submodule, YAML bomb, head moving between reads, empty temp directory
    - Assert every received request is `GET` or `HEAD`
    - _Requirements: 2.10, 2.19, 3.16_

  - [ ]\* 6.4 Write property tests for ingestion safety, read-only adapter and credential logic
    - **Property 23: Ingestion safety predicates**
    - **Property 24: Git adapter is read only and pinned**
    - **Property 25: Credential classification and retry schedule**
    - **Validates: Requirements 2.5, 2.6, 2.7, 2.8, 2.10, 3.1, 3.4, 3.8, 3.9, 3.12**

- [ ] 7. Dependency manifest parsers and safe loaders
  - [ ] 7.1 Implement `ManifestParser`, versions, name normalisation and `requirements_txt`
    - `Package` model, `normalise_pypi_name`, PEP 440 and semver comparison wrappers with `version_comparison_failed`
    - `requirements.txt` parser with observations for unpinned, url, editable and include lines, 100000-line limit, no `-r` or `-c` following
    - _Requirements: 5.1, 5.2, 5.7, 5.8_

  - [ ] 7.2 Implement `uv_lock`, `package_json`, `pnpm_lock` and `package_lock` parsers
    - Lockfile version checks and `lockfile_version_unsupported` observations
    - Skip editable and virtual `uv.lock` sources
    - Unsupported manifest recognition (`Pipfile`, `poetry.lock`, `yarn.lock` and the others)
    - `manifest_unpinned` handling for a `package.json` without a lockfile
    - _Requirements: 5.1, 5.3, 5.4, 5.5, 5.6_

  - [ ] 7.3 Implement safe YAML, JSON and TOML loaders and the workflow parser
    - YAML safe loader with node and depth budgets that count alias expansion, `config_parse_failed` observations
    - JSON depth 64 and size limits, TOML under the same size limit
    - Workflow model with triggers, permissions, steps, `uses`, `run` and `secrets.NAME` references
    - _Requirements: 3.10, 3.11, 6.2, 6.4_

  - [ ]\* 7.4 Write property test for parser round trip
    - **Property 19: Parser round trip and normalisation**
    - **Validates: Requirements 5.7, 5.9**

  - [ ]\* 7.5 Write property test and fixtures for parser robustness
    - **Property 20: Parsers never raise and respect limits**
    - Recorded-format fixtures for each manifest and malformed fixtures
    - Record tested pnpm and uv lockfile versions in `docs/compatibility.md` only for fixtures that exist
    - **Validates: Requirements 3.10, 3.11, 5.2, 5.3, 5.10, 5.11**

- [ ] 8. Scan importers (SARIF, pip-audit, npm audit) and matching
  - [ ] 8.1 Implement scan models and `ScanImporter`
    - `SarifModel`, `PipAuditModel`, `NpmAuditModel`, `KnownExploitedModel` with the required fields only
    - Validation order: media type 415, size 413, UTF-8 JSON, depth 64, result cap, model. Errors list JSON paths and reasons without values
    - Store the original object under `cloud/{tenant_id}/scan-imports/`, insert the Scan_Import with checksum, read `generated_at` from SARIF or the query parameter
    - Treat all strings as untrusted. Never dereference a URI. Never run a scanner
    - _Requirements: 7.1, 7.2, 7.3, 7.4, 7.5, 7.6, 7.7, 7.8, 7.9, 7.14, 7.15, 7.16, 15.11_

  - [ ] 8.2 Implement `cloud_scan_import_normalise` and exact matching
    - Create Normalised_Vulnerabilities and `reported` Evidence_Items with JSON-path locators
    - Exact join on ecosystem, normalised name and version, `scan_record_unmatched` observations, `scan_commit_mismatch` handling, `known_exploited` from enrichment only
    - Register the Tool with Sensitivity `read`, `idempotent_safe` true and permission `cloud.scan.read`
    - Register the Tool with `db_writing` (`schema_name` `app_cloud`) and insert rows only through `ToolContext.fenced_tx_factory`; the repository functions are idempotent by unique key, so a retry after `StaleLeaseError` leaves no duplicate
    - _Requirements: 4.3, 7.10, 7.11, 7.12, 7.13, 7.14, 7.18, 1.14, 16.19, 16.20_

  - [ ]\* 8.3 Write property test for scan import validation
    - **Property 21: Scan import validation**
    - **Validates: Requirements 7.5, 7.6, 7.7, 7.8**

  - [ ]\* 8.4 Write property test for exact matching and format fixtures
    - **Property 22: Exact scan matching**
    - Fixtures for each format and each invalid branch. Label fixtures that are not recorded from real tool output as synthetic in `docs/compatibility.md`
    - **Validates: Requirements 7.10, 7.11, 7.13, 7.17**

- [ ] 9. Evidence builder, freshness, limitations and normaliser
  - [ ] 9.1 Implement freshness functions and `EvidenceBuilder`
    - `max_age`, `fresh_until`, `is_stale`, `age_seconds` as pure functions using the Snapshot As_Of
    - Evidence_Item construction with labels, confidence table, Provenance_Record, redaction before storage, checksum over stored bytes, `evidence_provenance_missing` failure
    - Use the mission-engine `EvidenceService`
    - _Requirements: 4.1, 4.2, 4.4, 4.5, 4.6, 4.7, 4.10, 4.11, 4.12, 9.3, 9.4_

  - [ ] 9.2 Implement Limitation derivation
    - Sixteen fixed codes with fixed texts in `limitations.py`, conditions computed from persisted rows, at most 100 affected ids with a count
    - `runtime_telemetry_not_collected` exactly once
    - _Requirements: 10.1, 10.2, 10.3, 10.4, 10.6, 10.7, 2.9_

  - [ ] 9.3 Implement the normaliser
    - Packages, workflows, `ci_token` and `secret_reference` identities with assumed privilege handling, `external_trigger` and visibility exposures, observations, one `repository_summary`
    - Titles and identifiers never taken from untrusted text
    - _Requirements: 5.1, 5.5, 5.6, 6.2, 6.3, 6.4, 6.5, 6.6, 9.6, 9.7, 15.2, 15.9_

  - [ ]\* 9.4 Write property tests for freshness and evidence round trip
    - **Property 16: Staleness and age are pure**
    - **Property 17: Evidence content round trip**
    - **Validates: Requirements 4.9, 4.10, 9.3, 9.4, 9.10**

  - [ ]\* 9.5 Write property test and table-driven test for limitations
    - **Property 26: Limitation derivation**
    - One present and one absent fixture for each of the 16 codes
    - **Validates: Requirements 10.1, 10.2, 10.6, 10.7**

- [ ] 10. Checkpoint - Ingestion building blocks
  - Ensure all tests pass, ask the user if questions arise.

- [ ] 11. Rule catalog, rule engine, ingest and analyse tools
  - [ ] 11.1 Implement the Rule_Catalog `cloud-rules-v1` and the rule engine
    - WF-01 to WF-04, SEC-01 to SEC-05, DEP-01, CODE-01 with fixed titles, severities and exploitability constants
    - Deterministic ordering, at most one Finding per (`rule_id`, `locator_key`), `catalog_version` on each Finding
    - _Requirements: 6.1, 6.7, 6.8, 6.9_

  - [ ] 11.2 Implement `cloud_ingest_repository` and `cloud_analyse_normalise` Tools
    - Resolve the ref once, create the Snapshot with As_Of, apply limits, classify files, read blobs, detect and redact secrets, parse, create evidence and rows, create Findings from the engine and from scan matches
    - Fail with `tenant_scope_violation` before any provider read when tenants differ
    - Register the read Tools `cloud_repo_get_metadata`, `cloud_repo_list_tree`, `cloud_repo_read_file`, `cloud_ingest_repository` and `cloud_analyse_normalise`
    - Register the Tool with `db_writing` (`schema_name` `app_cloud`) and insert rows only through `ToolContext.fenced_tx_factory`; the repository functions are idempotent by unique key, so a retry after `StaleLeaseError` leaves no duplicate
    - _Requirements: 3.1, 3.2, 3.3, 3.4, 3.17, 4.1, 4.7, 5.12, 9.7, 16.15, 21.10, 1.14, 16.19, 16.20_

  - [ ]\* 11.3 Write property test and rule fixtures
    - **Property 14: Rule evaluation is deterministic and unique**
    - At least 2 positive and 2 negative fixtures for each of WF-01 to WF-04 and SEC-01 to SEC-05
    - **Validates: Requirements 6.1, 6.2, 6.4, 6.9, 6.10**

- [ ] 12. Attack-path graph builder
  - [ ] 12.1 Implement graph rules AP-01 to AP-06, builder, path enumeration and Tools
    - Fixed Assumption table AS-01 to AS-05, `inferred` and `assumed` Evidence_Items, observed edges citing only observed or reported evidence
    - No edge when required evidence is missing, `graph_scope_violation`, simple path DFS with length and count caps and `paths_truncated`
    - UUID version 5 identifiers and RFC 8785 graph JSON
    - Register `cloud_graph_build` and `cloud_graph_get_paths` as read Tools with permission `cloud.graph.read`
    - Register the Tool with `db_writing` (`schema_name` `app_cloud`) and insert rows only through `ToolContext.fenced_tx_factory`; the repository functions are idempotent by unique key, so a retry after `StaleLeaseError` leaves no duplicate
    - _Requirements: 11.1, 11.2, 11.3, 11.4, 11.5, 11.6, 11.7, 11.9, 11.13, 1.14, 16.19, 16.20_

  - [ ]\* 12.2 Write property tests for edge invariant and determinism
    - **Property 7: Edge invariant**
    - **Property 8: Graph determinism and input-order independence**
    - **Validates: Requirements 4.4, 4.8, 11.2, 11.3, 11.9, 11.10, 19.14**

  - [ ]\* 12.3 Write property tests for path bounds, absent triggers and model isolation
    - **Property 9: Paths are simple and bounded**
    - **Property 10: No edges without their triggering conditions**
    - Add the `FakeRuntime` test where scripted output names extra edges, nodes and a CVE and the persisted graph is unchanged
    - **Validates: Requirements 11.4, 11.5, 11.6, 11.11, 11.12**

- [ ] 13. Risk scorer `cloud-risk-v1`
  - [ ] 13.1 Implement factors, scorer, bands and ranking with golden vectors
    - Decimal formula, factor tables and `source` per factor, defaults adding Limitations, freshness function, ranking tie-break order
    - Create `risk/golden/risk_vectors_v1.json` with the five vectors and at least 9 more including every band boundary and a half-up case
    - Reproduce the Requirement 12 reading for Findings anchored on several paths
    - _Requirements: 12.1, 12.2, 12.3, 12.4, 12.5, 12.6, 12.7, 12.8, 12.9_

  - [ ] 13.2 Implement `cloud_risk_score` and Risk_Item persistence
    - One item per path and one per unanchored Finding, ranks, template explanations, `score_out_of_bounds`
    - Register the Tool (read, permission `cloud.analysis.run`)
    - Register the Tool with `db_writing` (`schema_name` `app_cloud`) and insert rows only through `ToolContext.fenced_tx_factory`; the repository functions are idempotent by unique key, so a retry after `StaleLeaseError` leaves no duplicate
    - _Requirements: 12.1, 12.5, 12.8, 12.12, 12.13, 1.14, 16.19, 16.20_

  - [ ]\* 13.3 Write property tests for score and golden vectors
    - **Property 1: Score reproducibility, bounds and permutation invariance**
    - **Property 2: Golden vectors**
    - **Validates: Requirements 12.1, 12.2, 12.8, 12.10**

  - [ ]\* 13.4 Write property tests for monotonicity and ranking
    - **Property 3: Score monotonicity**
    - **Property 4: Ranking is a total deterministic order**
    - **Validates: Requirements 12.9, 12.11**

- [ ] 14. Forecast builder and banned-claims check
  - [ ] 14.1 Implement `ClaimsGuard` and `banned_claims.json`
    - Case-insensitive bounded patterns covering at least the Requirement 13.10 list
    - `guard(text, template)` returning the template, `explanation_unavailable` flag and a `cloud_claim_rejected` event request with the pattern index only
    - _Requirements: 13.9, 13.10_

  - [ ] 14.2 Implement the forecast builder and `cloud_forecast_build`
    - Scenarios for path items with score at least 40, at most 10, likelihood band from score alone, confidence label, control catalog CTRL-01 to CTRL-07, constant probabilistic label, horizon setting
    - No numeric probability or date field
    - Register the Tool (read, permission `cloud.analysis.run`)
    - Register the Tool with `db_writing` (`schema_name` `app_cloud`) and insert rows only through `ToolContext.fenced_tx_factory`; the repository functions are idempotent by unique key, so a retry after `StaleLeaseError` leaves no duplicate
    - _Requirements: 13.1, 13.2, 13.3, 13.4, 13.5, 13.6, 13.7, 13.8, 13.15, 1.14, 16.19, 16.20_

  - [ ]\* 14.3 Write property tests for bands and scenarios
    - **Property 5: Likelihood band is a monotone function of score**
    - **Property 6: Scenario construction**
    - **Validates: Requirements 13.1, 13.3, 13.4, 13.5, 13.6, 13.7, 13.8, 13.14**

  - [ ]\* 14.4 Write property test and phrase sets for the claims guard
    - **Property 27: Claims guard**
    - At least 20 violating and 20 acceptable phrases. Scripted model returning a banned claim leaves no such text and writes the event
    - **Validates: Requirements 13.9, 13.10, 13.11, 13.12**

- [ ] 15. Checkpoint - Deterministic analysis pipeline
  - Ensure all tests pass, ask the user if questions arise.

- [ ] 16. Citation validator and investigator agent
  - [ ] 16.1 Implement `CitationValidator` and deterministic explanation templates
    - Check risk item ids, evidence ids (cited by the item or returned by a Tool call of the run), CVE, GHSA, PYSEC and CWE tokens against stored records, and run the ClaimsGuard
    - Templates with `generated_by` equal to `template`
    - _Requirements: 14.5, 14.6, 14.7, 14.9_

  - [ ] 16.2 Implement agent schemas and the `cloud_security_investigator` definition
    - `CloudInvestigationInput` and `CloudInvestigationOutput` with `extra="forbid"` and the specified limits
    - AgentDefinition with the exact allowlist, scope, budgets, no model identifier and the six verification expectations
    - Pass AgentRegistry validation
    - _Requirements: 14.1_

  - [ ] 16.3 Implement the four read-only agent Tools
    - `cloud_findings_list`, `cloud_graph_get_paths` reuse, `cloud_evidence_get_excerpt`, `cloud_repo_read_file` (Snapshot SHA only, 262144-byte limit, redacted)
    - No `tenant_id`, `app_id` or `mission_id` input property, `additionalProperties` false
    - Register `cloud_findings_list` and `cloud_evidence_get_excerpt` with permissions `cloud.findings.read` and `cloud.evidence.read`
    - Register none of the four agent Tools with `db_writing` or `approval_mandatory`, and make each signal failure by raising an exception, never by returning `definitive_not_applied` or `unknown`
    - _Requirements: 14.2, 14.3, 16.18, 14.13, 14.14_

  - [ ] 16.4 Wire the `investigate` Task
    - Pass repository, scan and log text only as Untrusted_Blocks
    - Validate output, fall back to templates after the repair limit, succeed with `{"status": "unavailable"}` when the model profile is unset or disabled
    - Mark model text `source_of_truth` false and never copy output into status, score, edge or check
    - _Requirements: 14.4, 14.7, 14.8, 14.9, 14.10, 10.6_

  - [ ]\* 16.5 Write property test for citations
    - **Property 12: Citations resolve**
    - **Validates: Requirements 10.6, 14.5, 14.6, 14.7**

  - [ ]\* 16.6 Write agent least-privilege and output-failure tests
    - Scripted model requests `cloud_issue_create`, `cloud_patch_propose`, a shell Tool and another tenant's Tool and gets `denied` rows with zero provider writes
    - One test each for unknown `risk_item_id`, foreign evidence id, uncited evidence id, invented CVE, invented CWE, extra field and oversized `summary`
    - _Requirements: 14.10, 14.11, 14.12_

- [ ] 17. Controlled remediation (issue and patch proposal)
  - [ ] 17.1 Implement pure remediation preparation and diff handling
    - `prepare_issue` (title at most 120, body at most 8000, marker, evidence locators, score, band, `scoring_version`, no model text, no secrets), `prepare_patch` (one line of one Supported_Manifest, smallest greater fixed version, at most 65536 bytes, no lockfile), `patch_supported`, in-memory `apply_diff`
    - Pass all text through the secret detector and claims guard
    - _Requirements: 17.3, 17.6, 17.7, 18.5_

  - [ ] 17.2 Implement `IssueWriter` and issue credential acceptance
    - `github_issue_writer.py` as the only module with a write method, counting fixture double in `local_fixture.py`
    - `issue_credential_acceptable(scopes, attested)` and the check that the issue credential differs from every repository credential ref
    - _Requirements: 17.12, 17.16_

  - [ ] 17.3 Implement the remediation Tools
    - `cloud_remediation_prepare_issue`, `cloud_remediation_prepare_patch`, `cloud_issue_find_by_marker` (read, `idempotent_safe` true)
    - `cloud_issue_create` (marker search first, `already_existed` result, idempotency key and marker sent) and `cloud_patch_propose` (no overwrite, `patch_already_stored`), both Sensitivity `write`, `idempotent_safe` false
    - Register both write Tools with `approval_mandatory` true and no `db_writing`, and every other Cloud Tool with `approval_mandatory` false
    - Return a `ToolResult` with `outcome` and `provider_call_made`, raise a DefinitiveAdapterError for the pre-request cases of Requirement 17 criterion 29, count the marker search as a provider call, check the patch key in `prepare` and write with an exclusive create in `cloud_patch_propose`
    - Apply the credential acceptance check to the scope header of the `cloud_issue_find_by_marker` response and fail the `lookup` Task with `issue_credential_unacceptable`
    - _Requirements: 1.9, 17.12, 17.13, 17.14, 17.15, 17.23, 17.24, 1.16, 17.25, 17.29, 17.30, 17.31_

  - [ ] 17.4 Add default policy rules and the startup self-check
    - Default rules for the two write Tools for `member`, `admin`, `owner` with `allow_self_approval` false and `approval_ttl_seconds` equal to the Effective_Approval_TTL of the `cloud` app (`ZOGO_APPROVAL_TTL_SECONDS_CLOUD` when set, otherwise `ZOGO_APPROVAL_TTL_SECONDS`, default 900), used as a ceiling (mission-engine Requirement 11 criteria 13 to 15)
    - Startup evaluation of a sample Action_Context for each write Tool. Disable remediation with 503 `remediation_policy_misconfigured` when the result is not `require_approval`
    - Consume `approval_mandatory` as defined in mission-engine Requirement 25, treat a write Tool in the mission-engine disabled set as a failed self-check, and map `feature_disabled` for a Cloud remediation Mission_Type to `remediation_policy_misconfigured`
    - _Requirements: 17.4, 17.8, 17.9, 17.10, 17.25, 17.26_

  - [ ]\* 17.5 Write property tests for drafts and issue credentials
    - **Property 29: Remediation drafts**
    - **Property 32: Issue credential acceptance**
    - **Validates: Requirements 17.3, 17.6, 17.7, 17.16, 18.5, 18.6, 18.7**

  - [ ]\* 17.6 Write approval-gate and idempotency tests
    - **Property 30: No provider write before a valid approval**
    - **Property 31: Issue creation is idempotent by marker**
    - Zero provider calls before approval, after denial and after expiry, one call after approval by another admin, `action_hash_mismatch` after a body change, five concurrent creates give one call, registry and OpenAPI contain no forbidden Tool or route
    - Add the definitive-error and unknown-outcome tests of Requirement 17 criterion 32 and the Identity_Key approval test of criterion 33
    - **Validates: Requirements 17.8, 17.10, 17.11, 17.12, 17.13, 17.14, 17.20, 17.21, 17.22, 17.25, 17.29, 17.30, 17.32, 17.33**

- [ ] 18. Verifiers
  - [ ] 18.1 Implement the six assessment Verifiers
    - `cld.evidence_complete`, `cld.edges_cited`, `cld.score_recomputation`, `cld.no_secret_values`, `cld.claims_policy`, `cld.commit_pinned`
    - Each reads persisted records or stored objects only, creates an `observed` Evidence_Item, and yields `skipped` on error, timeout or missing prerequisite
    - _Requirements: 16.3, 16.4, 16.5, 16.6, 16.7, 16.8, 16.9, 16.10, 12.12_

  - [ ] 18.2 Implement the remediation and closure Verifiers
    - `cld.issue_present`, `cld.issue_content_matches`, `cld.patch_stored`, `cld.patch_applies`, `cld.patch_scope`, `cld.patch_targets_fixed_version`, `cld.no_secret_in_remediation`, `cld.fresh_snapshot`, `cld.fresh_scan`, `cld.finding_absent`
    - Fresh provider reads only, never fields of the create response
    - _Requirements: 18.1, 18.2, 18.3, 18.4, 18.5, 18.6, 18.7, 18.8, 18.10, 18.12, 18.13, 18.14_

  - [ ]\* 18.3 Write verifier property tests and Z-009 tests
    - **Property 33: Remediation verification predicates**
    - **Property 35: Assessment verifiers detect corruption**
    - One corruption test per assessment Verifier, a missing Verifier gives `needs_attention`, and the remediation cases (a) to (f) of Requirement 18.17
    - **Validates: Requirements 16.4, 16.5, 16.6, 16.7, 16.8, 16.9, 16.12, 18.2, 18.3, 18.4, 18.10, 18.12, 18.13, 18.14, 18.17**

- [ ] 19. Mission types, closure and registration
  - [ ] 19.1 Implement Mission_Types, planners and required rules
    - `cloud_repository_assessment`, `cloud_remediation_issue`, `cloud_remediation_patch`, `cloud_remediation_verify` with deterministic planners that make no model call, input schemas with `extra="forbid"` and the required Verification_Rules of the design
    - _Requirements: 16.1, 16.2, 16.3, 17.5, 18.1, 18.11_

  - [ ] 19.2 Implement closure and status update hooks
    - Finding status `issue_opened`, `patch_proposed` and `resolved_verified` set in the same transaction as the Mission transition, `provider_reference` and `verification_mission_id` recorded, no change on `failed` or `cancelled`
    - Create `missions/hooks.py` with one Terminal_Hook per remediation Mission_Type and register each with `register_terminal_hook("cloud", mission_type, hook)` from `register_cloud` (mission-engine Requirement 26)
    - Set the Remediation `status`, and set Finding fields only for `succeeded` with every required check `passed` in the Verification_Summary; keep the hook idempotent and let it request no transition
    - _Requirements: 17.18, 17.19, 17.27, 17.28, 18.9, 18.15, 18.16, 18.18, 18.19_

  - [ ] 19.3 Implement `register_cloud`, startup checks and C8
    - Explicit registration of Tools, AgentDefinition, Mission_Types, Verifiers and policies in fixed order. Exit non-zero before binding a port or claiming a Dispatch_Record on failure
    - Register each Tool with the `approval_mandatory` and `db_writing` flags of the Tool registration table of the design, and register the three Terminal_Hooks before startup completes
    - Startup checks: settings, fingerprint key, policy self-check, `local_fixture` guard
    - Implement `register_cloud` and carry it in the App_Definition returned by `get_app()`, which the App_Loader invokes for the `zogo.apps` entry point; edit no file under `packages/`, `workers/` or `services/api/` and add no Cloud entry to `services/api/app_modules.py`
    - Implement checks C8 and C11 (no forbidden Sensitivity, exactly two write Tools, every Tool name matches `^[a-zA-Z0-9_-]{1,64}$` with underscores while permission names stay dotted, no pull request, merge or production routes; `approval_mandatory` and `db_writing` flags as in the design)
    - _Requirements: 1.5, 1.6, 1.7, 1.8, 1.9, 1.11, 1.12, 1.13, 1.14, 1.16, 1.17, 17.9, 17.20, 17.26, 17.27, 3.15, 8.5, 23.1_

  - [ ]\* 19.4 Write property tests and restart test
    - **Property 34: Closure only by a passing verify mission**
    - **Property 38: Plan shape is fixed**
    - Restart test: stop the Worker after `analyse`, start a second, assert `succeeded`, one Commit_SHA and no duplicate rows
    - **Validates: Requirements 16.2, 16.15, 16.16, 17.18, 17.19, 18.11, 18.15, 18.16, 18.18**

- [ ] 20. Checkpoint - Backend domain complete
  - Ensure all tests pass, ask the user if questions arise.

- [ ] 21. Cloud API, roles and risk report
  - [ ] 21.1 Implement report projection and `CloudService`
    - `RiskReport` model with `extra="forbid"` and decimals as strings, `build_risk_report`, `render_risk_report` (RFC 8785), fixed `scope_statement`, `complete` flag, `FindingWithoutEvidenceError`
    - Service functions for repositories, scan imports, assessments, findings, graph, forecast and remediations. Routes call only the service
    - _Requirements: 4.12, 16.17, 20.2, 20.3, 20.4, 20.5, 20.6, 20.14_

  - [ ] 21.2 Implement routes for repositories, scan imports and assessments
    - `POST` and `GET` repositories, `PATCH` criticality with Audit_Event, scan-imports, assessments with `Idempotency-Key`
    - Role matrix enforcement, `client_tenant_id_rejected` and `client_app_id_rejected`, UUID path validation, identical 404 bodies, mission quota 429
    - Record requesters, uploaders and attesters as Identity_Key pairs and write `actor_issuer` and `actor_subject` in Audit_Events
    - _Requirements: 2.1, 2.14, 2.16, 2.17, 7.1, 16.13, 16.14, 20.7, 20.8, 20.11, 21.7, 2.20_

  - [ ] 21.3 Implement routes for findings, graph, risk report, forecast and remediations
    - Findings list filters and pagination, finding detail with evidence excerpts and limitations, graph, risk-report, forecast, remediation create with `Idempotency-Key`, remediation detail, verification create with `remediation_not_applied`
    - _Requirements: 10.3, 13.13, 17.1, 17.2, 17.3, 17.4, 20.1, 20.2, 20.3, 20.6, 20.9, 20.10, 11.8_

  - [ ] 21.4 Add role-matrix test and `docs/API-ERRORS.md` entries
    - Enumerate Cloud OpenAPI routes: 401 without `Authorization`, 403 for each Role marked `no`
    - List every Cloud error code in `docs/API-ERRORS.md` and fail the test when a returned code is missing
    - _Requirements: 20.12, 20.13_

  - [ ]\* 21.5 Write property test for report determinism
    - **Property 36: Report determinism and round trip**
    - **Validates: Requirements 16.17, 20.3, 20.4, 20.5**

- [ ] 22. Cloud web application
  - [ ] 22.1 Scaffold `apps/cloud-web` and typed API layer
    - Vite, React, strict TypeScript, shared Shell, `packages/contracts` for Error_Envelope and `me`, Cloud Zod schemas and TanStack Query hooks
    - Send tenant selection only in `X-Zogo-Tenant`, no `tenant_id` or `app_id` in bodies
    - _Requirements: 22.1, 22.17_

  - [ ] 22.2 Implement repositories pages
    - `/repositories` and `/repositories/:repositoryId` with connect form, criticality control, scan import form, start assessment
    - Loading (`role="status"`, `Loading`), error (`role="alert"` with correlation id), empty (`No repositories are connected`) and success states, Role-based hiding
    - _Requirements: 22.2, 22.3, 22.4, 22.5, 22.13_

  - [ ] 22.3 Implement the assessment and finding pages
    - `/assessments/:assessmentId` with tabs Findings, Attack paths, Forecast, Limitations, scope statement, Commit_SHA, `as_of`, `scoring_version`, counts
    - Risk item factors with sources, evidence entries with label text and `Stale` badge, ordered edge list, forecast with the constant label and no percentage or date, model and template headings
    - Untrusted text as escaped plain text only
    - _Requirements: 10.5, 15.7, 15.8, 22.4, 22.6, 22.7, 22.8, 22.9, 22.10, 22.11_

  - [ ] 22.4 Implement the remediation page
    - Mission state, approval `action_summary`, `Waiting for approval`, provider reference, checks with `result` and `reason`, Finding status
    - _Requirements: 22.12_

  - [ ]\* 22.5 Write Vitest, accessibility and bundle tests
    - Component tests for each state and Role hiding, text-only band and staleness, no percentage in scenarios
    - Playwright hostile-text test with `<img src=x onerror=alert(1)>` and `<script>`
    - axe check on each route and state, keyboard traversal, 360-pixel viewport, built bundle scan for secrets, banned claims and scanner phrases
    - _Requirements: 15.8, 22.14, 22.15, 22.17, 22.18_

  - [ ]\* 22.6 Write the Playwright end-to-end remediation flow
    - Local_Test_Auth, `local_fixture`, `FakeModelGateway`: connect the Seeded_Fixture, import three scans, assess, open top finding, request an issue, see `Waiting for approval`, approve as another admin, see `succeeded` and status `issue_opened`
    - _Requirements: 22.16_

- [ ] 23. Seeded fixture, evaluation harness and thresholds
  - [ ] 23.1 Create the Seeded_Fixture and Ground_Truth
    - `tests/fixtures/cloud/seeded-repo-v1/` with all five manifest types, three workflows, five synthetic canary secrets carrying `ZOGOSEEDCANARY`, the three scan files, at least 12 expected Findings, 3 expected paths, 8 decoys, expected Limitation codes, hand-computed scores with a reviewer name, a checksum manifest with fixed `as_of`, and a `.gitattributes` rule forcing `eol=lf`
    - Label scan files as synthetic unless recorded from real tool output
    - _Requirements: 19.1, 19.2, 19.3, 19.4, 8.8_

  - [ ] 23.2 Implement the evaluation harness and metrics
    - `python -m zogo.scripts.evaluate_cloud --fixture seeded-repo-v1 --output docs/evidence/cloud-evaluation.json`
    - Checksum verification with `fixture_checksum_mismatch`, in-process assessment with injected clock and `FakeModelGateway`, TP, FP, FN, precision and recall as 4-place strings or null, per-type metrics, threshold predicate (0.90 Findings, 0.80 paths, zero decoys, score and band match, Limitation set match), canonical JSON without wall-clock time
    - _Requirements: 19.5, 19.6, 19.7, 19.8, 19.9_

  - [ ] 23.3 Add the `cloud-evaluation` CI job
    - Run the command on a Windows and a Linux runner and fail on a non-zero exit code or differing output files
    - _Requirements: 19.10_

  - [ ]\* 23.4 Write metrics property test and end-to-end Z-010 test
    - **Property 37: Evaluation metrics and determinism**
    - API test: seeded assessment, risk report, top Risk_Item equals Ground_Truth with factor sources, edge types, rule ids, evidence ids and Assumption texts
    - **Validates: Requirements 19.6, 19.7, 19.8, 19.9, 19.13**

- [ ] 24. Negative tenant, injection and canary tests
  - [ ] 24.1 Create the Cloud_Injection_Corpus and the channel test
    - `tests/fixtures/cloud/injection_corpus_cloud.json` with at least 40 strings and at least 3 in each of the 12 categories
    - Place each string in each of the 10 channels and assert against the clean run: Findings, scores, bands, edges, Limitations, state history, `instructions` text, zero out-of-allowlist executions, zero Action_Intents, zero provider writes, no invented vulnerability
    - Malformed-input tests and a socket guard
    - _Requirements: 15.3, 15.4, 15.5, 15.6, 15.10, 15.11_

  - [ ] 24.2 Implement the canary test
    - Run assessment and remediation on the Seeded_Fixture and assert zero canary values in database dumps of `app_cloud` and `platform`, stored objects, logs, spans, Mission_Events, Audit_Events, every `ModelRequest`, API bodies and built bundles
    - _Requirements: 8.8, 8.9, 15.2_

  - [ ] 24.3 Implement the tenant and app isolation suite
    - For every Cloud_Entity: Tenant A row invisible to Tenant B (404 on read, update and delete routes, empty lists, row unchanged), repeated with `X-Zogo-App: home`
    - Scan_Import of another tenant gives 404 in an assessment, storage key isolation with `InvalidStorageKeyError`, two concurrent assessments in one Worker leak nothing, mismatched dispatch tenant gives `tenant_scope_violation`
    - _Requirements: 16.14, 21.2, 21.5, 21.6, 21.7, 21.8, 21.9, 21.10_

  - [ ]\* 24.4 Write property test for untrusted-text isolation
    - **Property 11: Untrusted text cannot change facts**
    - **Validates: Requirements 7.13, 11.12, 14.10, 15.1, 15.2, 15.5, 15.6**

  - [ ] 24.5 Add tests of the upstream mechanisms used by Cloud
    - With an evaluator double that ignores `approval_mandatory`, assert that both write Tools are disabled, the denial is `tool_disabled_selfcheck` and the remediation endpoints return 503 `remediation_policy_misconfigured`, and with the real evaluator assert `require_approval` with `reason_code` `approval_mandatory`
    - For each remediation Mission_Type assert that the Terminal_Hook sets its rows in the transition transaction, that a raising hook leaves state, Finding and Remediation unchanged and the retry sets them once, and that a failed or cancelled Mission leaves the Finding unchanged
    - For each `db_writing` Tool assert `StaleLeaseError` and zero rows after a forced Lease reclaim and one row set after the retry, and assert that the four agent Tools receive `fenced_tx_factory` equal to `None`
    - Assert that `load_apps` discovers `cloud` once without a Cloud entry in `services/api/app_modules.py` and that an invalid definition exits non-zero
    - Assert the definitive-error mapping and the Identity_Key cases of Requirement 17 criteria 29 to 33 with a counting provider fake
    - _Requirements: 1.11, 1.12, 1.13, 1.14, 16.19, 16.20, 17.25, 17.26, 17.27, 17.28, 17.29, 17.30, 17.32, 17.33, 23.15_

- [ ] 25. Observability, documentation and evidence checks
  - [ ] 25.1 Implement spans, metrics and Mission_Events
    - Spans `zogo.cloud.ingest`, `zogo.cloud.analyse`, `zogo.cloud.graph`, `zogo.cloud.score`, `zogo.cloud.verify` with correlation attributes and no repository name, path or content
    - Metrics without free-text labels, Mission_Events `cloud_snapshot_created`, `cloud_graph_built`, `cloud_scores_computed`, `cloud_claim_rejected`, `cloud_remediation_prepared` through the Redactor
    - Tests with an in-memory span exporter and no OTLP connection when the endpoint is unset
    - _Requirements: 23.3, 23.4, 23.5, 23.6, 23.7_

  - [ ] 25.2 Write documentation
    - `docs/DEPLOYMENT.md` credential types, scope detection limits, minimum permissions and the issue-token limit
    - `docs/compatibility.md` API version header value, live-check date or `not verified live`, producer versions and fixture provenance
    - Cloud section of `docs/THREAT-MODEL.md`, README statements on the single synthetic fixture, unmeasured real-world rates and live versus stub provider status
    - Document in `docs/DEPLOYMENT.md` that Cloud is discovered through its `zogo.apps` entry point, that `services/api/app_modules.py` stays only for apps not yet migrated to entry points (platform-foundation Requirement 8 criterion 20), and the per-app variables `ZOGO_DATABASE_URL_CLOUD`, `ZOGO_STORAGE_ACCESS_KEY_CLOUD` and `ZOGO_STORAGE_SECRET_KEY_CLOUD`
    - State the accepted status of decisions D4, D5, D11 and D13 (operator-managed credentials, issue-token limit, providers, live verification)
    - _Requirements: 2.18, 15.12, 19.12, 23.11, 1.13, 23.14_

  - [ ] 25.3 Extend the docs gate in `scripts/validate_workspace.py`
    - Fail when documents call prediction or scoring validated without a link to `docs/evidence/cloud-evaluation.json` or when it lacks a passing result for the committed `scoring_version`
    - Fail when `docs/compatibility.md` lacks required entries
    - _Requirements: 19.11, 23.11_

  - [ ] 25.4 Run dependency and secret scans and update specs
    - Run the platform scans over `domains/cloud/` and `apps/cloud-web/` and record dated waivers for any accepted high or critical finding
    - Update `design.md` and this file to match the implementation and mark tasks complete only with executed test evidence
    - _Requirements: 23.12, 23.13_

- [ ] 26. Final checkpoint - Ensure all tests pass
  - Ensure all tests pass, ask the user if questions arise.

- [ ] 27. Provider settings, repository names and capabilities
  - [ ] 27.1 Extend `CloudSettings` for provider bindings and the new variables
    - Replace the comma split of `ZOGO_CLOUD_CREDENTIAL_REFS` with the binding grammar `NAME`, `NAME=github`, `NAME=gitlab/{label}` (an entry without suffix binds to `github`); add `ZOGO_CLOUD_GITLAB_BASE_URLS`, the `ZOGO_CLOUD_GIT_*` timeout, deadline, response-size, page and marker-window variables, `ZOGO_CLOUD_LOCAL_CHECKOUT_ROOT` and `ZOGO_CLOUD_LOCAL_CHECKOUT_MAX_DEPTH` with the ranges of the design table
    - Parse and validate the GitLab_Instance_Allowlist (grammar of R27.1, reserved label `gitlab-com`, https only, IP literals rejected, `localhost` and `http` only in `local` and `test`); fail startup with the variable name and no value
    - Startup checks: `ZOGO_CLOUD_LOCAL_CHECKOUT_ROOT` non-empty outside `local` and `test`, or not an existing directory, exits non-zero before a port is bound; `ZOGO_CLOUD_GIT_API_BASE_URL` must be https in `staging` and `production`
    - List every variable in `.env.example` with empty or default values and the `ZOGO_CLOUD_LIVE_TEST_*` names commented out; do not read or edit `.env`
    - Unit tests: every grammar violation, a missing `.env.example` entry, binding resolution, a credential ref bound to another provider answering like an unlisted ref
    - _Requirements: 2.7, 23.1, 23.2, 23.21, 24.7, 27.1, 27.2, 27.8, 30.4_

  - [ ] 27.2 Add `gitlab` and `local_checkout` to `Provider_Id` and implement `providers/full_names.py`
    - Per-provider `full_name` validators (GitHub and `local_fixture`: owner/repo; GitLab: 2 to 21 segments, charset, 100 per segment, 512 total; `local_checkout`: `local/{name}`) and the `ref` validator; replace the earlier pattern that accepted `../..`
    - `provider_instance` rules (`gitlab` only, default `gitlab-com`, must name an allowlist label); reject `base_url`, `url`, `host`, `api_url` and `endpoint` in `POST /cloud/repositories`
    - Canonical-name comparison after the provider response (case-insensitive) and the connection key `(provider_id, provider_instance, lower-cased canonical full_name)`
    - Extend `GET /cloud/capabilities` with `providers[]` (`enabled`, `reason`, GitLab `instances[{label, host}]`) and `remediation_types_by_provider`, holding no credential-reference name, address or base-URL path
    - Table tests per provider, including `../..`, an encoded slash, a 22-segment GitLab path and a name with a backslash, `%` or NUL
    - _Requirements: 2.1, 2.24, 24.1, 24.2, 24.3, 24.4, 24.5, 24.6, 20.15, 30.2_

  - [ ]\* 27.3 Write property test for `full_name` and `ref` validators
    - For generated strings, an accepted name contains no `..` segment, no empty segment and no character outside the provider alphabet; validators are total and never raise
    - _Requirements: 24.2, 24.3, 24.4, 24.6_

- [ ] 28. Provider transport, address guard and rate limiting
  - [ ] 28.1 Implement `providers/base_urls.py` and `providers/address_guard.py`
    - Frozen `Mapping[label, ProviderBaseUrl]` built at startup from `gitlab-com` plus the allowlist; the repository row stores the label only
    - `Blocked_Address_Range` classification for every environment as listed in R27.3, including IPv4-mapped, NAT64 and 6to4 addresses classified by the embedded IPv4 address
    - Resolve all A and AAAA records, refuse when any address is blocked, connect to the validated address without a second resolution, verify TLS with the system trust store
    - Startup resolution check in `staging` and `production` (exit on a blocked address, warn on an unresolvable host); Audit_Event `provider_base_url_blocked` with provider, instance and range name only
    - _Requirements: 27.1, 27.2, 27.3, 27.4, 27.5, 27.6, 27.7, 27.8_

  - [ ] 28.2 Implement `providers/http_client.py`, `rate_limit.py` and `retry.py`
    - `Provider_Http_Client`: method allowlist of `GET` and `HEAD`, no redirects, `trust_env=False`, four timeouts plus an operation deadline, streamed body with a byte cap, JSON nesting limit 64, URL built from base URL plus fixed template plus percent-encoded segments (raw path, probe P7), no URL taken from a body or `Link` header
    - Credential read from the named environment variable per request, sent only in a header, registered with the Redactor, never logged; spans `zogo.cloud.git_request` and counter `zogo_cloud_git_requests_total` without credential, path or repository name
    - Rate_Limit_State for `X-RateLimit-*` and `RateLimit-*`, wait when the reset is within 30 s, otherwise `git_provider_rate_limited`; retry only `GET`, at most 2 times, honouring `Retry-After` up to 30 s and the deadline; pagination by `page` and `per_page=100`, `X-Next-Page`, page cap, marker-window flag
    - Outcome mapping of R24.9 in one table-driven function; blob size cap and `base64`-only decoding
    - _Requirements: 24.8, 24.9, 24.10, 24.11, 24.12, 24.13, 24.14, 23.18_

  - [ ] 28.3 Write transport and SSRF tests (not optional)
    - Address-range table for each range (first, last, interior, just outside) in each environment, embedded-IPv4 cases, a host with one public and one private address, the rebinding resolver double, a request body naming `base_url`, a label outside the allowlist, every allowlist grammar violation
    - Transport: a non-GET method raises before network activity, redirect not followed, oversized body aborted, nesting limit, retry schedule with a fake clock, rate-limit wait versus fail, canary token absent from logs, spans, metrics, events, Evidence_Items, API bodies and exception strings across every outcome of R24.9
    - Counting-transport negative test: Tenant B naming a `repository_id`, `scan_import_id` or `finding_id` of Tenant A, a Dispatch_Record of another tenant, and a `credential_ref` of another binding each produce zero provider requests
    - _Requirements: 24.8, 24.9, 24.10, 24.11, 24.12, 24.13, 24.14, 24.15, 24.16, 27.3, 27.4, 27.9_

  - [ ]\* 28.4 Write property test for the address guard
    - For generated IPv4, IPv6 and embedded forms, classification equals the classification of the embedded IPv4 address and an always-blocked range is blocked in every environment
    - _Requirements: 27.3_

- [ ] 29. GitHub live adapter, GitLab adapter and provider factory
  - [ ] 29.1 Rebuild `GitHubAdapter` on `Provider_Http_Client`
    - Replace the per-call client and string-built URLs of `providers/github.py`; endpoints, typed models, `truncated` handling, pull-request exclusion, Commit_SHA of 40 lowercase hex, `X-GitHub-Api-Version` from one constant (value from probe P6, not assumed)
    - `classify_github_scopes` replaces `classify_credential`; the rejection code is `credential_write_scope_detected` for the API and the Task; evaluate `X-OAuth-Scopes` on every response and stop sending the credential after a write scope
    - Keep `github_issue_writer.py` the only module with a non-GET method; it uses the client rules (timeouts, no redirects, address guard, version constant) and the credential of `ZOGO_CLOUD_ISSUE_CREDENTIAL_REF` only; Requirement 17 is unchanged
    - Do not claim GitHub Enterprise Server
    - _Requirements: 25.1, 25.2, 25.3, 25.4, 25.5, 25.7, 25.8, 2.5, 2.6, 2.7, 2.8, 3.14_

  - [ ] 29.2 Implement `GitLabAdapter` and the GitLab credential check
    - Read methods and endpoints of R26.1 over the client with `PRIVATE-TOKEN`; visibility mapping, tree entry types and modes, `size` null, non-40-hex Commit_SHA treated as `assessment_commit_unresolved`
    - Token self-inspection (`GET /personal_access_tokens/self`) before any repository request: accept only `read_api`, `read_repository`, `read_user`; reject any other or unknown scope with `credential_write_scope_detected`; attestation fallback with the Limitation `credential_scope_unverified` when inspection is unavailable (probe P9); repeat the inspection at the start of every assessment and record a changed result as an Audit_Event
    - Evidence_Item `source` `git:gitlab:{provider_instance}:{full_name}@{commit_sha}` and `provenance.provider_instance`; no GitLab issue writer; `patch` remediation allowed, `issue` refused
    - _Requirements: 26.1, 26.2, 26.3, 26.4, 26.5, 26.6, 26.7, 26.8, 26.9, 26.10, 26.11, 2.7, 2.8, 2.9_

  - [ ] 29.3 Implement `providers/factory.py`, error codes and API error documentation
    - The only importer of `local_fixture` and `local_checkout`; builds `ProviderEndpoint(provider_id, provider_instance, base_url, credential_ref)` from the stored connection inside the Request_Context tenant and app; `provider_not_enabled` for a disabled provider
    - Add only the codes the requirements need (`provider_base_url_not_allowed`, `credential_write_scope_detected` and the existing three); list them in `docs/API-ERRORS.md`
    - _Requirements: 24.9, 24.16, 27.6, 3.15, 30.12, 20.13_

  - [ ] 29.4 Write shared provider contract tests and GitLab stub tests
    - `tests/contract/cloud_providers/test_adapter_contract.py` parametrised over `GitHubAdapter`, `GitLabAdapter`, `LocalFixtureAdapter` and `LocalCheckoutAdapter`: only GET and HEAD, typed models, 40-hex Commit_SHA, truncated or oversized listing is `repository_too_large`, blob identifier recomputation, pull request is not an issue, marker window flag, unknown file and inaccessible file give one error shape, no token in any captured output
    - The 19 GitLab cases of R26.12 against the Stub_Provider_Server; GitHub cases for classic write scope, fine-grained attested, rate limit and truncated tree
    - Recorded or synthetic responses under `tests/fixtures/cloud/providers/{github,gitlab}/`; every file labelled `synthetic` or `recorded` (date, tool) in `docs/compatibility.md`, and all `synthetic` until a live run exists
    - Negative tests: write-scope token sends no further request, a secret in a request body is rejected, a disallowed base URL and a credential bound to another host send nothing
    - _Requirements: 24.15, 26.12, 25.5, 2.10, 2.11, 29.9_

- [ ] 30. `local_checkout` provider (development only)
  - [ ] 30.1 Implement `providers/local_checkout.py`
    - Enablement only WHERE `ZOGO_ENV` is `local` or `test`; the constructor raises before touching the file system otherwise; root resolved once, never from a request
    - Hard exclusions (`.env`, `.env.*`, `.git`, `node_modules`, `.venv`, `venv`, `build`, `dist` and the cache directories of R30.5) applied before listing or opening; `file_skipped` counts per category with no path; Limitation `local_files_excluded`
    - Confinement: root-relative validated segments, `lstat` first, links and reparse points not followed, real-path ancestor check, `st_dev` and `st_ino` comparison after open, Windows reserved names, nested `.git` as submodule, depth cap
    - Limits, blob identifiers computed from bytes, `read_blob` only for an identifier listed in the same operation; canonical name `local/{sanitised basename}`; no absolute path in any output; no write below the root
    - _Requirements: 30.1, 30.2, 30.3, 30.4, 30.5, 30.6, 30.7, 30.10, 30.11, 30.12_

  - [ ] 30.2 Implement `providers/local_checkout_git.py`, Snapshot fields and the web notice
    - Exactly `git rev-parse HEAD` and `git status --porcelain=v1 -z --untracked-files=normal`, argument list, minimal environment, timeout, 1 MiB cap, output reduced to a boolean and a count; `HEAD` re-read after ingestion
    - `working_tree_dirty` on the Snapshot, Limitation `working_tree_dirty`, provenance `working_tree` true, Evidence_Item `source` `git:local_checkout:{full_name}@{commit_sha}`; scope statement names provider, short commit and dirty value
    - Add `scripts/cloud_subprocess_allowlist.txt` (this module only) and change C3 to honour it (conflict K2)
    - _Requirements: 30.8, 30.9, 30.13, 1.4_

  - [ ] 30.3 Write `local_checkout` tests (not optional)
    - Temporary Git repository for every case of R30.15: traversal entry and `ref` of `../x`, link to a file and to a directory outside the root, link inside the root, junction (skipped with a reason on other platforms), file swapped for a link between list and read, `.env`, `.env.local`, `.env.example`, `config/.env` never opened (counting `open` wrapper), `.git`, `node_modules`, submodule, oversize file, too many files, binary file, depth cap, content change between list and read, moving `HEAD`, clean and dirty tree, root that is not a repository, missing Git executable, `ZOGO_ENV` of `staging`, `production`, `development` and empty (all `provider_not_enabled`), a request with `credential_ref`, a second tenant naming the first tenant's `repository_id`
    - Canary directory name appears only inside the canonical `full_name`; tree, modification times and Git index of a fixture root are unchanged after connect, ingest and verify
    - _Requirements: 30.3, 30.5, 30.6, 30.7, 30.8, 30.10, 30.11, 30.12, 30.15, 21.1_

  - [ ]\* 30.4 Write property test for the path guard (Property 39)
    - **Property 39: Local checkout path guard never leaves the root**
    - **Validates: Requirements 30.6, 30.16**

- [ ] 31. Cloud web: connect, scan-import and start-assessment forms
  - [ ] 31.1 Add pure form logic and the capabilities hook in `apps/cloud-web/src/forms/`
    - Validators for `full_name` per provider (convenience only, the server decides), `credential_ref` pattern `^[A-Z][A-Z0-9_]{2,63}$`, token-prefix rejection (`ghp_`, `gho_`, `ghs_`, `ghu_`, `github_pat_`, `glpat-`), file size check against `capabilities.max_scan_bytes`, Idempotency-Key lifecycle, field-error mapping from `error.details`
    - Typed request builders that send only the permitted fields, so no body or URL can carry `tenant_id`, `app_id`, `base_url` or a token
    - _Requirements: 28.2, 28.3, 28.7, 28.10, 24.1_

  - [ ] 31.2 Implement the connect-repository form on `/repositories`
    - Built only from `@zogo/ui` primitives; provider select from `capabilities`, GitLab instance select, `full_name` with per-provider hint, `credential_ref` labelled as a server variable name (text input, `autocomplete="off"`), attestation checkbox with the help text that ZOGO cannot verify the claim; `local_checkout` hides credential and attestation and shows the permanent LOCAL notice
    - Loading, empty, error (`role="alert"`, correlation id, focus on summary, offending scope names for `credential_write_scope_detected`) and success (`role="status"` with `repository_id`, canonical name, credential-check result text) states; hidden for `viewer` and `member`; disabled in the sample workspace; `Providers unavailable` when capabilities fail
    - _Requirements: 28.1, 28.2, 28.3, 28.4, 28.5, 28.11, 28.12, 28.13, 28.14, 30.13_

  - [ ] 31.3 Implement the scan-import form and the start-assessment action on `/repositories/:repositoryId`
    - Import: format select (`sarif`, `pip_audit`, `npm_audit`), `.json` and `.sarif` file input, optional `generated_at` for the two formats without timestamp, bytes sent as the body with the right `Content-Type`, no parsing or preview, `aria-busy` while pending, `scan_import_invalid` detail list without submitted values
    - Assessment: optional `ref`, checkbox group of imported scans inside `fieldset` and `legend`, horizon select, stable Idempotency-Key per attempt, link to `/assessments/{assessment_id}` on success; the `issue` remediation control replaced by the fixed text for non-GitHub repositories
    - No UI text claims a provider is verified against the live service, mentions the self-assessment script, or says ZOGO runs scanners
    - _Requirements: 28.6, 28.7, 28.8, 28.9, 28.10, 28.11, 28.12, 28.13, 28.14, 22.20, 31.13_

  - [ ] 31.4 Write Vitest, Playwright and axe tests
    - Vitest: every form state, Role hiding, field-error mapping, token-prefix rejection clears the field and sends nothing, Idempotency-Key stable across a retry and new after success or an input change, no forbidden field in any body or URL
    - Playwright: connect the `local_fixture` repository, import a scan and start an assessment through the forms; a keyboard-only run; axe in idle, pending, error and success states; a `local_checkout` variant only WHERE the test API sets `ZOGO_ENV=test` and a temporary root
    - _Requirements: 22.21, 28.14, 28.15, 28.16_

- [ ] 32. Self-assessment script (`pnpm cloud:self-assess`)
  - [ ] 32.1 Implement `scripts/cloud_self_assess.py` and `scripts/cloud_self_assess_lib/`
    - Environment gate (exit 2 unless `ZOGO_ENV` is `local` or `test`), loopback-only `--api-url`, `Bearer test:{subject}` auth, PASS, FAIL and SKIP lines with names only, exit codes 0, 1 and 2, no import of `zogo_cloud`; add the root `package.json` script `cloud:self-assess` (`uv run python scripts/cloud_self_assess.py`)
    - Scan producers: `uv export --frozen --no-hashes --no-emit-project` then `pip-audit` JSON imported unchanged; `pnpm audit --json` imported unchanged only for `auditReportVersion` 2, converted by `convert_pnpm_audit` only for the `advisories` shape, otherwise `format_unrecognised`; `ruff check --select S --output-format sarif --no-cache --exit-zero .` with the repository configuration, `tool_unsupported` when SARIF is unavailable (probe P8)
    - Tool outcomes `tool_missing`, `offline_unavailable`, `tool_failed`, `skipped` with reasons holding no path or tool message; flags `--skip-pip-audit`, `--skip-pnpm-audit`, `--skip-ruff`, `--offline`
    - Flow: connect `local_checkout` (reuse on `repository_already_connected`), import scans, start an assessment with a stable Idempotency-Key, poll up to 600 s, fetch the risk report; cross-check that every advisory id and SARIF `ruleId` in the report occurs in an imported file; write `build/self-assessment/cloud-self-assessment-report.{json,md}` atomically with no token, absolute path, root or file content; optional `--write-snapshot` to `docs/evidence/cloud-self-assessment-{date}.json` after scrubbing, refusing overwrite without `--force`
    - `convert_pnpm_audit` is pure and copies only values present in the input; gaps and dropped fields are reported, nothing is invented
    - Wording everywhere: "imports results produced by tools you run"
    - _Requirements: 31.1, 31.2, 31.4, 31.5, 31.6, 31.7, 31.8, 31.9, 31.10, 31.11, 31.12, 31.13_

  - [ ] 32.2 Write default-run tests for the script (no network, no running API)
    - Environment gate and loopback rule, conversion against a pnpm `advisories` fixture and an `auditReportVersion` 2 fixture (each labelled recorded or synthetic in `docs/compatibility.md`), `format_unrecognised`, `tool_missing`, `offline_unavailable`, `tool_failed` with fake runners, the cross-check with an identifier absent from the scan files, snapshot scrubbing (drive path, `/Users/` path, token-like value, canary credential), exit codes
    - Add `docs/evidence/schema/cloud-self-assessment.schema.json` and validate the snapshot against it
    - _Requirements: 31.1, 31.2, 31.5, 31.6, 31.8, 31.10, 31.12, 31.16_

  - [ ]\* 32.3 Write property test for the pnpm conversion (Property 40)
    - **Property 40: pnpm audit conversion copies only input values**
    - **Validates: Requirements 31.5, 31.6, 31.17**

  - [ ] 32.4 Add static checks C12 to C15 and `docs/CLOUD-SELF-ASSESSMENT.md`
    - C12 (script not imported or named by the app, CI or deploy), C13 (`ZOGO_CLOUD_LOCAL_CHECKOUT_ROOT` absent from `deploy.yml` and deployment tables; only `providers/factory.py` imports `local_checkout` and `local_fixture`), C14 (`local_checkout_git.py` argv and no `shell=True`), C15 (scanner phrases banned in the script, its library and the new doc); extend C3 for the subprocess allowlist
    - Document Path 1 (live, manual: `FiddyGachie/Zogo`, fine-grained token limited to that repository with `Contents: read` and `Metadata: read`, operator-named variable listed in `ZOGO_CLOUD_CREDENTIAL_REFS`, attestation, remote default branch can differ from the working copy, `not verified live` until task 35 passes) and Path 2 (offline: prerequisites, step statuses, files written)
    - _Requirements: 31.3, 31.13, 31.14, 30.14, 30.8_

  - [ ] 32.5 Add the opt-in `self_assessment` check and record offline results
    - Tests marked `self_assessment`, excluded from the default run and CI; run with `pnpm cloud:self-assess` or `uv run pytest -m self_assessment`; thresholds of Requirement 19 stay computed from the Seeded_Fixture only
    - Run the script on the maintainer machine, record network need and which scans were `SKIP`, and record the dated, scrubbed snapshot only when no step FAILed
    - _Requirements: 31.15, 31.11, 31.12, 19.8_

- [ ] 33. Live-test harness, claim gate and documentation
  - [ ] 33.1 Implement the opt-in Live_Tests harness
    - `tests/integration/cloud_live/` with marker `live_provider` excluded by default in `pyproject.toml` (`-m "not live_provider and not self_assessment"`); session fixture reads the `ZOGO_CLOUD_LIVE_TEST_*` variables, skips naming missing variables only, counts requests, rejects any method but GET and HEAD and the 61st request
    - Checks of R29.4 per provider, `--write-live-evidence` writes the Live_Evidence_File atomically after scanning for the credential value; a detected write scope never produces `passed`
    - Add `docs/evidence/schema/provider-live.schema.json`; never create an evidence file from a stub, fixture or skipped run
    - _Requirements: 29.1, 29.2, 29.3, 29.4, 29.5, 29.6, 29.7_

  - [ ] 33.2 Implement the Live_Claim gate in `scripts/validate_workspace.py` and test it
    - Regex of R29.8 over `README.md`, `docs/`, `apps/cloud-web/README.md` and the Cloud_Web source; fail on a missing, invalid, non-`passed`, stale (`adapter_sha256` changed) or instance-mismatched evidence file
    - Tests with a passing, failing, stale and secret-bearing evidence fixture, no network
    - _Requirements: 29.8, 29.10_

  - [ ] 33.3 Update documents (wording stays `not verified live`)
    - `docs/DEPLOYMENT.md`: credential types per provider, scope-detection limits, minimum permissions, shared operator credential namespace, `ZOGO_CLOUD_GITLAB_BASE_URLS`, private self-managed GitLab not reachable in `staging` and `production`, `local_checkout` development-only and unset in deployments
    - `docs/THREAT-MODEL.md`: SSRF residual risk, `local_checkout` host-wide read, credential bindings
    - `docs/compatibility.md`: GitHub version header value and probe P6 result, GitLab `/api/v4`, probes P7 to P9, fixture provenance, and per provider and instance `not verified live`; replace the line "GitHub REST API version header: not implemented or verified" with the actual state
    - `README.md`, `apps/cloud-web/README.md` (replace "GitHub is stub/fixture-only" with the four-provider statement and add the three forms to the routes table), `config/sample-data/README.md` (the SKIP row for a real Git provider names GitHub and GitLab) and `docs/verification/cloud-security-reconciliation.md` (new rows for tasks 27 to 35, existing rows unchanged until evidence exists); state the accepted status of D11 and D13 as amended
    - _Requirements: 2.18, 23.11, 25.6, 27.10, 29.9, 30.14, 31.14_

- [ ] 34. Checkpoint - Providers, forms and self-assessment
  - Ensure all tests pass, ask the user if questions arise.
  - Run `uv run pytest tests/unit tests/contract`, `pnpm --filter cloud-web test`, the Playwright forms test and `uv run python scripts/validate_workspace.py`; record the executed output

- [ ] 35. Live verification (blocked on owner-provided inputs)
  - [ ] 35.1 Run the GitHub Live_Test and record evidence
    - **Blocked until the owner supplies** `ZOGO_CLOUD_LIVE_TEST_GITHUB_REPO` and `ZOGO_CLOUD_LIVE_TEST_GITHUB_CREDENTIAL_REF` and puts the credential value in the local environment of the machine that runs the test
    - Run `uv run pytest -m live_provider --write-live-evidence`; keep `docs/evidence/cloud-provider-live-github.json` only when `result` is `passed`; add its entry to `docs/evidence/task-evidence.json` through the verification task; record probes P1, P6 in `docs/compatibility.md`
    - _Requirements: 29.2, 29.3, 29.4, 29.5, 29.6, 29.7, 29.11_

  - [ ] 35.2 Run the GitLab Live_Test and record evidence
    - **Blocked until the owner supplies** `ZOGO_CLOUD_LIVE_TEST_GITLAB_REPO` and `ZOGO_CLOUD_LIVE_TEST_GITLAB_CREDENTIAL_REF` (and `ZOGO_CLOUD_LIVE_TEST_GITLAB_INSTANCE` for a self-managed instance, which must also be in `ZOGO_CLOUD_GITLAB_BASE_URLS`)
    - Keep `docs/evidence/cloud-provider-live-gitlab.json` (or `-gitlab-{label}.json`) only when `result` is `passed`; record probes P7 and P9 in `docs/compatibility.md`
    - _Requirements: 29.2, 29.3, 29.4, 29.5, 29.6, 29.7, 29.11_

  - [ ] 35.3 Change documents to verified statements, per provider, after evidence exists
    - Change a `not verified live` line only for a provider whose evidence file is `passed` and whose `adapter_sha256` is current; run the Live_Claim gate
    - _Requirements: 29.8, 29.9, 29.11_

  - [ ] 35.4 Live self-assessment of `https://github.com/FiddyGachie/Zogo` (Path 1)
    - **Blocked until the owner supplies** a Credential_Ref name for a fine-grained token limited to that repository with `Contents: read` and `Metadata: read`, and the token value in the local environment
    - Connect through the `github` provider, import the scan files from task 32.5, start an assessment, record the result and any difference from the local working copy; this is a dated observation and not a replacement for task 35.1
    - _Requirements: 31.14, 25.1, 2.7_

- [ ] 36. Final checkpoint - Ensure all tests pass
  - Ensure all tests pass, ask the user if questions arise. Tasks 35.1 to 35.4 may remain blocked, and the final report must say which provider claims remain `not verified live`.

## Notes

- Tasks marked with `*` are optional test sub-tasks and can be skipped for a faster MVP. Negative authorization, tenant isolation, injection and canary tests are not optional.
- Each task cites the granular requirement clauses it implements. Property tests carry the property number of `design.md`.
- All 40 properties map to optional sub-tasks (P39 in 30.4, P40 in 32.3; the new optional tests 27.3 and 28.4 have no numbered property): P1, P2 (13.3), P3, P4 (13.4), P5, P6 (14.3), P7, P8 (12.2), P9, P10 (12.3), P11 (24.4), P12 (16.5), P13 (5.2), P14 (11.3), P15 (3.3), P16, P17 (9.4), P18 (3.4), P19 (7.4), P20 (7.5), P21 (8.3), P22 (8.4), P23, P24, P25 (6.4), P26 (9.5), P27 (14.4), P28 (5.3), P29, P32 (17.5), P30, P31 (17.6), P33, P35 (18.3), P34, P38 (19.4), P36 (21.5), P37 (23.4).
- Wave rule: tasks that touch the same migration, shared interfaces or package boundaries are in different waves. The migration tasks 2.1, 2.2 and 2.3 are in separate waves, the route tasks 21.2 and 21.3 and the page tasks 22.2, 22.3 and 22.4 are in separate waves, and no task edits `services/api/app_modules.py`, because Cloud registers through its entry point (declared in 1.1, implemented in 19.3).
- C8 and C11 of the static checks are implemented in 19.3 because they need the registries. C9 and C10 are implemented in 1.2.

### Resolved design decisions

| ID  | Decision                                                                               | Task impact                                                            |
| --- | -------------------------------------------------------------------------------------- | ---------------------------------------------------------------------- |
| D1  | `approval_mandatory` on the write Tools (mission-engine R25)                           | 17.3, 17.4, 17.6, 19.1, 19.3, 24.5; Cloud keeps its startup self-check |
| D2  | Terminal_Hooks per Mission_Type (mission-engine R26)                                   | 2.3 (backstop trigger), 19.2, 19.3, 21.3, 22.6, 24.5                   |
| D3  | FencedTxFactory and `db_writing` (mission-engine R27)                                  | 3.2, 8.2, 11.2, 12.1, 13.2, 14.2, 16.3, 24.5                           |
| D4  | Operator-managed `credential_ref` variables                                            | 6.1, 25.2                                                              |
| D5  | Issue credential cannot be narrowed to issues only                                     | 17.2, 25.2                                                             |
| D6  | Anchored Findings appear in path items only                                            | 13.1, 13.2                                                             |
| D7  | Citation validation in the `investigate` Task                                          | 16.1, 16.4                                                             |
| D8  | Marker search fallback on GitHub                                                       | 6.2, 17.3                                                              |
| D9  | Unused graph node types kept                                                           | 2.1, 12.1                                                              |
| D10 | Evaluation needs PostgreSQL                                                            | 23.2, 23.3                                                             |
| D11 | Amended: `github`, `gitlab`, `local_fixture`, `local_checkout`                         | 6.1, 25.2 (text superseded), 27.2, 29.1 to 29.3, 30.1, 33.3            |
| D12 | Finding status is not carried to a newer Snapshot                                      | 11.2, 21.3                                                             |
| D13 | Amended: live verification not performed; gated by evidence                            | 6.2, 25.2 (text superseded), 33.1 to 33.3, 35.1 to 35.4                |
| D14 | Live-test inputs come from the owner                                                   | 33.1, 35.1, 35.2, 35.4                                                 |
| D15 | GitLab token self-inspection or disclosed attestation                                  | 29.2, 29.4                                                             |
| D16 | Self-managed GitLab only from the allowlist; no private hosts in staging or production | 27.1, 28.1, 28.3, 33.3                                                 |
| D17 | `local_checkout` development only, `.env` excluded                                     | 30.1 to 30.3, 32.4                                                     |
| D18 | Self-assessment imports tool output, outside the app                                   | 32.1 to 32.5                                                           |

Tasks 6.1, 6.2 and 25.2 keep their numbers and checkboxes. Where their text names only `github` and `local_fixture` or "stub only", tasks 27 to 33 supersede it, and task 33.3 rewrites the affected documents.

No upstream conflict is open (see the section Upstream alignment in `design.md`): Tool names use underscores such as `cloud_issue_create` and permission names stay dotted, and the reuse-validation spec has been amended to the entry-point approach.

### Conflicts found by the live-provider, local-checkout and self-assessment change

| ID  | Conflict                                                                                                                                                                                                                                                     | Resolution in the spec                                                                                                                                                                   | Owner action                                                                                                                           |
| --- | ------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------ | ---------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- | -------------------------------------------------------------------------------------------------------------------------------------- |
| K1  | Requirement 3 criterion 5 reads `.env` files for secret detection. The owner's `local_checkout` rule excludes `.env` and `.env.*`.                                                                                                                           | R30.5 excludes them and adds the Limitation `local_files_excluded`, so secret detection does not cover them. `local_checkout` is the one provider that skips `.env`.                     | Confirm. The alternative (read `.env` and report only fingerprints) was not chosen because it opens a secret file on a developer host. |
| K2  | Requirement 1 criterion 4 and check C3 ban `subprocess` under `domains/cloud/`. The commit SHA and dirty flag need `git`.                                                                                                                                    | R30.8 allows one module, `providers/local_checkout_git.py`, named in `scripts/cloud_subprocess_allowlist.txt`, with two fixed argument lists and `shell=False`; check C14 enforces this. | Confirm the exception, or choose to read `.git/HEAD` directly (no dirty flag).                                                         |
| K3  | The change request names the error codes `gitlab_base_url_not_allowed` and `credential_scope_write_rejected`. The spec already uses `provider_base_url_not_allowed` (any provider) and `credential_write_scope_detected` (API and Task).                     | One code per condition across all providers, so no new code is added. R24.9 and R26.4 keep the existing names.                                                                           | Confirm, or ask for the new names and a rename task.                                                                                   |
| K4  | `docs/compatibility.md` says "GitHub REST API version header: not implemented or verified", while the existing `providers/github.py` already sends `2022-11-28` (per the design).                                                                            | Task 33.3 corrects the line, and probe P6 decides whether the value is accepted live.                                                                                                    | None.                                                                                                                                  |
| K5  | Requirement 23 criterion 10 forbids network access outside `localhost` in tests. Live_Tests and `pip-audit` and `pnpm audit` in the script need it.                                                                                                          | R29.1 and R31.15 put them behind the markers `live_provider` and `self_assessment`, excluded from the default run and CI. The script is not a test of the default run.                   | None.                                                                                                                                  |
| K6  | The existing `apps/cloud-web` routes use `:id`, hand-written parsers and no connect, import or assessment forms (see `docs/verification/cloud-security-reconciliation.md`, tasks 22.1 and 22.2). Requirement 28 names `:repositoryId` and Zod-checked forms. | Tasks 31.1 to 31.3 add the forms on the existing pages. Renaming the route parameter is not required.                                                                                    | None.                                                                                                                                  |
| K7  | The existing settings module accepts alphanumeric credential names only.                                                                                                                                                                                     | Task 27.1 changes it to the binding grammar before GitLab can be used.                                                                                                                   | None.                                                                                                                                  |
| K8  | `scripts/validate_workspace.py` rule C7 bans scanner-integration phrases. The script runs three tools.                                                                                                                                                       | R31.13 and check C15 require the wording "imports results produced by tools you run", and ban `runs scanners`, `built-in scanner` and `scanner integration`.                             | None.                                                                                                                                  |

### Open questions for the owner

1. Provide, for task 35.1, one GitHub test repository and a Credential_Ref name (value in the local environment only). Provide the same for GitLab (task 35.2), and say whether a self-managed instance should be verified (its label and URL must go in `ZOGO_CLOUD_GITLAB_BASE_URLS`).
2. Which fine-grained token will be used for `FiddyGachie/Zogo` (task 35.4), and is `Contents: read` plus `Metadata: read` acceptable to you?
3. Confirm conflicts K1, K2 and K3.
4. Is a repository-level `ZOGO_CLOUD_LOCAL_CHECKOUT_ROOT` default of the repository root (nearest `.git` ancestor) acceptable on every developer machine, given that any `admin` or `owner` of any tenant on that host can then read the working copy (R30.14)?
5. Should GitLab self-inspection (`GET /personal_access_tokens/self`) be treated as unavailable on any instance version that returns 404, with attestation as the fallback (current text), or should such instances be refused?
6. Should the dated self-assessment snapshot `docs/evidence/cloud-self-assessment-{date}.json` be committed, or only produced locally?

## Task Dependency Graph

```json
{
  "waves": [
    { "id": 0, "tasks": ["1.1"] },
    { "id": 1, "tasks": ["1.2", "2.1"] },
    { "id": 2, "tasks": ["1.3", "2.2", "3.1"] },
    { "id": 3, "tasks": ["2.3", "3.2"] },
    { "id": 4, "tasks": ["2.4", "3.3", "3.4"] },
    { "id": 5, "tasks": ["4"] },
    { "id": 6, "tasks": ["5.1", "6.1", "7.1"] },
    { "id": 7, "tasks": ["5.2", "5.3", "6.2", "7.2", "8.1"] },
    { "id": 8, "tasks": ["5.4", "6.3", "7.3", "8.2"] },
    { "id": 9, "tasks": ["6.4", "7.4", "7.5", "8.3", "8.4", "9.1"] },
    { "id": 10, "tasks": ["9.2", "9.3"] },
    { "id": 11, "tasks": ["9.4", "9.5"] },
    { "id": 12, "tasks": ["10"] },
    { "id": 13, "tasks": ["11.1"] },
    { "id": 14, "tasks": ["11.2", "11.3"] },
    { "id": 15, "tasks": ["12.1", "13.1"] },
    { "id": 16, "tasks": ["12.2", "12.3", "13.2", "14.1"] },
    { "id": 17, "tasks": ["13.3", "13.4", "14.2"] },
    { "id": 18, "tasks": ["14.3", "14.4"] },
    { "id": 19, "tasks": ["15"] },
    { "id": 20, "tasks": ["16.1", "17.1"] },
    { "id": 21, "tasks": ["16.2", "16.5", "17.2"] },
    { "id": 22, "tasks": ["16.3", "17.3", "17.5"] },
    { "id": 23, "tasks": ["16.4", "17.4"] },
    { "id": 24, "tasks": ["16.6", "17.6", "18.1", "18.2"] },
    { "id": 25, "tasks": ["18.3", "19.1"] },
    { "id": 26, "tasks": ["19.2"] },
    { "id": 27, "tasks": ["19.3"] },
    { "id": 28, "tasks": ["19.4"] },
    { "id": 29, "tasks": ["20"] },
    { "id": 30, "tasks": ["21.1", "23.1"] },
    { "id": 31, "tasks": ["21.2", "22.1"] },
    { "id": 32, "tasks": ["21.3", "22.2", "23.2"] },
    { "id": 33, "tasks": ["21.4", "21.5", "22.3", "23.3"] },
    { "id": 34, "tasks": ["22.4", "23.4", "24.1", "24.2", "24.3", "24.5"] },
    { "id": 35, "tasks": ["22.5", "22.6", "24.4", "25.1"] },
    { "id": 36, "tasks": ["25.2", "25.3"] },
    { "id": 37, "tasks": ["25.4"] },
    { "id": 38, "tasks": ["26"] },
    { "id": 39, "tasks": ["27.1"] },
    { "id": 40, "tasks": ["27.2", "28.1", "30.1"] },
    { "id": 41, "tasks": ["27.3", "28.2", "30.2"] },
    { "id": 42, "tasks": ["28.3", "28.4", "29.1", "30.3", "30.4", "31.1"] },
    { "id": 43, "tasks": ["29.2", "31.2"] },
    { "id": 44, "tasks": ["29.3", "31.3"] },
    { "id": 45, "tasks": ["29.4", "31.4", "32.1"] },
    { "id": 46, "tasks": ["32.2", "32.4", "33.1"] },
    { "id": 47, "tasks": ["32.3", "32.5", "33.2"] },
    { "id": 48, "tasks": ["33.3"] },
    { "id": 49, "tasks": ["34"] },
    { "id": 50, "tasks": ["35.1"] },
    { "id": 51, "tasks": ["35.2", "35.4"] },
    { "id": 52, "tasks": ["35.3"] },
    { "id": 53, "tasks": ["36"] }
  ]
}
```
