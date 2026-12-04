# Home-safety spec verification

Read-only audit. No source, test or spec file was changed. `.env` was not read. No database or
external service was contacted. All commands ran with `ZOGO_SKIP_DOTENV=1` and `-p no:cacheprovider`.

## Verdict

**Partially verified. Do not release as "Home complete".** 18 sub-tasks are checked. 11 are
supported by code and passing tests, 6 are only partly supported, and 1 (14.2) is checked but has no
implementation. The simulator-first safety posture holds: every Home model, route and document I
inspected carries `simulated`, containment is disabled, and no wording claims physical protection.
Everything database-, mission-, approval- or E2E-related is unbuilt, as MILESTONES.md says.

## Commands and results (re-run)

| Command | Result |
| --- | --- |
| Home tests: `test_home_api/boundaries/domain/evidence/ingestion.py` + `tests/contract/test_device_provider.py` | 34 passed |
| `pytest tests/unit tests/contract` (whole suite) | **4 failed, 761 passed, 20 skipped** (210 s) |
| `pytest -k "home or provider or device or containment or simulat or reading or scenario"` | 1 failed, 51 passed, 1 skipped |
| `ruff check` (Home package and Home tests) | 15 errors (8 auto-fixable): unused imports, unused locals (`incidents.py:37`, `rules.py:354`), `S101` assert in `ingestion.py:78`, E501, I001 |
| `ruff check` (repo) | Aborts: cannot parse `skeleton/template/pyproject.toml` (line 8, `{{app_id}}` placeholder) |
| `uv run mypy` (repo) | Starts. Fails with a duplicate module `migrations.env` (`skeleton/migrations/env.py` and `apps/status-desk/domain/migrations/env.py`) |
| `uv run mypy apps/zogo-home/domain/zogo_home` | 2 errors: `ingestion.py:73` (`ReadingIn \| None` assigned to `ReadingIn`), `ingestion.py:146` (`bool` passed where `Literal[True]` expected) |
| `pnpm --filter @zogo/home-web typecheck` | Pass |
| `pnpm --filter @zogo/home-web build` | Pass (JS 348.88 kB, 106.12 kB gzip) |

The four suite failures are `test_apps_api.py::test_cloud_and_home_are_discovered_from_installed_entry_points`,
`::test_loader_result_is_kept_for_the_readiness_check`, `test_env_templates.py::test_reference_app_templates_exist`
and `::test_discovered_apps_templates_complete`. They hard-code the app set `{cloud, home}` (or plus the
`reference_third` fixture) and now also see the installed `status_desk` app. They are not Home defects.
They are stale tests, and the reuse spec should own the fix. I did not edit them.

## MILESTONES.md claims

| Claim | Finding |
| --- | --- |
| 716 Home unit tests passed, 19 skipped | **Not reproduced.** The whole `tests/unit` + `tests/contract` suite has 785 tests (761 passed, 4 failed, 20 skipped). Home-specific files hold 34. 716 is not a Home count. It is most likely an older whole-suite figure. Reword it. |
| mypy could not start (`librt.base64` missing) | **Outdated.** mypy starts now. It reports the failures above instead. |
| Frontend typecheck/build passed | Confirmed. |
| 18 Home task items checked | Confirmed (count matches). |
| Containment fail-closed | Confirmed. `routes.py:663-664` raises `containment_disabled`. `containment.py:194` raises `fenced_tx_unavailable` when no factory is given. |

## Task table (checked tasks)

Evidence key: **V** = code present and covered by passing tests I ran. **P** = partly implemented or
tested. **U** = checked but not supported by code. I read tasks, file lists and grep hits. I did not
review every assertion in every test, so V means "present and green", not "exhaustively reviewed".

| Task | Claimed | Verified | Evidence |
| --- | --- | --- | --- |
| 1.1 Skeleton and primitives | [x] | V | `clock.py` (`VirtualClock`), `prng.py` (`derive_noise`), `namespace.py`, `limitations.py`, `banned_phrases.json`, `claims.py` exist. Tests in `test_home_domain.py`. Not independently checked: `scripts/home_core_allowlist.txt`, and the empty `registry`/`readings`/`rules`/... sub-package layout (the code is flat modules). |
| 1.2 HomeSettings | [x] | V | `settings.py`. `test_env_templates.py` runs (2 of its 4 tests fail only because of `status_desk`). `validate_action_provider` in `containment.py`. |
| 6.1 Reading schema, catalog | [x] | V | `readings.py`, `models.py:83-109` (`simulated_flag_mismatch`). `test_home_ingestion.py`. |
| 6.2 Scenario model and 8 files | [x] | V | 8 files in `apps/zogo-home/domain/scenarios/`. `print_scenario` in `simulator.py:23`. |
| 6.4 Reading and simulator tests | [x] | P | Task requires golden-file equality. `tests/fixtures/home/golden/` holds only `water_leak_basement_v1.json` (1 of 8 scenarios). 6.3 (generator and goldens) is unchecked, yet `generate_stream` exists. |
| 9.1 Rule catalog and `evaluate` | [x] | V | `rules.py` (`evaluate_rules`). Ruff finding `rules.py:354` unused `temperatures`. Named `evaluate_rules`, not `evaluate`. |
| 13.1 Provider Protocol and mapping | [x] | V | `containment.py` (`DeviceActionProvider`, `validate_action_provider`). |
| 13.2 SimulatorActionProvider | [x] | V | `containment.py`. Contract tests pass. Receipts are in-memory (`self._receipts`), not `home_sim_receipt` or `home_sim_device_state`, because no tables exist. |
| 13.4 check_preconditions and precheck Tool | [x] | P | The pure check exists (`devices.py:95`, `containment.py` `containment_precondition`). The name exists in `tools.py`, but nothing registers a `home_containment_precheck` Tool (no schemas, sensitivity or registry call). |
| 13.5 Provider contract tests | [x] | V | `tests/contract/test_device_provider.py` passes. |
| 14.2 `home_valve_close` adapter | [x] | **U** | No adapter. `tools.py` holds name constants only. No `provider_call_made`, `precondition_failed`, `db_writing`, `approval_mandatory` or Action_Receipt write exists in `apps/zogo-home/domain`. MILESTONES and the threat model describe `home_valve_close` as requiring approval and fenced execution. No code enforces this yet. |
| 15.1 Readback verdict functions | [x] | V | `verifiers.py` (`counting_readings`, `verdict_valve_closed`, `verdict_flow_stopped`, `verdict_readback_fresh`). |
| 15.4 Containment verification tests | [x] | P | Verifier tests exist (`test_home_evidence.py`). I did not map each required case (`valve_stuck_open`, silent flow sensor, missing verifier, one fixture per `containment_status`) to a test. Treat as unconfirmed. |
| 22.1 Scaffold `apps/zogo-home/web` | [x] | P | `src/` contains only `main.tsx` (about 40 lines). There is no TanStack Query, no Zod response schemas, no API client, no `X-Zogo-Tenant` handling. Typecheck and build pass. |
| 22.2 Shared state and simulation components | [x] | P | Only `SimulatedRecord` (rejects a missing flag with `role="alert"`), a banner and a footer disclaimer exist, inline in `main.tsx`. No loading, empty, error or success components. No Vitest test found. The banner is inside `SimulatedRecord`, not verified to be the first element of `main`. |
| 24.1 README and real-device gate | [x] | V | `README.md` limitations and disclaimer. `docs/HOME-REAL-DEVICE-GATE.md` exists (contents not reviewed line by line). |
| 24.2 THREAT-MODEL, DEPLOYMENT, compatibility | [x] | V | Home sections present in all three. `home_purge.py` exists (`skeleton/packages/platform_core/zogo/scripts/`). Compatibility records provider status only. Probe P4 was not checked. |
| 24.5 Sync specs and decisions | [x] | P | Several unchecked tasks (1.3, 1.4, 6.3) describe things that now exist in part, and the spec still says `home_core_allowlist`/H1-H10 are pending. `design.md` was not re-read. The sync is not demonstrable. |

Counts: **V 11, P 6, U 1** (total 18).

## Specific checks

- **Simulated flag**: `ReadingIn` enforces `simulated == (source == simulator)`. `SensorReading`, `Incident`,
  report and capability models use `Literal[True]` or default `True`. Route responses set `simulated: True`.
  Gap: `ingestion.py:146` passes a plain `bool` into `SensorReading` (mypy). Real-source readings are
  therefore blocked only at runtime, not by the type. `models.py:84` leaves `ReadingIn.simulated` a free `bool`.
  No database column or CHECK exists (task 2.1 unchecked), so persisted records cannot be shown to carry the flag.
- **SIMULATED labelling**: the web banner reads "SIMULATED: ... No physical device is operated", and the
  footer says it is not a replacement for certified systems. Server limitations include `simulated_data`. The
  H10 banned-phrase scan is not implemented (1.4 unchecked), so the "no physical protection" wording is
  checked by grep only. I found no claim of real protection. README and threat model state the opposite.
- **Fail-closed containment**: confirmed (see above). No code path can run a close without a factory.
  However `approval_gate` and `verify_readback` in `containment.py` are standalone functions that no
  mission or tool calls.
- **Tool names**: `tools.py` lists 7 underscore names, 6 read plus `home_valve_close`, matching RD-4 and RD-13.
  These are strings only. No registry registration exists.
- **Entry point and duplication with platform-foundation 10.2**: `apps/zogo-home/domain/pyproject.toml` declares
  `home = zogo_home.manifest:get_app_definition`, and `manifest.py` implements it with
  `definition_from_package`. This matches task 1.3 and RD-15. There is **one** manifest, not a duplicate
  skeleton. The code of 1.3 is therefore mostly present: `HOME_MODULES` (7 modules), `get_app_definition`.
  Task 1.3 stays unchecked for good reason: `register_home` (manifest.py) is a stub that only checks
  that five registries exist and registers nothing, and it is not called from API or Worker startup. The
  modules are `ModuleStub` placeholders. Only `home_routes` has a store and router. The manifest lists
  `modules: - home_tools` among others (not fully reviewed against the seven-module requirement). The
  "zero changed files" loader test was not found. The entry-point loader works (the Home tests that load it pass).
- **`apps/zogo-home/web` vs platform-foundation 16.4**: no conflict found. 16.4 created the directory
  (`package.json`, `amplify.yml`, `.env.example`, `main.tsx`) and Home 22.1 claims that same scaffold.
  The spec 22.1 content (Query, Zod, client) was not added on top, so 22.1 overlaps and is incomplete
  rather than conflicting. Nothing duplicates it.
- **Strict Home rules**: no `eval`/`exec` found by sampling. Not scanned systematically (H5 unbuilt).

## Acceptance items

| Item | Status | Reason |
| --- | --- | --- |
| Z-006 | Not met | Needs database, RLS and tenant isolation (tasks 2.x, 3.x unchecked) and `ZOGO_TEST_DATABASE_URL`. Not run. |
| Z-007 | Not met | Needs restart recovery and mission/worker wiring (tasks 14.x, 16-18, 23 unchecked). `home_valve_close` has no adapter. |
| Z-009 | Not met | Needs the approval gate on an executing mission. `approval_gate` exists as an unwired function only. |
| Z-011 | Partial (simulator only) | Pure verdict functions and the simulator provider are tested in memory. No Reading, receipt or readback is persisted, and no mission reaches a terminal state. |

## Unchecked required tasks by group (from the task file)

Counts are from MILESTONES.md (126 total, 18 checked, so 108 open). I did not recount them. Optional
property-test sub-tasks (marked `*`) are among the 108. Listed requirements below are the required ones I saw.

- **1 Skeleton**: 1.3 (`register_home` and startup call), 1.4 (H1-H10 checks), 1.5 (settings/manifest tests)
- **2 Migration/RLS**: 2.1, 2.2, 2.3
- **3 Models/repositories**: 3.1, 3.2, 3.3 (`models.py`, `repositories.py` exist but are in-memory and unchecked)
- **4 Privacy/registry service**: 4.1, 4.2, 4.3 (`privacy.py` exists)
- **5, 11 Checkpoints**
- **6**: 6.3 (stream generator and 8 goldens; 7 goldens missing)
- **7 Ingestion/simulation/routes**: 7.1-7.5
- **8 Freshness**: 8.1, 8.2
- **9**: 9.2 (correlation), 9.3 (fixtures)
- **10 Incident assessor**: 10.1-10.5
- **12 Agent/claims/citations**: 12.1-12.5 (`claims.py`, `agent.py` exist, unchecked)
- **13**: 13.3
- **14 Containment tools/approval/fencing**: 14.1, 14.3, 14.4, 14.5 (14.2 is checked but unbuilt)
- **15**: 15.2, 15.3
- **16-21, 23**: mission types, incident/containment API, report, authorization, observability, E2E (all open per MILESTONES.md; not itemised here)
- **22**: 22.3 onward (pages, API client, accessibility, Vitest, Playwright)
- **24**: 24.3, 24.4 (retention/evidence checks)

## Discrepancies and risks

1. 14.2 is checked without an implementation. Uncheck it, or implement it before relying on "containment adapter" claims.
2. 22.1, 22.2, 13.4, 6.4, 15.4 and 24.5 overstate their scope (see table).
3. MILESTONES.md "716 tests" and "mypy cannot start" are stale or wrong. Replace with: whole suite 761 passed, 4 failed, 20 skipped; mypy starts and fails.
4. Four tests fail because they assume only `cloud` and `home` are installed. Fix them in the reuse spec, not by loosening them: assert `{cloud, home}` is a subset, with the fixture and `status_desk` accounted for explicitly.
5. mypy fails repo-wide (duplicate `migrations.env`). Add `--exclude` or `explicit_package_bases` for `apps/status-desk/domain/migrations`. Home itself has 2 type errors, both in `ingestion.py`.
6. Ruff: 15 Home findings, and the repo-wide run aborts on `skeleton/template/pyproject.toml`. Exclude `_template` in ruff config. Neither is fixed here.
7. `register_home` is a stub that silently succeeds. If an unfinished Home were started with it, nothing would signal that no tools are registered. It is acceptable only while containment stays disabled.
8. Receipts and Home state live in memory. A restart loses them. Z-007 cannot be claimed.
9. No PostgreSQL evidence of any kind. `ZOGO_TEST_DATABASE_URL` was not used or read.

## Commands for you to close the gaps

```powershell
# 1. Safe lint fixes in Home only (review the diff first; 3 fixes are "unsafe" and need your judgement)
uv run ruff check apps/zogo-home/domain tests/unit/test_home_*.py tests/contract/test_device_provider.py --fix

# 2. Re-run Home tests
$env:ZOGO_SKIP_DOTENV='1'; uv run pytest -p no:cacheprovider -q tests/unit/test_home_api.py tests/unit/test_home_boundaries.py tests/unit/test_home_domain.py tests/unit/test_home_evidence.py tests/unit/test_home_ingestion.py tests/contract/test_device_provider.py

# 3. Whole suite (expect the 4 status_desk failures until those tests are updated)
$env:ZOGO_SKIP_DOTENV='1'; uv run pytest -p no:cacheprovider -q tests/unit tests/contract

# 4. Home type check
uv run mypy apps/zogo-home/domain/zogo_home

# 5. Frontend
pnpm --filter "@zogo/home-web" typecheck
pnpm --filter "@zogo/home-web" build

# 6. Database acceptance (Z-006, Z-007, Z-009), after you set up a disposable PostgreSQL
$env:ZOGO_TEST_DATABASE_URL='<your disposable test database URL>'
uv run alembic upgrade head
uv run pytest -p no:cacheprovider -q tests/integration -k home
```

Then update `MILESTONES.md` (test counts, mypy statement) and uncheck 14.2.
