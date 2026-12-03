# ZOGO Milestones

## Task reconciliation (2026-11-19, supersedes the audit below)

Every `tasks.md` checkbox was re-checked against code and tests. A task is checked only when every sub-bullet is implemented and an existing test covers it. Database tasks without an executed run stay unchecked ("DB run pending"). No tests were run during this pass; it is evidence-on-disk only.

| Spec | Checked | Total | Report |
|---|---:|---:|---|
| Platform foundation | 59 | 102 | `docs/verification/platform-foundation-reconciliation.md` |
| Mission engine | 57 | 98 | `docs/verification/mission-engine-reconciliation.md` |
| Agent runtime | 7 | 102 | `docs/verification/agent-runtime-reconciliation.md` |
| Cloud security | 4 | 116 | `docs/verification/cloud-security-reconciliation.md` |
| Home safety | 13 | 143 | `docs/verification/home-safety-reconciliation.md` |
| Reuse validation | 2 | 146 | `docs/verification/reuse-validation-reconciliation.md` |
| **All specs** | **142** | **707** | |

Many unchecked tasks are partial (code exists, tests or DB evidence missing); each report lists them separately.

## Verification audit (2026-11-19)

Six read-only audits, one per spec, re-checked every checked task against code, tests and recorded runs. Full reports are in `docs/verification/<spec>.md`. This section supersedes the claims further down where they disagree.

| Spec | Checked tasks | Verified (offline or DB) | Implemented, evidence missing | Discrepancy | Verdict |
|---|---:|---:|---:|---:|---|
| Platform foundation | 54 (40 required leaf + checkpoints) | 33 (9 on Supabase PG17) | 3 | 4 | Substantially done, not closed |
| Mission engine | 43 | 17 | 11 | 15 | Not accepted |
| Agent runtime | 22 | 8 | 9 (+1 not verified) | 4 | Not accepted |
| Cloud security | 3 | 3 | 0 | 0 | Early stage, about 56 required tasks open |
| Home safety | 18 | 11 | 6 partial | 1 | Partial |
| Reuse validation | 0 | 0 | n/a | n/a | Not started as tasks; some scripts exist |

### Acceptance IDs with executed, passing evidence

- Z-002 (auth and tenant isolation), platform scope only: 39 integration tests passed on Supabase PG17.
- Z-014 (observability), unit scope only.
- All other Z items have test files or scripts at most, with no real-database, hosted or live-provider run.

### Corrections to the claims below

- "Ruff and mypy passed" is false today. Repo-wide `ruff` aborts on `domains/_template/pyproject.toml` template tokens, and `mypy` aborts on a duplicate `migrations.env` module (`domains/status-desk/migrations/env.py`). Per-spec runs show Ruff and mypy errors in mission-engine, agent-runtime, Cloud and Home code.
- "654 tests passed" (agent runtime), "113 tests" (Cloud) and "716 Home unit tests" were not reproducible. The whole unit plus contract tree currently has about 785 tests: 761 passed, 4 failed, 20 skipped.
- The 4 failures are in `test_apps_api.py` and `test_env_templates.py`, which expect exactly the `cloud` and `home` apps and now also see `status_desk`.
- Strands is pinned (`strands-agents==1.65.0`) although probes C1 to C8 only check attribute presence. `StrandsRuntime` is a facade and does not drive Strands.
- Mission engine: `ToolInvoker`, `PolicyService`, the approval lifecycle methods, `ActionExecutor`, `FencedTxFactory`, `EvidenceService` and `MissionService.reconcile`/`cancel` are missing although tasks naming them are checked. Migration `mission_engine_0001` changes a function owner before revoking, the pattern that already failed on Supabase.
- Home task 14.2 (`home_valve_close` adapter) is checked but not implemented.
- Git: the repository root is `Devpost/ZOGO` with one commit containing only `README.md`. Everything else is untracked, so the core-edit guard has no baseline and Z-012 cannot be proven yet.

### Next actions in dependency order

1. Fix the repo-wide toolchain breaks (`_template` exclusion for ruff, distinct module name for status-desk migrations for mypy) and the 4 `status_desk` test expectations.
2. Commit a baseline so the core-edit guard and CI can run.
3. Re-open the mission-engine discrepancy tasks, fix `mission_engine_0001` ordering, then write and run its integration tests on the database.
4. Un-pin Strands or run real probes; mark agent-runtime 1.2, 15.4 and 16.1 as not done.
5. Run `tests/integration/test_readiness_integration.py` on the database to close platform task 13.1.
6. Continue Cloud and Home vertical slices, then reuse validation and release evidence.

---
## Status Summary

This document records only milestones with repository, test, or persisted spec evidence. It does not mark database, live-provider, hosted, or acceptance items complete when they lack executable evidence.

| Area | Completed evidence items | Remaining unchecked items | Status |
|---|---:|---:|---|
| Platform foundation | 54 | 48 | Reported complete by the project owner |
| Mission engine | 43 | 55 | Unit/core work complete; database acceptance blocked |
| Agent runtime | 22 | 80 | Contract/fake/runtime work substantially present; live and integration evidence incomplete |
| Cloud security | 3 | 113 | Foundation and static boundaries complete |
| Home safety | 18 | 126 | Partial implementation complete; database/service/E2E work remaining |
| Reuse and release validation | 0 | 146 | Not started from persisted task evidence |

## Achieved Milestones

### Completed Task Index

#### Platform Foundation

- [x] 54 tasks were reported complete by the project owner and retained as baseline prerequisites.

#### Mission Engine

- [x] Tasks 1.1-1.7
- [x] Tasks 2.1, 2.3, 2.5, 2.8, 2.12
- [x] Task 3 checkpoint
- [x] Tasks 4.1-4.2
- [x] Tasks 5.1-5.2, 5.5
- [x] Tasks 6.1-6.4
- [x] Tasks 7.1, 7.4, 7.6, 7.8, 7.10
- [x] Tasks 8.1, 8.4, 8.7
- [x] Tasks 9.1-9.2
- [x] Tasks 10.1-10.2
- [x] Tasks 11.1, 11.4
- [x] Tasks 12.1-12.3
- [x] Task 13 checkpoint
- [x] Tasks 14.1, 14.3-14.4

#### Agent Runtime

- [x] Tasks 1.1-1.2
- [x] Task 3.1
- [x] Tasks 4.1-4.3, 4.5
- [x] Tasks 6.2-6.3
- [x] Tasks 7.3, 7.6
- [x] Tasks 9.1-9.2
- [x] Task 12.1
- [x] Tasks 15.4, 15.7
- [x] Tasks 16.1, 18.1
- [x] Tasks 19.1-19.3

#### ZOGO Cloud

- [x] Task 1.1
- [x] Task 1.2

#### ZOGO Home

- [x] Tasks 1.1-1.2
- [x] Task 6.1
- [x] Task 6.2
- [x] Task 6.4
- [x] Task 9.1
- [x] Tasks 13.1-13.2, 13.4-13.5
- [x] Task 14.2
- [x] Task 15.1
- [x] Task 15.4
- [x] Tasks 22.1-22.2
- [x] Tasks 24.1-24.2, 24.5

### Platform Foundation

- [x] Repository structure and package manifests were established.
- [x] Full-stack foundation tasks reported complete by the project owner.
- [x] Authentication, tenant isolation, data migrations, API/UI foundations and app registry work are considered completed baseline prerequisites.

Evidence limitation: preserve the platform acceptance matrix and integration evidence in its completed spec tasks.

### Mission Engine

- [x] Mission schemas, enums, Pydantic models and domain errors are implemented.
- [x] Mission-engine Alembic revisions, RLS, constraints, grants and database triggers are implemented.
- [x] Migration guard and revision tests are represented in the spec.
- [x] Transition table and pure transition function are implemented.
- [x] Canonical JSON, request hashes, Action_Hash and plan validation are implemented.
- [x] Scheduler, retry, deadlines and identity-key logic are implemented.
- [x] Scoped and fenced transactions are implemented.
- [x] Mission, task, dispatch, approval, receipt, evidence and event repositories are implemented.
- [x] Mission creation and transition services are implemented.
- [x] Terminal hooks are implemented.
- [x] Dispatch and worker lifecycle are implemented.
- [x] Tool registry, policy evaluation, approvals and startup policy checks are implemented.
- [x] Fenced transaction tool wiring is implemented.
- [x] Action execution, reconciliation and cancellation are implemented.
- [x] Evidence ingestion and verification are implemented.
- [x] Mission API and report/UI surfaces are implemented.
- [x] Audit/observability work added for mission spans, metrics, redaction and terminal logging.
- [x] Mission unit suite passed: 58 tests.
- [x] Audit/observability suite passed: 13 tests.
- [x] Mission-related Ruff checks passed.
- [x] Mission-related mypy check passed for 9 source files.
- [x] `python scripts/validate_workspace.py --fast` passed.

Executed tasks: 43 checked items across the mission-engine task list.

### Agent Runtime

- [x] `agent-runtime` and `model-gateway` package skeletons are implemented.
- [x] Import-boundary static checks are implemented.
- [x] Runtime settings and `.env.example` entries are implemented.
- [x] `ModelGateway` protocol, usage/cost, fake gateway, resilient gateway and retry/rate-limit components are implemented.
- [x] Fake runtime and the agent-runtime contract harness are implemented.
- [x] Tool broker and broker wiring are implemented.
- [x] Prompt assembly and structured output validation/repair are implemented.
- [x] Agent-run persistence contract fixture is implemented.
- [x] Gated provider contract and compatibility probe work is implemented.
- [x] Injection corpus and compatibility documentation checks are implemented.
- [x] Unit/contract/compat verification passed: 654 tests passed, 20 skipped.
- [x] Additional focused verification passed: 5 tests passed, 1 skipped.
- [x] `python scripts/validate_workspace.py --fast` passed.

Executed tasks: 22 checked items across the agent-runtime task list.

### ZOGO Cloud

- [x] Cloud package skeleton, settings and manifest stub are implemented.
- [x] Cloud static boundaries C1-C7, C9-C10 are implemented.
- [x] Cloud remediation approval behavior fails closed with HTTP 503.
- [x] Tenant-scoped Cloud route/store behavior and environment templates are implemented.
- [x] Cloud-focused verification passed: 113 tests.
- [x] Targeted Cloud Ruff and mypy checks passed.
- [x] `python scripts/validate_workspace.py --fast` passed.

Execution constraints:

- GitHub integration remains stub/fixture-only.
- Scan import/parsing and broad Cloud feature groups remain incomplete.
- Database acceptance remains unverified without `ZOGO_TEST_DATABASE_URL`.

Executed tasks: 3 checked items across the Cloud task list.

### ZOGO Home

- [x] Home package skeleton and deterministic primitives are implemented.
- [x] Home settings and `.env.example` entries are implemented.
- [x] Reading schema and sensor catalog are implemented.
- [x] Scenario model and eight scenario files are implemented.
- [x] Reading and simulator unit tests are implemented.
- [x] `home-rules-v1` rule catalog/evaluator is implemented.
- [x] Simulator provider and provider contracts are implemented.
- [x] Precondition and containment adapter/provider work is implemented.
- [x] Containment readback verdict and verification tests are implemented.
- [x] Home frontend scaffold and shared simulation components are implemented.
- [x] README, real-device gate, threat model, deployment and compatibility documents are implemented.
- [x] Home frontend typecheck/build passed.
- [x] 716 Home unit tests passed, 19 skipped in the persisted verification run.
- [x] 62 focused provider/scope/contract tests passed.
- [x] `python scripts/validate_workspace.py --fast` passed.
- [x] 18 Home task items are checked in the task list.

Execution constraints:

- Containment remains fail-closed until approval and fenced executor integration is complete.
- Migrations/RLS repositories, ingestion services, incident and mission wiring, full API flows, observability and E2E remain incomplete.
- PostgreSQL integration is blocked by a dirty test database and missing `ZOGO_TEST_DATABASE_URL`.
- Mypy could not start because `librt.base64` is missing.

### Reuse and Release Validation

- [ ] No reuse-validation task is currently checked.
- [ ] Third-app reuse proof remains incomplete.
- [ ] Core-edit guard and release scripts remain incomplete.
- [ ] Hosted and acceptance evidence remains incomplete.

## Blocked Acceptance Items

- Z-004, Z-006, Z-007, Z-008 and Z-009: blocked locally because `ZOGO_TEST_DATABASE_URL` is unset.
- Z-011: only partial simulator evidence; full database and end-to-end evidence remain pending.
- Z-014: unit observability evidence exists, but full mission trace acceptance remains incomplete.
- Z-001 to Z-003, Z-010, Z-012, Z-013 and Z-015: no complete executable evidence has been recorded.
- Live provider/model portability: contract work exists, but a live provider or hosted result must not be claimed.
- Hosted Cloud/Home deployments: no hosting evidence is recorded.

## Next Milestone Gate

Before the next release milestone, complete:

1. PostgreSQL integration setup and clean migration verification.
2. Remaining Mission Engine acceptance integration tests.
3. Remaining Agent Runtime persistence, live-gate and Strands evidence.
4. Cloud feature vertical slices and database acceptance.
5. Home database repositories, mission wiring, approval/fencing and E2E flows.
6. Reuse-validation scripts and the Status Desk third application.
7. Release evidence registration and acceptance-matrix updates.

