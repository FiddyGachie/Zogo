# Verification report: reuse-validation

Scope: read-only audit of `.kiro/specs/reuse-validation/tasks.md` and a cross-spec evidence map for Z-001..Z-015. No source, test or spec file was changed and no task status was changed. `.env` was not read. No database or external service was contacted. Only targeted offline tests ran (`ZOGO_SKIP_DOTENV=1`, `-p no:cacheprovider`). The full suite was not run.

## Verdict

**Not accepted. Release readiness: not ready.**

- `tasks.md` has 0 of 146 tasks checked (146 unchecked, none partial). MILESTONES.md is correct on this.
- Some deliverables exist anyway as partial scaffolding. The core-edit guard, a Status Desk app and its frontend, release-tool libraries and pinned CI actions are present. Several pieces are missing. These include `scripts/verify_hosted.py`, `docs/evidence/reuse-proof.json`, any recorded transcript or hosted-run evidence, and every human-entered value for OD-7 and OD-8.
- Z-012 (third-party reuse) is not provable today. See the git section.
- Of 15 acceptance IDs, 1 has executed evidence on a real DB (the platform-foundation part of Z-002). Z-003 through Z-013 have no hosted, live-provider or real-DB proof. Z-001, Z-015 and the Z-014 unit tests have only partial offline evidence.

## 1. Persisted task state and deliverables

Commands run:
- PowerShell `Select-String` for `- [x]`, `- [ ]` and `- [-]` in `tasks.md`: 0 / 146 / 0.
- `uv run pytest tests/unit/release_tools tests/unit/status_desk tests/contract/test_reuse_guard.py tests/contract/test_model_gateway_contract_suite.py tests/unit/test_secret_scan.py tests/unit/test_check_vuln_allowlist.py tests/unit/test_tracing.py tests/unit/test_observability_logging.py`: **57 passed, 1 skipped** in 48 s.

| Deliverable | Exists | State |
|---|---|---|
| `scripts/zogo_release/` | Yes | Real modules: `exitcodes`, `gitutil`, `jsonio`, `markers`, `textnorm`, `thresholds`, `types`, `evidence/{junit,merge,schema}`, `imports/{pyscan,rules,tsscan}`, `reuse/{lockdiff,paths,records}`, `scaffold/{archive,render}`, `tenancy/registry_check`. Packages `claims`, `docs`, `hosted`, `hosting`, `security`, `setup` hold only `__init__.py`. |
| Core-edit guard `scripts/check_reuse_boundary.py` (+ `reuse_boundary_paths.json`, `tests/contract/test_reuse_guard.py`) | Yes | Offline tests pass. It has never run against a valid baseline (see section 3). |
| `scripts/release_gate.py` | Yes | 141 lines, has `main()`. No evidence it was run end to end. |
| `scripts/check_claims.py` | Yes | 103 lines. `docs/claims/banned-phrases.json` exists. The `zogo_release/claims` package is empty. |
| `scripts/verify_hosted.py` | **No** | `zogo_release/hosted/` is empty. No hosted deployment exists. |
| `scripts/record_evidence.py` | Yes | 80 lines. `docs/evidence/` holds `acceptance-table.json`, `cloud-evaluation.json`, `home-ingest-latency.json`, `strands-probe-results.json` and `schema/*.schema.json` (six schemas, including `reuse-proof` and `hosted-run`). **No `reuse-proof.json`**, which the guard defaults to (`--proof-file docs/evidence/reuse-proof.json`). |
| `apps/status-desk/domain/` | Yes | Manifest, agent, tools (`components_list`, `notice_publish`, `notice_read_back`), verifiers, policies, migration `0001`, plus `apps/status-desk/web`. Offline unit tests pass. No DB run. `docs/reuse/status-desk.md` states it "does not claim reuse completion" and that no scaffold commit is recorded. |
| `docs/evidence/` transcripts and hosted-run records | Schemas only | No instance data. |
| `.github/workflows/` | `ci.yml`, `deploy.yml` | CI has jobs for reuse boundary, fresh clone (two OSes), quality and integration tests, and dependency and secret scans. Not confirmed green on any remote. Never executed here. |
| `docs/ci-action-pins.md` | Yes | Five actions with SHAs and tags, recorded 2026-11-20. The `recorded_by` column is **empty for all five**. |
| `docs/hosting-matrix.md` | Template only | Every component is `(unselected)`. `verified_on`, `source_url` and `verified_by` are blank. Supabase pause and free-project facts are blank. It starts with "To Be Verified Before Launch". |

## 2. Z-001..Z-015 evidence map

Status key: **Executed and passing** / **Exists, not executed** / **Missing**. "Executed" means a recorded run exists and I either reproduced it or it is documented in this repo's verification reports. Items the user reported (the platform-foundation integration suite, 39 tests, on Supabase PG17) are taken as given and not re-run.

| ID | Executable evidence that exists | Run state | Status | Missing |
|---|---|---|---|---|
| Z-001 Fresh clone, no Docker | `scripts/validate_workspace.py`, `tests/unit/test_validate_workspace.py`, `test_env_templates.py`, CI job "Fresh clone" (Windows and Linux) | Unit tests pass offline. CI never run remotely. No setup transcript. | Exists, not executed | Clean-clone transcript, green CI run, `scripts/zogo_release/setup` (empty). |
| Z-002 Auth and tenant isolation | `tests/unit/test_auth_*`, `test_permissions_tenant_resolution.py`, `tests/integration/test_tenant_negative_integration.py`, `test_tenant_registry_integration.py`, `test_request_context_integration.py`, `scripts/check_tenant_registry.py` | Platform-foundation integration (39 tests) passed on the user's Supabase PG17. | **Executed and passing** (platform scope) | Mission, Cloud and Home tables are not covered by a real-DB negative test. Mission-engine negative tests are generic only. No real OIDC provider run. |
| Z-003 Two independent apps | `scripts/check_env_separation.py`, `check_frontend_isolation.mjs`, `derive_role_urls.py`, `apps/zogo-cloud/web`, `apps/zogo-home/web`, `deploy.yml` | Offline checks only. | Exists, not executed | Separate URLs, deployments and DB credentials. `verify_hosted.py`. Hosted-run evidence. |
| Z-004 Mission durability | `tests/unit/test_mission_worker_runner.py`, `test_mission_service.py`, `test_mission_scheduler` tests | Unit only. `ZOGO_TEST_DATABASE_URL` unset when last run. Per `docs/verification/mission-engine.md`, there is no mission-engine integration test and the runner has no task loop. | Exists, not executed | Restart/resume integration test on a real DB. Lease reclaim test. |
| Z-005 Tool least privilege | `tests/unit/test_mission_tool_policy.py`, `test_cloud_tool_registration.py`, `test_home_boundaries.py`, `test_agent_runtime_contract.py` | Unit only. | Exists, not executed (offline unit only) | `ToolInvoker` and `PolicyService` are reported absent. Denied-invocation test against a real DB. |
| Z-006 Approval gates | `tests/unit/test_mission_action_verification.py`, `test_mission_api.py` | Unit only. | Exists, not executed | `ApprovalService` and `ActionExecutor` reported absent. Integration proof that an unapproved write is blocked. |
| Z-007 Idempotency | `tests/unit/test_mission_action_verification.py` | Unit only. | Exists, not executed | Duplicate-request integration test with a provider receipt. |
| Z-008 Evidence provenance | `tests/unit/test_home_evidence.py`, `test_mission_report.py`, `test_cloud_store.py` | Unit only. | Exists, not executed | Real-DB check that every finding links to a source and locator. |
| Z-009 Verification truthfulness | `tests/unit/test_mission_action_verification.py`, `test_mission_terminal_hooks.py`, Status Desk `verifiers.py` tests | Unit only. | Exists, not executed | DB-level terminal trigger test. The migration has no TRUNCATE trigger. |
| Z-010 Predictive security | `scripts/evaluate_cloud.py`, `docs/evidence/cloud-evaluation.json`, `tests/unit/test_cloud_security_vertical_slice.py`, `test_cloud_domain_models.py` | Offline unit evidence. Per `docs/verification/cloud-security.md` the cloud work is partly verified and no Cloud acceptance item is verified. | Exists, not executed (offline) | Seeded attack-path run on the real DB. A reproducible JSON evidence file with FP/FN reporting. |
| Z-011 Home simulator honesty | `tests/unit/test_home_*.py`, `tests/contract/test_device_provider.py`, `docs/evidence/home-ingest-latency.json`, `docs/HOME-REAL-DEVICE-GATE.md` | Offline only. | Exists, not executed (offline) | UI check that `SIMULATED` is shown (Playwright). Home DB integration. |
| Z-012 Third-party reuse | `apps/status-desk/domain`, `apps/status-desk/web`, `tests/fixtures/reference_third`, `scripts/new_app.py`, `check_reuse_boundary.py`, `tests/contract/test_reuse_guard.py`, `tests/e2e/reference-app.spec.ts` | Offline tests pass (57 passed, 1 skipped, this run). Guard has no valid baseline and no `reuse-proof.json`. | Exists, not executed | Proof file, recorded scaffold SHA, guard run against a real baseline, Status Desk DB run, Playwright run. |
| Z-013 Model adapter portability | `tests/contract/test_model_gateway_contract_suite.py`, `tests/unit/test_model_gateway_contract.py`, `tests/compat/test_strands_probes.py`, `docs/evidence/strands-probe-results.json` | Contract suite passes offline against fakes. | Exists, not executed (no live provider) | A second real provider passing the contract suite. A live model run. |
| Z-014 Observability | `tests/unit/test_tracing.py`, `test_observability_logging.py`, `test_mission_audit_observability.py` | Unit tests pass (this run and the matrix note). | Executed and passing (unit scope) | End-to-end mission trace with correlation IDs from a real run. OTLP export check. |
| Z-015 Security hygiene | `scripts/secret_scan.py`, `check_vuln_allowlist.py`, tests for both, `docs/THREAT-MODEL.md`, CI "Dependency and secret scans" job | Unit tests pass offline. The scans were not run against the repo. | Exists, not executed | A recorded dependency-audit run, repository secret-scan run and a security review report. `zogo_release/security` is empty. |

Status counts: Executed and passing: 2 (Z-002 platform scope, Z-014 unit scope). Exists, not executed: 13. Missing: 0 as a whole ID, but each non-green ID has missing parts listed above.

Known cross-cutting gaps: no mission-engine, Home or Cloud DB integration has run; no hosted deployment exists; no live model provider run exists. Lint and type checks reported errors in the mission-engine audit (7 ruff, 3 mypy, plus a duplicate `migrations.env` module that stops default mypy). I did not rerun them.

## 3. Git situation

Observed, which differs from the premise: `git rev-parse --show-toplevel` run in the workspace returns `C:/Users/kephotho/Devpost/ZOGO`, and `ZOGO/.git` exists. The home-directory root is therefore not the current git root. Nested repo state:

- One commit, `64b7635 first commit`, containing only `README.md`.
- Everything else is untracked, including `.env.example`, `.github/`, `.kiro/` and `.gitignore`. `git ls-files` lists one file.

Impact on the core-edit guard and release gate:

- A baseline SHA exists, but at that SHA the core packages do not exist. A diff against it classifies all core files as added, so the guard either fails on every file or, if it ignores untracked files, sees nothing. Neither result proves "no core edits".
- `docs/reuse/status-desk.md` already says the scaffold commit cannot be recorded. Z-012 requires a baseline that contains the core at the point the Status Desk scaffold was created.
- The release gate depends on `head_sha` and `status_porcelain`. With a dirty tree and unrelated history, any "clean tree at SHA" check fails or is meaningless.
- If the user's home directory also holds a `.git` (the earlier report), the nearest `.git` wins for commands run inside `ZOGO`, but tools run from outside could still resolve the home repo. I did not inspect it.

Fix needed before the guard means anything: commit the current core state as a maintainer baseline, then record that SHA in the reuse proof. Any Status Desk edits must then be tracked after it. A commit that includes `.env` must be avoided (check `.gitignore` first).

## 4. Human-verified items

- **OD-7 (CI action SHAs; tasks 11.6, 11.7): open.** SHAs and tags are present with a 2026-11-20 date, but `recorded_by` is empty in all five rows. No confirmation that a person looked them up. These cannot be treated as verified.
- **OD-8 (hosting quotas; task 18.3): open.** `docs/hosting-matrix.md` has no provider, date, source URL or verifier. Supabase pause and free-project figures are blank. `scripts/check_hosting_matrix.py` exists but would reject or flag the blanks.

## 5. Blockers in dependency order

1. **Git baseline.** Commit the core to the ZOGO repo (verify `.env` is ignored) and record the SHA. Everything in Z-012 and the release gate depends on it.
2. **Lint and type clean-up** (mission-engine ruff and mypy errors, duplicate `migrations.env`). The CI quality job fails without it.
3. **Migration review** for `mission_engine_0001` (REVOKE ordering, missing grants for `zogo_dispatcher`, missing TRUNCATE trigger, no `SKIP LOCKED`). Real-DB tests cannot be trusted until these are settled.
4. **Real-DB integration** for mission-engine, Home, Cloud and Status Desk with `ZOGO_TEST_DATABASE_URL`. Covers Z-002 (extended), Z-004 to Z-009, Z-010, Z-011.
5. **OD-7**: a person records CI action SHAs and fills `recorded_by`.
6. **OD-8**: a person selects providers and fills the hosting matrix from provider terms.
7. **Hosted deployment** of both reference apps and Status Desk, then write `scripts/verify_hosted.py` and capture hosted-run evidence (Z-003).
8. **Live model provider run** and a second provider through the contract suite (Z-013).
9. **Run scans and CI** remotely: secret scan, dependency audit, fresh-clone job (Z-001, Z-015).
10. **Reuse-validation tasks**: implement the empty `zogo_release` packages, write `reuse-proof.json`, run the gate. Check tasks only after executed evidence.

## 6. Commands for the user

Run these from `C:\Users\kephotho\Devpost\ZOGO` in PowerShell. They are suggestions; I ran none of the DB or git-write commands.

```powershell
# 1. Check what would be committed and that .env is ignored
git status --short
git check-ignore -v .env
# 2. After reviewing, create the baseline (stage by name, never `git add .` blindly)
git add .gitignore .gitattributes .env.example pyproject.toml package.json pnpm-workspace.yaml packages services workers domains scripts migrations tests docs .kiro .github apps
git commit -m "Baseline core before reuse validation"
git rev-parse HEAD

# 3. Static checks
uv run ruff check .
uv run mypy skeleton/packages/mission-core skeleton/packages/policy skeleton/packages/evidence skeleton/worker --explicit-package-bases

# 4. Real-DB integration (set the variable yourself; do not paste it into chat or commit it)
$env:ZOGO_TEST_DATABASE_URL = "<your test database URL>"
uv run alembic upgrade head
uv run pytest tests/integration -p no:cacheprovider

# 5. Reuse guard once a baseline SHA exists
uv run python scripts/check_reuse_boundary.py --app status_desk --baseline-sha <SHA from step 2>

# 6. Scans
uv run python scripts/secret_scan.py
uv run python scripts/check_vuln_allowlist.py
```

Human steps: look up each action SHA on GitHub and fill `recorded_by` in `docs/ci-action-pins.md` (OD-7). Read each provider's terms and fill `docs/hosting-matrix.md` with date, URL and your name (OD-8). Argument names for `secret_scan.py` and `check_vuln_allowlist.py` were not checked; run each with `--help` first.
