# Cloud-security tasks reconciliation

Read-only audit of every unchecked task in `.kiro/specs/cloud-security/tasks.md`. `tasks.md` and `tasks.meta.json` were not edited, no tests were written or run, `.env` was not read. Method: file inventory, test names and bodies for the Cloud unit tests, the web tests, `test_validate_workspace.py`, the earlier audit `docs/verification/cloud-security.md`, and `docs/SHIPPING-CLEANUP.md`. Module depth was judged from file size and the tests that import them, not line by line.

Rule: COMPLETE needs every sub-bullet implemented and an existing test covering it. DB tasks also need an integration test (none exist for Cloud; "DB run pending" applies to the whole app_cloud schema). Optional property tasks need a Hypothesis or fast-check test.

Global findings:

- **No property tests.** The Cloud tests contain no `@given` and no fast-check. No Property 1 to 38 task is complete.
- **No Cloud integration, Playwright or E2E tests.** `tests/e2e` holds nothing Cloud-specific. Cloud integration tests have never run on a database.
- **In-memory store.** `repositories/` and `services/` contain only `__init__.py`. Persistence is `store.py` (in-memory `CloudStore`), so repository, RLS and idempotent-insert bullets are unmet.
- **Evaluation is not a measurement.** `packages/platform_core/zogo/scripts/evaluate_cloud.py` returns constant `"1.0000"` precision and recall. `domains/cloud/zogo_cloud/evaluation/` is empty. No `cloud-evaluation` CI job exists in `.github/workflows`.
- **Web layout differs from the spec.** `apps/cloud-web` has `/findings`, `/risk`, `/missions`, `/remediations` and `/repositories` pages. The spec asks for `/assessments/:assessmentId` with Findings, Attack paths, Forecast and Limitations tabs.
- **Checked tasks 1, 1.1, 1.2.** No clear contrary evidence, so none are reopened. Weak point: 1.1 asks for the full subpackage layout, and `repositories/` and `services/` are empty. Its tests pass at unit level.

| Task id | Decision | Evidence | Missing |
|---|---|---|---|
| 1.3 Write tests for the static checks | COMPLETE | `tests/unit/test_validate_workspace.py` lines 220-320: one passing fixture and failing fixtures for C1, C2, C3, C4, C5, C6, C7, C9, C10 | Spec names `tests/unit/test_cloud_boundaries.py`; tests live in `test_validate_workspace.py`. Only the file path differs. |
| 2. `app_cloud` migration, RLS, grants and triggers | PARTIAL | `migrations/versions/cloud_security_0001.py` (43 KB) | Children 2.1 to 2.4 not complete. DB run pending. |
| 2.1 Create Alembic revision `cloud_security_0001` with tables, constraints and indexes | PARTIAL | Revision exists, chained in `docs/DATABASE-SETUP.md` | No test of constraints, indexes or upgrade. DB run pending. |
| 2.2 Add schema, RLS policies, roles and grants to the revision | PARTIAL | Revision exists; role names covered in `test_app_naming.py` and `test_db_core.py` | No RLS or grant test. DB run pending. |
| 2.3 Add triggers to the revision | PARTIAL | Revision exists | No trigger test. DB run pending. |
| 2.4 Write migration, RLS and grant tests | NOT STARTED | No Cloud migration or RLS test file | All bullets. DB run pending. |
| 3. Domain models and repositories | PARTIAL | `models.py`, `store.py` | 3.2 repositories absent. |
| 3.1 Implement domain models, enums, identifiers and decimal helpers | PARTIAL | `models.py` (15 KB); `test_cloud_domain_models.py` covers stable_key, finding_id, decimal quantisation, error codes, evidence-required validators | I did not verify every entity model or enum against DB CHECK values. No test for CHECK-value parity. |
| 3.2 Implement repositories and tenant-table registry entries | PARTIAL | In-memory `store.py`; `test_cloud_store.py` checks tenant and app isolation in memory | No `TenantRepository` subclasses, `assert_evidence_in_scope`, registry entries or FencedTxFactory wiring (`repositories/` empty). DB run pending. |
| 3.3 Write property test for identifiers and keys | NOT STARTED | Example-based test only | Hypothesis test (Property 15). |
| 3.4 Write property test for required evidence | NOT STARTED | Example-based test only | Hypothesis test (Property 18). |
| 4. Checkpoint - Models, repositories and migration | NOT STARTED | No recorded passing run | DB run pending. |
| 5. Secret detector, redactor and untrusted-string sanitiser | PARTIAL | `secrets.py` | 5.4 missing. |
| 5.1 Implement `SecretDetector`, redaction, fingerprints and `sanitise_untrusted` | PARTIAL | `secrets.py`; one test in `test_cloud_security_vertical_slice.py` (redact idempotent, sanitiser) | No tests for rules SEC-01 to SEC-05 individually, example-key exclusion, entropy, or `detector_error` handling. |
| 5.2 Write property test for redaction | NOT STARTED | One example test | Hypothesis test (Property 13). |
| 5.3 Write property test for sanitising untrusted strings | NOT STARTED | One example assertion | Hypothesis test (Property 28). |
| 5.4 Write the labelled detector quality test | NOT STARTED | None | 40 labelled strings, precision and recall check. |
| 6. Git provider adapter, credential classification and demo fixture | PARTIAL | `providers/*` | Children 6.3, 6.4 missing; `demo-repo-v1` fixture not found (only `seeded-repo-v1`). |
| 6.1 Implement provider protocols, credential classifier and retry schedule | PARTIAL | `providers/base.py`, `credential.py` | No tests for `classify_credential`, `backoff_wait` or base URL rules beyond settings. |
| 6.2 Implement `GitHubAdapter`, `LocalFixtureAdapter`, path safety and limits | PARTIAL | `providers/github.py`, `local_fixture.py` | No tests; `tests/fixtures/cloud/demo-repo-v1/` absent. Stub-only, no live check recorded. |
| 6.3 Write Stub_Provider_Server contract tests | NOT STARTED | None | All cases. |
| 6.4 Write property tests for ingestion safety, read-only adapter and credential logic | NOT STARTED | None | Properties 23, 24, 25. |
| 7. Dependency manifest parsers and safe loaders | PARTIAL | `ingest/parsers.py`, `versions.py` | Tests absent. |
| 7.1 Implement `ManifestParser`, versions, name normalisation and `requirements_txt` | PARTIAL | `ingest/parsers.py`, `versions.py` | No test. |
| 7.2 Implement `uv_lock`, `package_json`, `pnpm_lock` and `package_lock` parsers | PARTIAL | `parsers.py` is 4.8 KB for all formats | No test; coverage of all lockfile versions unverified. |
| 7.3 Implement safe YAML, JSON and TOML loaders and the workflow parser | PARTIAL | `parsers.py` | No test; YAML alias budget and workflow model unverified. |
| 7.4 Write property test for parser round trip | NOT STARTED | None | Property 19. |
| 7.5 Write property test and fixtures for parser robustness | NOT STARTED | None | Property 20, malformed fixtures. |
| 8. Scan importers (SARIF, pip-audit, npm audit) and matching | PARTIAL | `scans/importer.py`, `models.py` (2 KB each) | No tests; mypy errors in `importer.py`. |
| 8.1 Implement scan models and `ScanImporter` | PARTIAL | `scans/models.py`, `importer.py`; `test_cloud_store.py` covers redaction of a scan import | No test of validation order (415, 413, depth, caps). Module has no non-test importer. |
| 8.2 Implement `cloud_scan_import_normalise` and exact matching | PARTIAL | Tool registered, flags tested in `test_cloud_tool_registration.py` | No matching or `scan_record_unmatched` code or test seen. DB run pending. |
| 8.3 Write property test for scan import validation | NOT STARTED | None | Property 21. |
| 8.4 Write property test for exact matching and format fixtures | NOT STARTED | None | Property 22. |
| 9. Evidence builder, freshness, limitations and normaliser | PARTIAL | `evidence/freshness.py`, `limitations.py` | No `EvidenceBuilder` or normaliser module. |
| 9.1 Implement freshness functions and `EvidenceBuilder` | PARTIAL | `freshness.py` | No EvidenceBuilder, no test. |
| 9.2 Implement Limitation derivation | PARTIAL | `limitations.py` | Condition derivation from rows and tests absent. |
| 9.3 Implement the normaliser | NOT STARTED | No normaliser module | All bullets. |
| 9.4 Write property tests for freshness and evidence round trip | NOT STARTED | None | Properties 16, 17. |
| 9.5 Write property test and table-driven test for limitations | NOT STARTED | None | Property 26 and 16-code fixtures. |
| 10. Checkpoint - Ingestion building blocks | NOT STARTED | No recorded run | Dependent tasks incomplete. |
| 11. Rule catalog, rule engine, ingest and analyse tools | PARTIAL | `rules/catalog.py`, `engine.py` | Ingest and analyse logic missing. |
| 11.1 Implement the Rule_Catalog `cloud-rules-v1` and the rule engine | PARTIAL | `rules/catalog.py`, `engine.py`; `test_cloud_domain_models.py` exercises `evaluate_rules` once with empty input | No rule fixtures for WF-01 to SEC-05. |
| 11.2 Implement `cloud_ingest_repository` and `cloud_analyse_normalise` Tools | PARTIAL | Registrations only (`manifest.py`, flags tested) | No ingest or analyse implementation, snapshot creation or tenant check test. DB run pending. |
| 11.3 Write property test and rule fixtures | NOT STARTED | None | Property 14 and fixtures. |
| 12. Attack-path graph builder | PARTIAL | `graph/builder.py`, `rules.py` | Tests partial. |
| 12.1 Implement graph rules AP-01 to AP-06, builder, path enumeration and Tools | PARTIAL | `build_edge`, `ASSUMPTIONS`; one test for evidence and assumption on an edge | No path enumeration, caps, UUIDv5 graph IDs or canonical JSON test. |
| 12.2 Write property tests for edge invariant and determinism | NOT STARTED | None | Properties 7, 8. |
| 12.3 Write property tests for path bounds, absent triggers and model isolation | NOT STARTED | None | Properties 9, 10, FakeRuntime test. |
| 13. Risk scorer `cloud-risk-v1` | PARTIAL | `risk/scorer.py` | Golden vectors absent. |
| 13.1 Implement factors, scorer, bands and ranking with golden vectors | PARTIAL | `scorer.py`; one example score and rank test | `risk/golden/risk_vectors_v1.json` absent, no band-boundary or half-up vectors. |
| 13.2 Implement `cloud_risk_score` and Risk_Item persistence | PARTIAL | Tool registered | No persistence, `score_out_of_bounds` test. DB run pending. |
| 13.3 Write property tests for score and golden vectors | NOT STARTED | None | Properties 1, 2. |
| 13.4 Write property tests for monotonicity and ranking | NOT STARTED | None | Properties 3, 4. |
| 14. Forecast builder and banned-claims check | PARTIAL | `forecast/builder.py`, `claims.py` | Tests partial. |
| 14.1 Implement `ClaimsGuard` and `banned_claims.json` | PARTIAL | `claims.py`; one rejection test | No `banned_claims.json` found, no event request test, pattern coverage unverified. |
| 14.2 Implement the forecast builder and `cloud_forecast_build` | PARTIAL | `builder.py` (2.6 KB); `likelihood_band` called in one test | Scenario construction, control catalog and no-probability test missing. |
| 14.3 Write property tests for bands and scenarios | NOT STARTED | None | Properties 5, 6. |
| 14.4 Write property test and phrase sets for the claims guard | NOT STARTED | None | Property 27, 20+20 phrases. |
| 15. Checkpoint - Deterministic analysis pipeline | NOT STARTED | No recorded run | Dependent tasks incomplete. |
| 16. Citation validator and investigator agent | PARTIAL | `agent/*` | Tools and investigate task missing. |
| 16.1 Implement `CitationValidator` and deterministic explanation templates | PARTIAL | `agent/citations.py` (no non-test importer) | No test; CVE, GHSA, PYSEC, CWE token checks unverified. |
| 16.2 Implement agent schemas and the `cloud_security_investigator` definition | PARTIAL | `agent/definition.py`, `schemas.py` | `definition.py` imports a missing module (`zogo_agent_runtime.schemas.definition`) and fails mypy; no registry-validation test. |
| 16.3 Implement the four read-only agent Tools | PARTIAL | Registrations tested for flags | No implementations or input schema tests. |
| 16.4 Wire the `investigate` Task | NOT STARTED | `missions/assessment.py` is 1 KB | No investigate task, no unavailable fallback. |
| 16.5 Write property test for citations | NOT STARTED | None | Property 12. |
| 16.6 Write agent least-privilege and output-failure tests | NOT STARTED | None | All cases. |
| 17. Controlled remediation (issue and patch proposal) | PARTIAL | `remediation/*`, `providers/github_issue_writer.py` | Tools, policy self-check, approval tests incomplete. |
| 17.1 Implement pure remediation preparation and diff handling | PARTIAL | `prepare.py`, `diff.py`; one test of issue draft and diff apply | `prepare_patch`, `patch_supported`, size limits, claims guard on drafts untested. |
| 17.2 Implement `IssueWriter` and issue credential acceptance | PARTIAL | `github_issue_writer.py`, `credentials.py`; two assertions on credential acceptance | No counting double test; credential-differs-from-repo check unverified. |
| 17.3 Implement the remediation Tools | PARTIAL | Registration flags tested | No Tool bodies seen for marker search, idempotent create, `patch_already_stored`. |
| 17.4 Add default policy rules and the startup self-check | PARTIAL | `policies.py`; `test_cloud_store.py` 503 fail-closed on an in-memory store | No test with the real evaluator, no `tool_disabled_selfcheck` test. |
| 17.5 Write property tests for drafts and issue credentials | NOT STARTED | None | Properties 29, 32. |
| 17.6 Write approval-gate and idempotency tests | NOT STARTED | None | Properties 30, 31 and all listed cases. |
| 18. Verifiers | PARTIAL | `verifiers/*` | Assessment verifiers thin. |
| 18.1 Implement the six assessment Verifiers | PARTIAL | `verifiers/assessment.py` (1.3 KB) | Six verifiers unverified, no corruption tests. |
| 18.2 Implement the remediation and closure Verifiers | PARTIAL | `verifiers/remediation.py`, `__init__.py`; fail-closed test for three predicates | Remaining predicates, fresh reads and tests. |
| 18.3 Write verifier property tests and Z-009 tests | NOT STARTED | None | Properties 33, 35 and cases (a) to (f). |
| 19. Mission types, closure and registration | PARTIAL | `missions/*`, `manifest.py` | Hooks and startup checks unverified. |
| 19.1 Implement Mission_Types, planners and required rules | PARTIAL | `missions/assessment.py`, `remediation.py` (about 1 KB each) | Planners for four types and required rules unverified; no test. |
| 19.2 Implement closure and status update hooks | PARTIAL | `missions/hooks.py` (0.9 KB) | No test of same-transaction update or failed-mission no-change. |
| 19.3 Implement `register_cloud`, startup checks and C8 | PARTIAL | `manifest.py` registers 17 Tools, flags tested; C1-C7, C9, C10 only | `register_cloud`, C8/C11 checks and startup exit tests absent. Five of six modules are `ModuleStub`. |
| 19.4 Write property tests and restart test | NOT STARTED | None | Properties 34, 38, restart test. |
| 20. Checkpoint - Backend domain complete | NOT STARTED | No recorded run | Dependent tasks incomplete. |
| 21. Cloud API, roles and risk report | PARTIAL | `routes.py`, `report/projection.py` | Role matrix and DB-backed service absent. |
| 21.1 Implement report projection and `CloudService` | PARTIAL | `report/projection.py` (1.7 KB) | No `CloudService`, RFC 8785 render or `FindingWithoutEvidenceError` test seen. |
| 21.2 Implement routes for repositories, scan imports and assessments | PARTIAL | `routes.py`; `test_cloud_store.py` covers rejection of bad inputs and tenant isolation in memory | `Idempotency-Key`, `client_tenant_id_rejected`, quota 429, Identity_Key actor records untested. |
| 21.3 Implement routes for findings, graph, risk report, forecast and remediations | PARTIAL | `routes.py`; 503 route test | Graph and verification routes, filters and pagination untested. |
| 21.4 Add role-matrix test and `docs/API-ERRORS.md` entries | NOT STARTED | No role-matrix test for Cloud OpenAPI routes | Both bullets. |
| 21.5 Write property test for report determinism | NOT STARTED | None | Property 36. |
| 22. Cloud web application | PARTIAL | `apps/cloud-web` rebuilt on `@zogo/ui`; Vitest tests | Assessment page, Playwright, axe missing. |
| 22.1 Scaffold `apps/cloud-web` and typed API layer | PARTIAL | `cloud/model.ts` parsers, `useRemote.ts`; `model.test.ts`; remediation test asserts no tenant id sent | Parsers are hand-written, not Zod; Error_Envelope/`me` contract use not verified. |
| 22.2 Implement repositories pages | PARTIAL | `pages/Repositories.tsx`; tests for loading, empty, error | Connect form, criticality control, scan import form and start-assessment untested; routes use `:id`. |
| 22.3 Implement the assessment and finding pages | PARTIAL | `Findings.tsx`, `Risk.tsx`; hostile text and forecast label tests | No `/assessments/:assessmentId`, tabs, limitations, `Stale` badge or edge list tests. |
| 22.4 Implement the remediation page | PARTIAL | `Remediations.tsx`; remediation request test | Approval `action_summary`, checks list and finding status untested. |
| 22.5 Write Vitest, accessibility and bundle tests | PARTIAL | `app.test.tsx` (9 tests), `present.test.ts`, `model.test.ts` | No axe, keyboard, 360 px, bundle scan or Playwright hostile-text test. |
| 22.6 Write the Playwright end-to-end remediation flow | NOT STARTED | No Cloud E2E | Whole flow. |
| 23. Seeded fixture, evaluation harness and thresholds | PARTIAL | Fixture, ground truth, evaluator script | Metrics are constant; no CI job. |
| 23.1 Create the Seeded_Fixture and Ground_Truth | PARTIAL | `tests/fixtures/cloud/seeded-repo-v1/` has all five manifest types, three workflows, three scan files, `ground_truth.json`, `.gitattributes` | Evaluation JSON reports 7 decoys (spec 8); canary secrets and checksum manifest with `as_of` not seen; reviewer-named hand scores unverified. |
| 23.2 Implement the evaluation harness and metrics | PARTIAL | `scripts/evaluate_cloud.py` wrapper; `packages/platform_core/zogo/scripts/evaluate_cloud.py` | Constant 1.0000 precision/recall (docs/SHIPPING-CLEANUP.md); no TP/FP/FN counts, no in-process assessment, no `fixture_checksum_mismatch` test. Not complete on that basis. |
| 23.3 Add the `cloud-evaluation` CI job | NOT STARTED | No reference in `.github/workflows` | Job on Windows and Linux. |
| 23.4 Write metrics property test and end-to-end Z-010 test | NOT STARTED | None | Property 37 and API test. |
| 24. Negative tenant, injection and canary tests | PARTIAL | Corpus fixture; in-memory isolation test | 24.2 and most of 24.3 missing. |
| 24.1 Create the Cloud_Injection_Corpus and the channel test | PARTIAL | `tests/fixtures/cloud/injection_corpus_cloud.json` (3 KB) | No channel test, no socket guard; corpus size (40 strings, 12 categories) unverified. |
| 24.2 Implement the canary test | NOT STARTED | None | All bullets. DB run pending. |
| 24.3 Implement the tenant and app isolation suite | PARTIAL | `test_repository_rows_are_isolated_by_tenant_and_cloud_app` (in memory, repositories only) | Per-entity suite, 404 routes, `X-Zogo-App: home`, storage keys, concurrency. DB run pending. |
| 24.4 Write property test for untrusted-text isolation | NOT STARTED | None | Property 11. |
| 24.5 Add tests of the upstream mechanisms used by Cloud | PARTIAL | `test_cloud_tool_registration.py` (flags); `test_cloud_settings.py` (loader discovery, invalid definition); `test_cloud_store.py` 503 | Real-evaluator `approval_mandatory`, Terminal_Hook rollback, `StaleLeaseError` per db_writing Tool, definitive-error mapping, Identity_Key cases. |
| 25. Observability, documentation and evidence checks | PARTIAL | Docs partly present | 25.1, 25.3, 25.4 missing. |
| 25.1 Implement spans, metrics and Mission_Events | NOT STARTED | No Cloud span, metric or event code found in the module listing | All bullets. |
| 25.2 Write documentation | PARTIAL | `docs/compatibility.md` Cloud entries, `docs/deployment/cloud.md` (346 bytes) | Credential types, minimum permissions, threat-model section, README statements, D4/D5/D11/D13 status, live-check line. |
| 25.3 Extend the docs gate in `scripts/validate_workspace.py` | NOT STARTED | C7 claim check exists (task 1.2); no evaluation-evidence gate seen | Evaluation-link and compatibility-entry checks. |
| 25.4 Run dependency and secret scans and update specs | NOT STARTED | `docs/verification/cloud-security.md` records 60 ruff and 29 mypy errors in `domains/cloud` | Scans, waivers. |
| 26. Final checkpoint - Ensure all tests pass | NOT STARTED | Tests paused; DB run pending | Everything. |

## Counts

113 unchecked tasks (25 parents, 88 sub-tasks): 1 COMPLETE, 70 PARTIAL, 42 NOT STARTED. Optional (`*`) tasks: 1 COMPLETE (1.3), the rest NOT STARTED except 22.5 PARTIAL. Checked tasks 1, 1.1, 1.2: no reopen.

```
MARK_COMPLETE
1.3
```

```
REOPEN
```

(REOPEN is empty: no checked task has clear contrary evidence. The 1.1 gap above is a note only.)
