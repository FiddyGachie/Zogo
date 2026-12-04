# Reuse-validation reconciliation

Read-only reconciliation of `.kiro/specs/reuse-validation/tasks.md` (146 tasks, all `[ ]`) against the repository. No tests were run (the user paused them). No code or `tasks.md` was edited. `.env` was not read. Evidence comes from reading code, scripts and test names.

Rule: COMPLETE needs every sub-bullet implemented and an existing test covering it. DB tasks also need an integration test plus executed DB evidence, otherwise PARTIAL with "DB run pending". Optional `*` property tasks need Hypothesis or fast-check tests. Tasks needing live providers, deployments, CI runs or executed evidence need an executed evidence file in the repo. Parents are COMPLETE only if every child is.

## Key findings

- `scripts/zogo_release/` holds only a thin library. Present modules: `exitcodes`, `gitutil`, `jsonio`, `markers`, `textnorm`, `thresholds`, `types`, `evidence/{junit,merge,schema}`, `imports/{pyscan,rules,tsscan}`, `reuse/{lockdiff,paths,records}`, `scaffold/{archive,render}`, `tenancy/registry_check`. The packages `claims`, `docs`, `hosted`, `hosting`, `security` and `setup` contain only `__init__.py`. `reuse/guard.py`, `evidence/{recorder,gate,playwright,transcript,status}.py` and `ci_workflows.py` do not exist.
- Only two test files cover `zogo_release`: `tests/unit/release_tools/test_shared.py` (5 tests) and `tests/unit/release_tools/test_reuse_paths.py` (2 tests). No schema, junit, merge, pyscan, tsscan, lockdiff, records, scaffold or archive unit test exists.
- No Hypothesis or fast-check test exists for any reuse-validation property (only a Hypothesis profile in `tests/unit/release_tools/conftest.py`). All 39 property sub-tasks are NOT_STARTED.
- `docs/evidence/` holds the acceptance table, six schemas and three older evidence files. There is no `reuse-proof.json`, `artifacts/`, `acceptance/`, `RELEASE-STATUS.md`, `task-evidence.json`, `hosting/`, `observability/` or `model-gateway-live.json`. So no gate, hosted or recorder task can be COMPLETE.
- Status Desk exists (`apps/status-desk/domain/`, `apps/status-desk/web/`) but runs on in-memory/demo data. `routes.py` returns `demo_data`, the repository is `InMemoryTenantRepository`, and `notice_publish` calls the fenced-tx factory without writing a notice row. No Status Desk integration, e2e or contract test directory exists.
- `.github/workflows/ci.yml` has jobs `reuse-guard`, `fresh-clone-setup`, `quality` and `scan` only. It lacks the spec'd `frontend`, `backend`, `migrations`, `integration`, `contract`, `security`, `e2e`, `restart-resume` and `evidence` jobs. `deploy.yml` has `cloud` and `home` jobs.
- `docs/ci-action-pins.md` has SHAs but `recorded_by` is empty for all five actions (OD-7 human step open). `docs/hosting-matrix.md` figures are unverified (OD-8).
- Closest pre-existing evidence for aggregate tasks (not at the spec'd paths or markers): `tests/integration/test_z004_restart_resume_integration.py` (4), `test_z006_denied_action_integration.py` (14), `test_z007_duplicate_request_integration.py` (5), `test_z008_z009_z014_integration.py`, `test_tenant_registry_integration.py` (3). No test carries a `z0xx`, `injection` or `@Z-` marker. No DB-run evidence exists in the repo.

## Per-task table

Verdict key: C = COMPLETE, P = PARTIAL, NS = NOT_STARTED. Box is the current checkbox in `tasks.md` (all unchecked).

| Task id | Box | Verdict | Evidence | Gap |
| --- | --- | --- | --- | --- |
| 1. Build the shared script library and exit-code convention | [ ] | P | 1.1 to 1.3 partial | See children |
| 1.1 Create the `scripts/zogo_release/` package | [ ] | P | `exitcodes.py`, `jsonio.py`, `gitutil.py`, `textnorm.py`, `thresholds.py`, `types.py` (`Finding`), all subpackages, `tests/unit/release_tools/conftest.py` (max_examples=100). Tests: `test_combine`, `test_write_json_deterministic`, `test_read_json_malformed`, `test_normalise_text`, `test_gitutil_against_temp_repo` in `tests/unit/release_tools/test_shared.py` | `gitutil` test covers only `diff_name_status`/`head_sha`; `cat_file_exists`, `is_ancestor`, `status_porcelain` untested; Hypothesis seed print not configured (`print_blob` only) |
| 1.2 Add JSON schemas and the schema validation helper | [ ] | P | Six `docs/evidence/schema/*.schema.json`, `evidence/schema.py` `validate` | No unit test (valid/invalid example per schema, unknown field, bad Acceptance_ID); `-k schema` selects nothing |
| 1.3 Register pytest markers and the marker minimum check | [ ] | P | `pyproject.toml` `--strict-markers` and markers z001 to z015, dod02, injection; `markers.py` `check_marker_minimums`; `.gitattributes` rules; `tests/contract/test_markers_complete.py::test_acceptance_markers_registered_and_table_exists` | Test checks registration text only; no test of `check_marker_minimums`, minimums from the acceptance table, or mistyped marker failing collection |
| 1.4\* Write property test for marker minimums | [ ] | NS | None | Hypothesis test, Property 37 |
| 1.5\* Write property test for schema round trips | [ ] | NS | None | Hypothesis test, Property 28 |
| 2. Implement the core-edit guard with baseline, path classes and recorded fixes | [ ] | P | 2.1 complete; 2.3, 2.6, 2.8 partial | See children |
| 2.1 Implement path classification | [ ] | C | `scripts/reuse_boundary_paths.json` (core, allowed, core_carve_outs, neutral); `reuse/paths.py` (`normalise_path` rejects `..`, `PathClass`, `PathSets`, `classify` with allowed, neutral, core order). Tests: `test_status_desk_slug_and_app_id_substitution`, `test_mutation_paths` in `tests/unit/release_tools/test_reuse_paths.py` | None against the task bullets |
| 2.2\* Write property test for path classification | [ ] | NS | None | Property 1 |
| 2.3 Implement Core_Change_Record handling and the lockfile rule | [ ] | P | `reuse/records.py` (`CoreChangeRecord.from_json`), `reuse/lockdiff.py` `lockfile_change_ok` | No segment computation or category table in `records.py` (logic is inline in `check_reuse_boundary.py`); no unit tests |
| 2.4\* Write property test for the lockfile rule | [ ] | NS | None | Property 3 |
| 2.5\* Write property test for record ranges | [ ] | NS | None | Property 4 |
| 2.6 Implement the guard and its script | [ ] | P | `scripts/check_reuse_boundary.py` (152 lines; `CORE_EDIT`, `UNCLASSIFIED`, `CORE_ACCEPTED`, `NEUTRAL`, `--baseline-sha`, `--proof-file`, `--repo`, `--report`, exit 2 for bad proof/baseline) | No `reuse/guard.py` (`changed_files`, `evaluate_guard`); no `docs/evidence/reuse-proof.json`; no `-k guard` unit tests; per-entry counts are computed loosely |
| 2.7\* Write property test for the guard verdict | [ ] | NS | None | Property 2 |
| 2.8 Add the guard mutation test | [ ] | P | `tests/contract/test_reuse_guard.py::test_reuse_guard_mutations` (core edit exit 1 then revert exit 0; `notes.txt` `UNCLASSIFIED`) | Missing: `skeleton/migrations/versions/zzz_status_desk.py` `CORE_EDIT`, removed baseline exit 2, README and `.kiro/specs/reuse-validation/tasks.md` neutral cases |
| 3. Implement the import-boundary aggregate checks | [ ] | P | 3.1, 3.2 partial | See children |
| 3.1 Implement the Python scanner, rule table and script | [ ] | P | `scripts/import_boundary_rules.json`, `imports/rules.py`, `imports/pyscan.py`, `scripts/check_import_boundaries.py` (226 lines) | No unit tests (including the no-`eval`/`exec` self-scan test); `-k pyscan` selects nothing |
| 3.2 Implement the TypeScript scanner | [ ] | P | `imports/tsscan.py` (`strip_comments`, `extract_specifiers`, `resolve_relative`) | No unit tests for specifier forms |
| 3.3\* Write property test for Python import violations | [ ] | NS | None | Property 6 |
| 3.4\* Write property test for TypeScript import violations | [ ] | NS | None | Property 7 |
| 3.5 Add the import-boundary mutation test | [ ] | NS | `tests/contract/test_import_boundaries.py` does not exist | Whole file |
| 4. Checkpoint - library, guard and import checks | [ ] | NS | No executed run recorded | Executed test evidence |
| 5. Verify app discovery through `zogo.apps` entry points | [ ] | P | 5.1 to 5.4 partial | See children |
| 5.1 Check the upstream alignment of the resolved decisions | [ ] | P | `tests/contract/test_upstream_alignment.py::test_upstream_alignment` (13 phrases from PF, ME, AR requirements) | Does not cover PF R9 criteria 10 and 11, ME R10, R11, R27, R29 criteria by number; failure names a phrase label, not the criterion |
| 5.2 Add the App_Loader contract test | [ ] | P | `tests/fixtures/reference_third/zogo_reference_third/app.py`; loader unit tests in `tests/unit/test_app_registry.py` (`test_load_apps_registers_definitions_and_ignores_other_groups`, `test_load_apps_rejects_groups_outside_allowlist`, `test_load_apps_reports_every_failure_with_distribution_and_name`, `test_registry_package_has_no_dynamic_import_calls`, `test_duplicate_app_id_is_rejected_and_first_wins`) | `tests/contract/test_app_loader_contract.py` missing; `duplicate_app_id` code and API/Worker non-zero exit before port bind not tested at contract level |
| 5.3 Confirm the workspace globs before the baseline | [ ] | P | Root `pyproject.toml` members `apps/*/domain` with `skeleton/template` excluded; `pnpm-workspace.yaml` has `apps/*` | No `initial` Core_Change_Record (no `reuse-proof.json`); P2 not clearly recorded in `docs/compatibility.md`; `uv sync --frozen` and `pnpm install --frozen-lockfile` not evidenced |
| 5.4 Test per-app setting names, role checks and the approval TTL override | [ ] | P | `tests/unit/test_app_naming.py` (`test_names_for_cloud`, `test_approval_ttl_is_named_but_not_required`, validation tests) | No `status_desk`/`home` name test, no wrong-App_Role exit test, no Effective_Approval_TTL 300/900/global test; PF R2.5 check result not recorded |
| 5.5\* Write property test for loader order independence | [ ] | NS | None | Property 5 |
| 5.6 Add the discovery integration test for the three apps | [ ] | NS | `tests/integration/test_app_discovery.py` does not exist | Whole file; DB run pending |
| 6. Build the app template, scaffolder and the Status Desk reference app | [ ] | P | See children | See children |
| 6.1 Create the App_Template | [ ] | P | `skeleton/template/` (manifest, pyproject with `zogo.apps` entry point, `TEMPLATE_VERSION`, tools, policies, mission_types, verifiers, migrations README, tests, frontend README, env.example) | Only test is `skeleton/template/tests/test_template.py` (`assert True`); the scaffold verification command has no covering test; template is stub-level |
| 6.2 Implement the scaffolder and the archive builder | [ ] | P | `scaffold/render.py`, `scaffold/archive.py`, `scripts/new_app.py`, `scripts/build_template_archive.py` | No unit tests (validation, no leftover `{{`, archive determinism) |
| 6.3\* Write property test for scaffolding | [ ] | NS | None | Property 11 |
| 6.4 Scaffold the Status Desk package skeleton | [ ] | C | `apps/status-desk/domain/pyproject.toml` (entry point `status_desk = "zogo_status_desk.app:get_app"`), `manifest.yaml` (six `status_desk_` modules, `storage_prefix: status_desk/`), `settings.py` (`app_env`), `alembic.ini` (`alembic_version_status_desk`), `skeleton/migrations/env.py` (creates `app_status_desk` schema first). Tests: `tests/unit/status_desk/test_status_desk.py::test_status_desk_app_and_agent`, `tests/unit/status_desk/test_status_desk_migration.py` (`test_status_desk_tree_has_one_head_and_is_independent_of_the_root_tree`, `test_env_uses_the_migration_url_and_never_the_app_url`) | None found; judged on offline evidence only |
| 6.5 Add the Status Desk migration, role and RLS with tests | [ ] | P | `versions/0001_status_desk_schema.py`; 22 SQL-text tests in `tests/unit/status_desk/test_status_desk_migration.py` | `tests/integration/status_desk/test_migration.py` and `test_migration_scope.py` missing. DB run pending |
| 6.6 Build the Status Desk frontend | [ ] | P | `apps/status-desk/web/` with six Vitest tests in `src/App.test.tsx` and `src/domain/statusDesk.test.ts`; loading/empty/error states; `.env.example`; `tests/e2e/zogo-app-specific.spec.ts` (Status Desk project, axe check) | No evidence of build in isolation with other apps absent; Playwright run pending |
| 6.7 Implement the repository, provider seam, tools and policy | [ ] | P | `repository.py` (`InMemoryTenantRepository`, a Protocol, not a `TenantRepository` subclass), `provider.py` (`LocalTableStatusProvider`, in-memory unique key), three tools, `policies.py`. Tests: `test_status_desk_tool_names_and_permissions`, `test_status_desk_policy_requires_approval` | Not on `TenantRepository`; permission values and read-back `idempotent_safe` not asserted; unique constraint only in memory |
| 6.8 Add Status Desk isolation tests | [ ] | NS | `tests/integration/status_desk/test_isolation.py` does not exist | Whole file; DB run pending |
| 6.9 Implement the publish tool | [ ] | P | `tools/notice_publish.py` (`db_writing=True`, requires `fenced_tx_factory`, returns `body_sha256`) | Tool never writes a notice row; no tests for non-None factory, `None` for read tools, or repeat-key one row |
| 6.10 Register Mission types, agent and verifier | [ ] | P | `mission_types.py` (two plans), `agent.py`, `verifiers.py` (`notice_digest_matches`; `test_status_desk_verifier_digest`), `app.py` `get_app` | `app.py` registers `object()` placeholders for mission types, agents and verifiers; verifier not registered as required |
| 6.11 Add routes, seed and demo data | [ ] | P | `routes.py` (`GET /status-desk/components` from `demo_data`), `seed.py` (fixed UUIDs, `ON CONFLICT`, refuses `staging`/`production`), `demo_data.py` | No tests; seed never run twice against a DB; route ignores tenant and DB. DB run pending |
| 6.12 Add the Status Desk end-to-end mission tests | [ ] | NS | `tests/e2e/status_desk/test_publish_notice.py` does not exist | Whole file |
| 6.13 Add registration and installation tests | [ ] | NS | `tests/integration/status_desk/test_registration.py` does not exist | Whole file; z012 marker unused |
| 6.14 Add the template scaffold test | [ ] | NS | `tests/contract/test_template_scaffold.py` does not exist | Whole file |
| 6.15 Document the Status Desk reuse record | [ ] | P | `docs/reuse/status-desk.md` | States the scaffold commit is not recorded; guard has no baseline or proof file |
| 7. Checkpoint - loader, template and Status Desk | [ ] | NS | No executed run recorded | Executed test evidence |
| 8. Write the extension authoring guide with doc-tests | [ ] | NS | None of the children exist | All |
| 8.1 Implement doc sample extraction and checks | [ ] | NS | `docs/samples.py`, `scripts/check_doc_samples.py` absent | All |
| 8.2\* Write property test for doc samples | [ ] | NS | None | Property 8 |
| 8.3 Generate the manifest reference | [ ] | NS | `docs/reference/` absent | All |
| 8.4 Add contract versions and interface snapshots | [ ] | NS | No `CONTRACT_VERSIONS`, no snapshot test | All |
| 8.5\* Write property test for interface drift | [ ] | NS | None | Property 9 |
| 8.6\* Write property test for generated-file determinism | [ ] | NS | None | Property 10 |
| 8.7 Write the guide | [ ] | NS | `docs/guides/` absent | All |
| 9. Build the adapter contract suites and conformance reports | [ ] | P | 9.3, 9.4, 9.9 partial | See children |
| 9.1 Create the contract harness and stub servers | [ ] | NS | No `tests/contract/conftest.py`, no `tests/support/stubs/` | All |
| 9.2 Add auth and storage case lists | [ ] | NS | `tests/contract/auth`, `tests/contract/storage` absent | All |
| 9.3 Add model gateway and Git provider case lists | [ ] | P | `tests/contract/test_model_gateway_contract_suite.py`; `tests/unit/test_model_gateway_contract.py` | Not at `tests/contract/model_gateway/`; no `git_provider` cases; no stubs |
| 9.4 Add device action and evidence source case lists | [ ] | P | `tests/contract/test_device_provider.py` (6 tests) | No `evidence_source` cases; not under `tests/contract/device_action/` |
| 9.5 Add non-conforming implementations and equivalence tests | [ ] | NS | `tests/contract/nonconforming/` absent | All |
| 9.6 Implement the contract runner and conformance report | [ ] | NS | `scripts/run_contract_suites.py` absent | All |
| 9.7\* Write property test for report consistency | [ ] | NS | None | Property 12 |
| 9.8\* Write property test for adapter equivalence | [ ] | NS | None | Property 13 |
| 9.9 Add the gated live provider subset | [ ] | P | `test_live_provider_subset_is_explicitly_gated` in `test_model_gateway_contract_suite.py` skips unless `ZOGO_LIVE_PROVIDER_TESTS=1` | No 6-request cap, no `docs/evidence/model-gateway-live.json`, skip reason not `zogo-live-skip:` prefixed; no live run |
| 9.10 Register Status Desk adapters without editing shared lists | [ ] | NS | `tests/contract/status_desk/` absent | All |
| 10. Build the fresh-clone setup script | [ ] | P | 10.1 partial | See children |
| 10.1 Add the setup commands file and README check | [ ] | P | `scripts/validate_workspace.py` and `tests/unit/test_validate_workspace.py` (`test_missing_required_file_fails`, `test_real_workspace_passes`) | `docs/setup-commands.json` and `tests/contract/test_readme_setup.py` absent |
| 10.2 Implement the environment filter | [ ] | NS | `setup/` has only `__init__.py` | All |
| 10.3\* Write property test for the environment filter | [ ] | NS | None | Property 14 |
| 10.4 Implement the fresh-clone runner | [ ] | NS | `scripts/fresh_clone_check.py` absent | All |
| 10.5 Add CI PostgreSQL setup | [ ] | NS | `scripts/ci_setup_postgres.py` absent | All |
| 10.6 Add fresh-clone negative and redaction tests | [ ] | NS | Test files absent | All |
| 11. Add CI workflows and security checks | [ ] | P | 11.1, 11.4, 11.6, 11.7 partial | See children |
| 11.1 Implement JUnit parsing, check and merge | [ ] | P | `evidence/junit.py`, `evidence/merge.py`, `scripts/check_junit.py`, `scripts/merge_junit.py` | No unit tests (`-k junit`/`merge` select nothing) |
| 11.2\* Write property test for artifact counting | [ ] | NS | None | Property 16 |
| 11.3\* Write property test for JUnit merge | [ ] | NS | None | Property 17 |
| 11.4 Implement the security report script | [ ] | P | `docs/security/vulnerability-allowlist.md`; `scripts/check_vuln_allowlist.py` with `tests/unit/test_check_vuln_allowlist.py` (incl. Hypothesis expiry tests) | `security/report.py` and `scripts/build_security_report.py` absent; no review gates |
| 11.5\* Write property test for the security report | [ ] | NS | None | Property 27 (the Hypothesis tests in `test_check_vuln_allowlist.py` cover only allowlist expiry) |
| 11.6 Record CI action pins (human step, OD-7) | [ ] | P | `docs/ci-action-pins.md` with 40-char SHAs and `source_url` | `recorded_by` empty for all five; `test_workflow_pins.py` absent |
| 11.7 Write the CI workflow (uses the pins recorded in 11.6) | [ ] | P | `.github/workflows/ci.yml` (jobs `reuse-guard` with `fetch-depth: 0`, `fresh-clone-setup`, `quality`, `scan`); `tests/unit/test_ci_workflow.py` (4 tests) | Missing jobs `frontend`, `backend`, `migrations`, `integration`, `contract`, `security`, `e2e`, `restart-resume`; no JUnit upload or `check_junit` steps; no CI run evidence |
| 11.8 Add workflow checks | [ ] | NS | `ci_workflows.py`, `test_workflow_pins.py`, `test_workflow_docs.py` absent | All |
| 11.9\* Write property test for the workflow checker | [ ] | NS | None | Property 18 |
| 12. Checkpoint - guide, adapters, setup and CI | [ ] | NS | No executed run recorded | Executed test evidence |
| 13. Configure per-app deployments and credential separation | [ ] | P | 13.1, 13.2, 13.4, 13.7 partial | See children |
| 13.1 Write deployment documents and env templates | [ ] | P | `docs/deployment/{cloud,home,status_desk}.md`; `docs/deployment/env/{cloud,home,status_desk}.api.env.template` (TTL 900 and 300); `apps/{cloud-web,home-web,status-desk-web}/.env.example` | Z-003 fallback statement not found in the deployment docs; `check_env_separation.py` not run |
| 13.2 Implement the env separation check | [ ] | P | `scripts/check_env_separation.py` (56 lines) | No unit tests (`-k env_separation`) |
| 13.3\* Write property test for env separation | [ ] | NS | None | Property 19 |
| 13.4 Write the deploy workflow | [ ] | P | `.github/workflows/deploy.yml` with `cloud` and `home` jobs | `test_workflow_pins.py` absent; not executed |
| 13.5 Test separate API instances and per-app approval TTL | [ ] | NS | `tests/integration/test_app_instances.py`, `test_approval_ttl_per_app.py` absent | All; DB run pending |
| 13.6 Add credential isolation tests | [ ] | NS | `test_credential_isolation.py`, `test_storage_isolation.py` absent | All; DB run pending |
| 13.7 Build each frontend in isolation in CI | [ ] | P | `scripts/check_frontend_isolation.mjs` | `scripts/build_app_isolated.py` absent; CI step absent |
| 14. Implement demo provisioning | [ ] | NS | No child exists | All |
| 14.1 Add the Tenant_Factory contract test | [ ] | NS | `tests/contract/test_tenant_factory_contract.py` absent (`tests/unit/test_integration_tenant_creation.py` is unrelated) | All; DB run pending |
| 14.2 Implement `provision_demo` | [ ] | NS | No `provision_demo.py` | All; DB run pending |
| 14.3 Add demo data providers for Cloud and Home (needs CS R19 and HS R4) | [ ] | NS | No `DemoDataProvider` in `apps/zogo-cloud/domain` or `apps/zogo-home/domain` | All |
| 14.4\* Write property test for repeated runs | [ ] | NS | None | Property 15 |
| 15. Build the evidence recorder, release gate, claims check and hosted verification | [ ] | P | 15.1, 15.3, 15.4, 15.10 partial | See children |
| 15.1 Add the acceptance table | [ ] | P | `docs/evidence/acceptance-table.json` (26 ids asserted by `test_markers_complete.py`) | `tests/contract/test_acceptance_table_matches_spec.py` absent |
| 15.2 Add Playwright, Transcript and status parsers | [ ] | NS | `evidence/{playwright,transcript,status}.py` absent | All |
| 15.3 Implement the claims check | [ ] | P | `scripts/check_claims.py` (113 lines), `docs/claims/banned-phrases.json` | `claims/` package empty; no unit tests; no `--bundles` evidence |
| 15.4 Implement the evidence recorder | [ ] | P | `scripts/record_evidence.py` (80 lines) using `evidence/junit.py` | No `evidence/recorder.py`; `tests/contract/test_record_evidence.py` absent; no executed evidence |
| 15.5\* Write property test for recorded test ids | [ ] | NS | None | Property 29 |
| 15.6\* Write property test for staleness | [ ] | NS | None | Property 33 |
| 15.7\* Write property test for banned claims | [ ] | NS | None | Property 34 |
| 15.8\* Write property test for required statements | [ ] | NS | None | Property 35 |
| 15.9 Add claims check mutation tests | [ ] | NS | `test_claims_check.py`, `test_claims_includes.py` absent | All |
| 15.10 Implement the release gate | [ ] | P | `scripts/release_gate.py` (170 lines) | `evidence/gate.py` absent; no tests; never run to produce a report |
| 15.11\* Write property test for completion words | [ ] | NS | None | Property 36 |
| 15.12\* Write property test for gate soundness | [ ] | NS | None | Property 30 |
| 15.13\* Write property test for gate monotonicity | [ ] | NS | None | Property 31 |
| 15.14\* Write property test for tamper detection | [ ] | NS | None | Property 32 |
| 15.15 Add gate mutation and offline tests | [ ] | NS | `tests/contract/test_release_gate.py` absent | All |
| 15.16 Implement hosted verification | [ ] | NS | `scripts/verify_hosted.py` absent; `hosted/` empty | All |
| 15.17\* Write property test for the hosted client | [ ] | NS | None | Property 21 (hosted) |
| 15.18\* Write property test for the hosted verdict | [ ] | NS | None | Property 22 |
| 15.19 Add hosted verification tests against a local stub | [ ] | NS | `test_verify_hosted.py` absent | All |
| 15.20\* Write property test for hosted evidence acceptance | [ ] | NS | None | Property 23 |
| 15.21 Add the evidence CI job and review rule | [ ] | NS | No `evidence` job in `ci.yml`; no CODEOWNERS rule found | All |
| 16. Checkpoint - deployment, provisioning and evidence tooling | [ ] | NS | No executed run recorded | Executed test evidence |
| 17. Add the restart, idempotency, injection and tenant-isolation aggregates | [ ] | P | 17.1 to 17.5 partial | See children |
| 17.1 Add the restart and resume tests | [ ] | P | `tests/integration/test_z004_restart_resume_integration.py` (4 tests: killed planner reclaimed, resume between tasks, write applied once across restart, intended intent to `needs_attention`) | Not at spec'd path; no `z004` marker; no `tests/support/procs.py`; only the generic mission, not Cloud, Home and Status Desk (12 tests per platform). DB run pending |
| 17.2 Add the idempotency aggregate | [ ] | P | `tests/integration/test_z007_duplicate_request_integration.py` (5 tests incl. 20 concurrent creations, same key different body 409) | No `z007` marker or aggregate file; no per-app write-count check, no Home replayed events. DB run pending |
| 17.3 Add the injection and hostile-document aggregate | [ ] | P | `tests/fixtures/injection_corpus.json`, `tests/fixtures/cloud/injection_corpus_cloud.json`; `test_injection_in_evidence_and_model_output_changes_no_state_policy_or_verification` | No aggregate test, no `malicious_documents/index.json`, no `injection-summary.json`, no markers. DB run pending |
| 17.4 Add the tenant-isolation aggregate and registry check | [ ] | P | `tenancy/registry_check.py`, `scripts/check_tenant_registry.py`, `tests/unit/test_tenant_table_registry.py` (9), `tests/integration/test_tenant_registry_integration.py` (3), `test_tenant_negative_integration.py` | `test_isolation_aggregate.py` absent; no `z002` marker. DB run pending |
| 17.5 Add the observability evidence test | [ ] | P | `test_z014_*` tests in `tests/integration/test_z008_z009_z014_integration.py` (spans carry correlation ID, canary never reaches logs) | No `docs/evidence/observability/<app_id>.json`; no per-app mission; no marker. DB run pending |
| 17.6 Assign markers to upstream tests | [ ] | NS | No `pytest.mark.z0xx`/`injection` found under `tests/` | All |
| 17.7 Add the safety aggregates | [ ] | NS | `test_safety_aggregates.py` absent; no `@Z-011` Playwright test | All |
| 17.8\* Write property test for duplicate submissions | [ ] | NS | None | Property 24 |
| 17.9\* Write property test for tenant registry coverage | [ ] | NS | None | Property 25 |
| 17.10\* Write property test for observability evidence | [ ] | NS | None | Property 26 |
| 18. Add hosting facts, quota docs and degraded-state tests | [ ] | P | 18.1, 18.3 partial | See children |
| 18.1 Implement the hosting matrix check | [ ] | P | `scripts/check_hosting_matrix.py` (81 lines) | `hosting/` package empty; no unit tests |
| 18.2\* Write property test for hosting matrix rules | [ ] | NS | None | Property 20 |
| 18.3 Extend the hosting matrix, runbook and restore scripts (figures are a human step, OD-8) | [ ] | P | `docs/hosting-matrix.md`, `docs/runbooks/database-paused.md`, `scripts/check_db_awake.py`, `scripts/rehearse_db_restore.py` | Figures unverified; no `restore-rehearsal.json` (needs executed run) |
| 18.4 Add degraded dependency tests | [ ] | NS | `tests/integration/test_degraded_dependencies.py` absent | All |
| 19. Write the README policy, runbooks and demo scenarios | [ ] | P | 19.1 to 19.3 partial | See children |
| 19.1 Write README sections and compatibility file | [ ] | P | README has Limitations, Demo credentials, What ZOGO does not claim, Simulation boundaries, Provider quotas and free-tier caveats, Model provider portability, Evidence; `docs/compatibility.md` | Exact eight headings and three sentences of R23.1 not confirmed; `check_claims.py` has no covering tests or recorded run |
| 19.2 Write demo scenarios and runbooks | [ ] | P | `docs/demo/{cloud,home,status_desk}-scenario.json` and `-runbook.md` (home has the required sections, `SIMULATED`, 300 s window) | Approver-differs and duration fields, per-app section checks and `check_claims` run not evidenced |
| 19.3 Implement the demo scenario runner | [ ] | P | `scripts/run_demo_scenario.py` (62 lines) | No unit tests (`-k demo_scenario`); no executed run |
| 19.4\* Write property test for runbook headings and duration | [ ] | NS | None | Property 38 |
| 19.5 Add demo end-to-end and reproducibility tests | [ ] | NS | `tests/e2e/test_demo_reproducible.py` and demo Playwright specs absent | All |
| 20. Add spec upkeep checks and script rules | [ ] | P | 20.1, 20.3 partial | See children |
| 20.1 Extend workspace validation | [ ] | P | `scripts/validate_workspace.py` reads `docs/evidence/task-evidence.json` and scans spec tasks; `tests/unit/test_validate_workspace.py` | No tests for the done-task or `TASKS.md` gate rules; `task-evidence.json` absent |
| 20.2\* Write property test for done tasks | [ ] | NS | None | Property 39 |
| 20.3 Add the script-change rule to CI | [ ] | P | `scripts/check_spec_upkeep.py` (44 lines) | No unit tests; not wired in `ci.yml` |
| 21. Final checkpoint - ensure all tests pass | [ ] | NS | No executed run recorded | Executed test evidence |

## MARK_COMPLETE

```text
2.1 Implement path classification
6.4 Scaffold the Status Desk package skeleton
```

## REOPEN

```text
(none: no task is currently checked)
```

## Totals

| Verdict | Count |
| --- | --- |
| COMPLETE | 2 |
| PARTIAL | 62 |
| NOT_STARTED | 82 |
| Total | 146 |

Parents: 21 total. None are COMPLETE. PARTIAL: 1, 2, 3, 5, 6, 9, 10, 11, 13, 15, 17, 18, 19, 20. NOT_STARTED: 4, 7, 8, 12, 14, 16, 21.

## Main incomplete feature groups

- All 39 optional property tests (Hypothesis or fast-check): none written.
- Evidence chain: recorder, gate, Playwright, Transcript and status parsers, hosted verification, `reuse-proof.json`, artifacts directories, release status, CI `evidence` job.
- Reuse proof: no baseline SHA, no `reuse-proof.json`, guard has no `guard.py` library and a three-case mutation test, no import-boundary mutation test, no template scaffold test.
- Status Desk depth: no DB-backed repository, publish row write, routes or seed tests, and no integration, e2e, registration or isolation tests (`z012` unused).
- Contract suites: no harness, stubs, auth, storage, git, evidence-source suites, runner or conformance report.
- Fresh-clone setup: no env filter, runner, CI Postgres setup or negative tests.
- Extension guide and doc-tests: no guide, sample extraction, manifest reference or interface snapshots.
- Deployment and credential isolation tests, demo provisioning and demo data providers.
- Aggregates (z002, z004, z005 to z011, z014, injection): upstream tests exist under other names, but no markers, per-app coverage or evidence files.
- CI: only four of the spec'd jobs; no JUnit gating; workflow pin and doc checks missing.
- Human steps open: OD-7 `recorded_by`, OD-8 hosting figures, C-1 `.env.example` conflict.
- Hosting, security-report and degraded-state tooling; spec upkeep wiring.
- DB run pending for every DB-dependent task; no executed integration evidence is recorded.
