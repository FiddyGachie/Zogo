# Cloud security spec verification (read-only audit)

Scope: `.kiro/specs/cloud-security/tasks.md`. No source, test or spec file was changed. `.env` was not read. No database, Git provider or external service was contacted. Commands ran with `ZOGO_SKIP_DOTENV=1` inline and `-p no:cacheprovider`.

## Verdict

**Partially verified. The 3 checked tasks are genuine and tested. The "113 tests passed" figure could not be reproduced.**

- Tasks 1, 1.1 and 1.2 exist and their tests pass.
- Cloud-focused ruff and mypy are not clean, even though MILESTONES.md says "Targeted Cloud Ruff and mypy checks passed".
- Much more Cloud code exists in `apps/zogo-cloud/domain/zogo_cloud/` than the 3 checked tasks. The unchecked tasks have no recorded executed evidence, so they stay unchecked.
- No Cloud acceptance item (Z-006, Z-008, Z-009, Z-010) is verified.

## Task table

| Task | Claimed | Verified status | Evidence |
|---|---|---|---|
| 1 Domain skeleton and static checks (parent) | [x] | Verified | Children 1.1 and 1.2 verified. |
| 1.1 Package skeleton, settings, manifest stub | [x] | Verified, one gap | `apps/zogo-cloud/domain/zogo_cloud/{settings,manifest,app}.py` and `apps/zogo-cloud/domain/pyproject.toml` (entry point `cloud = "zogo_cloud.app:get_app"`, group `zogo.apps`) exist. `tests/unit/test_cloud_settings.py` passes. Cloud is discovered through the entry point. Gap: the repository subpackages hold few modules. The `repositories/` and `services/` packages have only `__init__.py`. Unit tests only; no database. |
| 1.2 Static boundary checks C1-C7, C9, C10 | [x] | Verified at unit level | `check_cloud_boundaries` in `scripts/validate_workspace.py` (lines ~600-850). `tests/unit/test_validate_workspace.py -k cloud`: 10 passed. These tests cover pass/fail fixtures for core import, core identifier, forbidden import and dynamic code, provider writes, route DB import, doc claims, wrong entry point and fenced-factory allowlist. `python scripts/validate_workspace.py --fast` exit 0. |
| 1.3 Tests for static checks (optional) | [ ] | Not done as specified | The spec names `tests/unit/test_cloud_boundaries.py`, which does not exist. Equivalent tests are in `test_validate_workspace.py`. |

Unchecked required tasks by group (all have no checkmark):

- **Migration:** 2.1, 2.2, 2.3. `skeleton/migrations/versions/cloud_security_0001.py` exists but is not marked done and has no database evidence.
- **Models and repositories:** 3.1, 3.2.
- **Secret detector:** 5.1.
- **Git provider:** 6.1, 6.2.
- **Parsers:** 7.1, 7.2, 7.3.
- **Scan importers:** 8.1, 8.2.
- **Evidence:** 9.1, 9.2, 9.3.
- **Rules and ingest:** 11.1, 11.2.
- **Graph:** 12.1.
- **Risk:** 13.1, 13.2.
- **Forecast:** 14.1, 14.2.
- **Agent:** 16.1, 16.2, 16.3, 16.4.
- **Remediation:** 17.1, 17.2, 17.3, 17.4.
- **Verifiers:** 18.1, 18.2.
- **Missions:** 19.1, 19.2, 19.3.
- **API:** 21.1, 21.2, 21.3, 21.4.
- **Web UI:** 22.1, 22.2, 22.3, 22.4.
- **Evaluation:** 23.1, 23.2, 23.3.
- **Security tests:** 24.1, 24.2, 24.3, 24.5. Task 24.4 does not appear in the list I reviewed.
- **Observability and docs:** 25.1, 25.2, 25.3, 25.4.
- Optional property and test sub-tasks (`*`) are unchecked everywhere.
- Checkpoint tasks (4, 10, 15) and later checkpoints are unchecked.

Counts: 3 checked ([x]), 0 checked but unverified, about 56 unchecked required leaf tasks. I did not read the tail of tasks.md past task 17.3 in full, so the exact count for later groups comes from the grep of leaf task lines.

## Reproduced commands

| Command | Result |
|---|---|
| `uv run pytest -p no:cacheprovider -q tests/unit/test_cloud_domain_models.py tests/unit/test_cloud_security_vertical_slice.py tests/unit/test_cloud_settings.py tests/unit/test_cloud_store.py tests/unit/test_cloud_tool_registration.py` | **51 passed** |
| `uv run pytest ... tests/unit -k "cloud or Cloud"` | **65 passed, 1 failed**, 706 deselected |
| Cloud files plus `test_validate_workspace.py`, `test_app_registry.py`, `test_env_templates.py`, `test_apps_api.py`, `test_app_naming.py` | **121 passed, 4 failed** |
| `uv run ruff check apps/zogo-cloud/domain tests/unit/test_cloud_*.py` | **60 errors**: 48 E501, 4 F401, 3 S324, 2 I001, 1 UP035, 1 UP012, 1 B007 (8 auto-fixable) |
| `uv run mypy apps/zogo-cloud/domain` | **29 errors in 9 files** (e.g. `manifest.py:88` ToolRegistration kwargs typing, `scans/importer.py`, `ingest/versions.py`, `forecast/builder.py`) |
| `python scripts/validate_workspace.py --fast` | exit 0 |

The 4 failures are not Cloud logic bugs. `test_apps_api.py::test_cloud_and_home_are_discovered_from_installed_entry_points` and two `test_env_templates.py` tests expect exactly `cloud, home` (plus a reference-third fixture) but now also find `status_desk`, a third app that was installed. A fourth failure (`test_loader_result_is_kept_for_the_readiness_check`) has the same cause. These tests need updating by their owner. I did not edit them.

## MILESTONES.md claim check

| Claim | Result |
|---|---|
| Static boundaries C1-C7, C9-C10 | Confirmed (10 Cloud boundary tests, `--fast` validation passes). |
| Remediation fails closed with 503 | Confirmed. `tests/unit/test_cloud_store.py:121-180` asserts `remediation_policy_misconfigured` with status 503 and that the remediation stays `pending_approval` and the finding stays `open`. This is a unit test on an in-memory store, not a real approval path. |
| "113 tests passed" | **Not reproduced.** The five Cloud files give 51, and the broader selections give 65 to 121 with failures. The command and file list behind 113 are not recorded in MILESTONES.md. |
| "Targeted Cloud Ruff and mypy checks passed" | **Not reproduced.** 60 ruff and 29 mypy errors on `apps/zogo-cloud/domain` today. A narrower target may have passed earlier. |
| Executed tasks: 3 | Confirmed (tasks 1, 1.1, 1.2). |
| GitHub integration stub/fixture only | Consistent. `providers/github.py` uses httpx and has not been checked against a live provider. See the risk below. |

## Registration, tool names, scanners

- **Entry point:** `apps/zogo-cloud/domain/pyproject.toml` declares exactly one entry point in `zogo.apps`. `zogo_cloud/app.py::get_app` returns the definition from `manifest.py`. `manifest.py` calls `definition_from_package`, which reads `apps/zogo-cloud/domain/manifest.yaml`. This is one source, not two, so there is no duplication or conflict with platform-foundation 10.2. `manifest.yaml` lists the six module names the spec requires.
- **Gaps against the spec skeleton:** `CLOUD_MODULES` registers `ModuleStub` objects for five of the six modules and real `CLOUD_ROUTES` only for `cloud_routes`. `routes.py`, `store.py` and `models.py` are flat modules, not the `routes/`, `repositories/` and `services/` layout the spec calls for. The store is in-memory (`CloudStore`), so tenant isolation is not yet database enforced.
- **Tool names:** all 17 registered names use underscores (`cloud_repo_get_metadata`, `cloud_issue_create`, `cloud_patch_propose`, and so on). No dotted names. `cloud_issue_create` has `approval_mandatory=True`.
- **Permission strings** use dots (`cloud.repo.read`), as specified.
- **Scanners:** the docs make no claim that ZOGO runs or connects to a scanner. `scans/importer.py` is described as a file importer. The C7 check rejects scanner phrases in docs.

## Acceptance status

| Item | Status | Reason |
|---|---|---|
| Z-008 Evidence provenance | Not verified | Unit-level models exist. No evidence builder task is checked and no database test links every finding to evidence. |
| Z-010 Predictive security | Not verified | Scorer, graph and forecast modules exist but tasks 12-14 and the seeded evaluation (23.x) are unchecked. No golden-vector or seeded-evaluation result is recorded. |
| Z-006 Approval gates | Not verified | Only the in-memory 503 fail-closed test. The remediation Tools and real approval flow (17.3, 19.x) are unchecked. |
| Z-009 Verification truthfulness | Not verified | Verifier modules exist. Tasks 18.1 and 18.2 are unchecked and no mission-level test shows a failed verifier blocks success. |

## Discrepancies and risks

1. **Lint and type debt.** The MILESTONES.md Ruff and mypy claim does not hold for the current tree (60 and 29 errors).
2. **Unreproducible test count.** 113 is not tied to a command.
3. **Code ahead of evidence.** Many modules exist without checked tasks or tests. Do not report them as complete.
4. **In-memory store.** Tenant isolation and RLS (Z-008 and similar) are not exercised against PostgreSQL. `skeleton/migrations/versions/cloud_security_0001.py` is unexecuted here.
5. **`GitHubAdapter` calls real httpx endpoints** by default (`https://api.github.com`). Tests never contacted it in this audit, and no live-provider check is recorded. Keep it labelled stub/fixture-only.
6. **Third-app regression tests.** Four platform tests fail since `status_desk` was added. They are outside the Cloud spec but show up when Cloud and registry tests run together.
7. **Spec file naming.** `tests/unit/test_cloud_boundaries.py` (task 1.3) is absent.
8. **`.hypothesis` and caches** are present in the workspace root. Other auditors running in parallel may race on them.
9. **Report limits.** I did not read tasks 17.3 to 25.4 text in full, only their titles.

## Commands for you to close the gaps

Run from the repository root in PowerShell.

```powershell
$env:ZOGO_SKIP_DOTENV='1'
# 1. Lint and types for Cloud
uv run ruff check apps/zogo-cloud/domain tests/unit/test_cloud_*.py --fix
uv run mypy apps/zogo-cloud/domain
# 2. Cloud unit tests
uv run pytest -p no:cacheprovider -q tests/unit/test_cloud_domain_models.py tests/unit/test_cloud_security_vertical_slice.py tests/unit/test_cloud_settings.py tests/unit/test_cloud_store.py tests/unit/test_cloud_tool_registration.py
# 3. Static boundaries
uv run pytest -p no:cacheprovider -q tests/unit/test_validate_workspace.py -k cloud
python scripts/validate_workspace.py --fast
# 4. Database acceptance (needs your own test database URL, never commit it)
$env:ZOGO_TEST_DATABASE_URL='<your test database url>'
uv run pytest -p no:cacheprovider -q tests/integration -k cloud
```

After that, record the exact command and count in MILESTONES.md, fix the `status_desk` expectations in `test_apps_api.py` and `test_env_templates.py`, and tick tasks only when each has executed test evidence.
