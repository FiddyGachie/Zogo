# Implementation Plan: Reuse and Release Validation

## Overview

This plan implements `requirements.md` and `design.md` of the reuse-validation spec. It adds no product behaviour. It builds the shared script library (`scripts/zogo_release/`), the checks, the third reference app (Status Desk), the CI workflows, the evidence recorder, the release gate and the claims check. All code is Python 3.12 (typed, `mypy --strict` on public interfaces) except the Status Desk frontend (React, TypeScript, Vite). The design uses concrete Python and TypeScript, so no language question applies.

Every task lists the requirement numbers it implements (for example `2.1` is Requirement 2 criterion 1; `PF 8` is platform-foundation Requirement 8) and a `Verification` command. Tests are written together with the code they cover. Property tests are optional sub-tasks marked with an asterisk after the checkbox and tagged with the design property number (39 properties, each in its own sub-task). Mutation tests that prove a script can fail are regular sub-tasks.

No task in this plan is complete. Nothing here claims a hosted demo, a live provider call or an acceptance item as done. Evidence comes only from executed runs recorded by `scripts/record_evidence.py`. Evidence entries under `docs/evidence/acceptance/` are never written by hand and no task creates them.

## Prerequisites

- All five other specs are implemented and their tests run: `platform-foundation` (PF), `mission-engine` (ME), `agent-runtime` (AR), `cloud-security` (CS) and `home-safety` (HS).
- `docs/ACCEPTANCE-MATRIX.md` rows `Z-001` to `Z-015` exist.
- Python 3.12 or later, `uv`, Node.js, `pnpm`, `git` and a PostgreSQL 15 or later server on the host. No Docker, no Kubernetes.
- Version pins are recorded in `docs/compatibility.md` only after compatibility probes P1 to P4 of the design have run.

## Resolved decisions and human-verification items

The user accepted every decision of `design.md` section "Resolved Decisions". No task is blocked by a decision. Two steps need a person, and one conflict with platform-foundation is open.

| Id   | Resolution                                                                                                                                       | Tasks affected                               |
| ---- | ------------------------------------------------------------------------------------------------------------------------------------------------ | -------------------------------------------- |
| OD-1 | Apps are discovered through `zogo.apps` entry points read by the platform-foundation App_Loader (PF R8.17 to R8.21). This plan writes no loader. | 5.1 to 5.6, 6.1, 6.4, 6.10, 6.13, 6.14, 13.5 |
| OD-2 | `platform.tenant.is_demo` and the Tenant_Factory exist (PF R14.11 to R14.13). This plan writes no migration.                                     | 14.1 to 14.4                                 |
| OD-3 | Three path classes (allowed, neutral, core) read from `scripts/reuse_boundary_paths.json`; neutral is checked before core.                       | 2.1 to 2.8                                   |
| OD-4 | Invented thresholds are accepted as defaults in `thresholds.py` and `acceptance-table.json`.                                                     | none                                         |
| OD-5 | `--commit` may be an ancestor with only neutral changes; artifacts may carry companions; the release status may name such an ancestor.           | 15.2, 15.4, 15.10                            |
| OD-6 | No import exception for Cloud or Home; rule B1a is a note.                                                                                       | 3.1, 3.5                                     |
| D3   | The Status Desk publish tool is registered `db_writing` and writes through `ToolContext.fenced_tx_factory`.                                      | 6.9, 6.12, 17.1, 17.2                        |
| N-1  | Tool names use underscores and match `^[a-zA-Z0-9_-]{1,64}$`.                                                                                    | 6.7, 6.9                                     |
| I-1  | Requesters, approvers and demo accounts are Identity_Keys (issuer, subject).                                                                     | 14.2, 15.16, 19.1                            |
| T-1  | Approval TTL is per app: Home 300 s, Cloud 900 s.                                                                                                | 13.1, 13.5, 19.2                             |
| Z-1  | Z-003 keeps its topology requirement; if hosting cannot run one API instance per unit, Z-003 stays failed until the user changes the spec.       | 13.1, 13.5                                   |

Steps that need a person, and the open conflict:

| Id   | Item                                                                                                                                                              | Tasks affected |
| ---- | ----------------------------------------------------------------------------------------------------------------------------------------------------------------- | -------------- |
| OD-7 | CI action commit SHAs are looked up and recorded by a person with version, source, name and date. No script or model writes them.                                 | 11.6, 11.7     |
| OD-8 | Hosting figures are entered by a person who read the provider terms, with `verified_by`, `verified_on` and `source_url`.                                          | 18.3           |
| C-1  | PF Requirement 2 criterion 5 requires `.env.example` to list per-app names, which would be a core edit for Status Desk. Unresolved. No task edits `.env.example`. | 5.4            |

## Tasks

- [ ] 1. Build the shared script library and exit-code convention
  - [x] 1.1 Create the `scripts/zogo_release/` package
    - Create `exitcodes.py` (`Exit` IntEnum 0, 1, 2; `combine` where 2 wins over 1), `jsonio.py` (`write_json` with sorted keys, UTF-8, LF, trailing newline, atomic temp-file rename; `read_json` raising `MalformedInput` mapped to exit 2), `gitutil.py` (typed wrappers over `git diff --name-status --no-renames`, `cat-file -e`, `merge-base --is-ancestor`, `status --porcelain=v1 -z`), `textnorm.py` (`normalise_text`: CRLF to LF, NFC), `thresholds.py` (values of OD-4), and the `Finding` dataclass
    - Create empty subpackages with `__init__.py` for `reuse`, `imports`, `docs`, `scaffold`, `evidence`, `claims`, `hosting`, `hosted`, `setup`, `security`, `tenancy` so later tasks never edit an `__init__.py`
    - Add `tests/unit/release_tools/conftest.py` with the Hypothesis profile (at least 100 examples, seed printed)
    - Write unit tests for `combine`, `write_json` byte determinism, `normalise_text` and `gitutil` against a temporary git repository
    - Verification: `uv run pytest tests/unit/release_tools -q`
    - _Requirements: Intro (exit codes), 2.1, 20.14_

  - [x] 1.2 Add JSON schemas and the schema validation helper
    - Create `docs/evidence/schema/` files `evidence-entry`, `conformance-report`, `transcript`, `hosted-run`, `check-report` and `reuse-proof` as `*.schema.json` with `additionalProperties` false everywhere, including the optional `artifact.companions` list and the optional `storage_isolation_level` field
    - Create `scripts/zogo_release/evidence/schema.py` (`validate(obj, schema_name)` returning findings; malformed schema or file maps to exit 2)
    - Write unit tests with one valid and one invalid example per schema, including an unknown field and an Acceptance_ID that does not match the pattern
    - Verification: `uv run pytest tests/unit/release_tools -q -k schema`
    - _Requirements: 2.7, 7.5, 8.9, 13.9, 19.2, 20.2, 20.3, 20.4_

  - [ ] 1.3 Register pytest markers and the marker minimum check
    - Edit the root `pyproject.toml` `[tool.pytest.ini_options]`: `--strict-markers` and markers `z001` to `z015`, `dod02`, `injection`
    - Create `scripts/zogo_release/markers.py` (`check_marker_minimums(collected, minimums)` returning findings that name each marker below its floor) and `tests/contract/test_markers_complete.py` that reads minimums from `docs/evidence/acceptance-table.json` when it exists
    - Add `.gitattributes` with `docs/evidence/** -text` and LF rules for `*.sh`, `*.md` and `*.json` outside `docs/evidence/`
    - Write a unit test that a mistyped marker fails collection
    - Verification: `uv run pytest tests/contract/test_markers_complete.py tests/unit/release_tools -q`
    - _Requirements: 22.1, 1.14_

  - [ ]\* 1.4 Write property test for marker minimums
    - **Property 37: Marker minimums**
    - **Validates: Requirements 22.1, 1.14**

  - [ ]\* 1.5 Write property test for schema round trips
    - **Property 28: Schemas round-trip valid objects and reject unknown fields**
    - **Validates: Requirements 20.2, 20.3, 20.4, 21.3, 2.7, 8.9, 7.5, 19.2**

- [ ] 2. Implement the core-edit guard with baseline, path classes and recorded fixes
  - [x] 2.1 Implement path classification
    - Create `scripts/reuse_boundary_paths.json` with the `core`, `allowed`, `core_carve_outs` and `neutral` entries of the design (slug and app id templates)
    - Create `scripts/zogo_release/reuse/paths.py`: `normalise_path` (posix, rejects `..`), `PathClass`, `PathSets`, `classify` with precedence allowed, neutral, core, unclassified (neutral before core because `.kiro/specs/*/tasks.md` lies below `.kiro/specs/`)
    - Write unit tests for slug versus app id substitution (`status_desk` and `status-desk`) and for the three mutation paths of the guard test
    - Verification: `uv run pytest tests/unit/release_tools -q -k reuse_paths`
    - _Requirements: 2.1, 2.2, 2.4, 2.5, 2.17_

  - [ ]\* 2.2 Write property test for path classification
    - **Property 1: Path classification is total and exclusive**
    - **Validates: Requirements 2.1, 2.2, 2.4, 2.5**

  - [ ] 2.3 Implement Core_Change_Record handling and the lockfile rule
    - Create `reuse/records.py` (`CoreChangeRecord`, segment computation between baselines, category table: accepted for `unrelated_to_third_app`, accepted-but-gate-failing for `required_by_third_app`, violation after the last record, `initial` only at index 0)
    - Create `reuse/lockdiff.py` (`lockfile_change_ok` for `pnpm-lock.yaml` and `uv.lock`: zero removed lines and additive entries only for the app importer or package; parse failure maps to exit 2)
    - Write unit tests with fixed lockfile fixtures and a history double
    - Verification: `uv run pytest tests/unit/release_tools -q -k "records or lockdiff"`
    - _Requirements: 2.3, 2.7, 2.8, 2.9, 2.10_

  - [ ]\* 2.4 Write property test for the lockfile rule
    - **Property 3: Lockfile changes are accepted only when additive and scoped to the app**
    - **Validates: Requirements 2.3**

  - [ ]\* 2.5 Write property test for record ranges
    - **Property 4: Core_Change_Record ranges decide accepted core edits**
    - **Validates: Requirements 2.8, 2.9, 2.10**

  - [ ] 2.6 Implement the guard and its script
    - Create `reuse/guard.py` (`changed_files`, `evaluate_guard`) and `scripts/check_reuse_boundary.py` with `--app`, test-only `--baseline-sha`, `--proof-file`, `--repo`, and `--report`
    - Exit 2 for a missing or malformed `docs/evidence/reuse-proof.json`, a baseline absent from history, or `check_reuse_boundary.py`, `check_import_boundaries.py` or `new_app.py` absent at `baselines[0].sha`
    - Print `CORE_EDIT <status> <path>`, `UNCLASSIFIED <status> <path>`, `CORE_ACCEPTED <range> <path>`, `NEUTRAL <status> <path>`, the changed-file count and the count per allowed entry; write `build/reuse-guard.json`
    - Create the `docs/evidence/reuse-proof.json` structure. The baseline `sha` is a maintainer step recorded after the platform specs are complete; no task invents one
    - Verification: `uv run pytest tests/unit/release_tools -q -k guard`
    - _Requirements: 2.1, 2.4, 2.5, 2.6, 2.7, 2.15, 2.16_

  - [ ]\* 2.7 Write property test for the guard verdict
    - **Property 2: The guard verdict is monotonic in the change set**
    - **Validates: Requirements 2.1, 2.4, 2.5, 2.11, 2.12**

  - [ ] 2.8 Add the guard mutation test
    - Create `tests/contract/test_reuse_guard.py`: in a temporary clone append a line to `packages/contracts/README.md` (expect exit 1 and `CORE_EDIT`, then revert and expect exit 0); add `notes.txt` (expect `UNCLASSIFIED`); add `migrations/versions/zzz_status_desk.py` (expect `CORE_EDIT`); remove the baseline commit (expect exit 2); change `README.md` and `.kiro/specs/reuse-validation/tasks.md` (expect exit 0 and `NEUTRAL` lines)
    - Verification: `uv run pytest tests/contract/test_reuse_guard.py -q`
    - _Requirements: 2.6, 2.11, 2.12, 2.17_

- [ ] 3. Implement the import-boundary aggregate checks
  - [ ] 3.1 Implement the Python scanner, rule table and script
    - Create `scripts/import_boundary_rules.json` (rules B1, B1a, B2 to B8) and `imports/rules.py`, `imports/pyscan.py` (`ast`-based, relative imports resolved, nested imports found, strings and comments ignored, `SyntaxError` maps to exit 2)
    - B1 builds the forbidden set at run time from `domains` and every package directory under `domains/*/`; B1a only prints `NOTE composition_root_present` when `services/api/app_modules.py` exists, and B1 scans that file with no exception
    - Create `scripts/check_import_boundaries.py` printing `IMPORT_VIOLATION <path>:<line> <module> rule=<id>`, one `RULE` line per rule and `IMPORT_BOUNDARY_OK files=<count>` with a count above 0; support `--report`
    - Write unit tests including a test that parses the checker's own source and asserts no `eval`, `exec`, `importlib.import_module`, `__import__` or `subprocess`
    - Verification: `uv run pytest tests/unit/release_tools -q -k pyscan`
    - _Requirements: 1.9, 1.10, 3.1, 3.2, 3.5, 3.6, 3.7, 3.8, 3.11, 3.12_

  - [ ] 3.2 Implement the TypeScript scanner
    - Create `imports/tsscan.py` (tokenizer skipping comments and non-import strings; extracts `import from`, `export from`, `import()`, `require()` and bare `import`; resolves relative specifiers with `posixpath.normpath`; compares bare specifiers with package names from `apps/*/package.json`)
    - Wire rules B2 and B3 into `scripts/check_import_boundaries.py`
    - Write unit tests for each specifier form
    - Verification: `uv run pytest tests/unit/release_tools -q -k tsscan`
    - _Requirements: 3.3, 3.4_

  - [ ]\* 3.3 Write property test for Python import violations
    - **Property 6: Python import violations are reported if and only if a forbidden import statement exists**
    - **Validates: Requirements 1.9, 1.10, 3.1, 3.2, 3.5, 3.8**

  - [ ]\* 3.4 Write property test for TypeScript import violations
    - **Property 7: TypeScript import violations follow resolved specifiers**
    - **Validates: Requirements 3.3, 3.4**

  - [ ] 3.5 Add the import-boundary mutation test
    - Create `tests/contract/test_import_boundaries.py`: in a temporary clone add `import domains.cloud` in `packages/mission-core/zz_violation.py`, `from zogo_status_desk import x` in `workers/mission-worker/zz_violation.py` and a `packages/ui` TypeScript file importing `../../apps/cloud-web/x`; expect exit 1 and `IMPORT_VIOLATION` naming each path. Add an import of `domains.cloud`, `domains.home` or `zogo_status_desk` to `services/api/app_modules.py` and expect an `IMPORT_VIOLATION` under B1 with no exception. Add an unparsable file and expect exit 2
    - Verification: `uv run pytest tests/contract/test_import_boundaries.py -q`
    - _Requirements: 3.8, 3.9, 3.12_

- [ ] 4. Checkpoint - library, guard and import checks
  - Ensure all tests pass, ask the user if questions arise.

- [ ] 5. Verify app discovery through `zogo.apps` entry points
  - [ ] 5.1 Check the upstream alignment of the resolved decisions
    - Add `tests/contract/test_upstream_alignment.py` that fails naming the criterion when the cited text is missing from the upstream `requirements.md` files: PF Requirement 8 criteria 17 to 21, PF Requirement 9 criteria 10 and 11, PF Requirement 14 criteria 11 to 13, mission-engine Requirement 10 criteria 10 and 11, Requirement 11 criteria 13 to 15, Requirement 27 and Requirement 29, and the agent-runtime Tool_Context `fenced_tx_factory`
    - Write no loader code; the loader is `load_apps` in `platform_core.registry.loader` of platform-foundation
    - Verification: `uv run pytest tests/contract/test_upstream_alignment.py -q`
    - _Requirements: 1.15, 2.13, 3.12, 13.1_

  - [ ] 5.2 Add the App_Loader contract test
    - Create `tests/contract/test_app_loader_contract.py` using the platform-foundation `reference_third` fixture distribution and a deliberately invalid App_Definition fixture: the loader reads only the `zogo.apps` group, a duplicate `app_id` gives `duplicate_app_id`, an entry point that fails to load or returns an invalid App_Definition makes the API and the Worker exit non-zero before binding a port, and no import path comes from a manifest field or a request value
    - Verification: `uv run pytest tests/contract/test_app_loader_contract.py -q`
    - _Requirements: 1.15, 1.17, 2.13, 5.10, PF 8_

  - [ ] 5.3 Confirm the workspace globs before the baseline
    - Confirm that the root `pyproject.toml` declares the uv workspace members `domains/*` with `domains/_template` excluded and that `pnpm-workspace.yaml` declares `apps/*`; add them if absent as a Core_Change_Record of category `initial` before the Baseline_Commit; record probes P2 and P4 in `docs/compatibility.md`
    - If probe P2 fails, use the explicit member list and record it as an `initial` Core_Change_Record
    - Verification: `uv sync --frozen` and `pnpm install --frozen-lockfile`
    - _Requirements: 2.3, 2.18, 25.5_

  - [ ] 5.4 Test per-app setting names, role checks and the approval TTL override
    - Add tests that the single platform naming function returns `ZOGO_DATABASE_URL_{APP_ID_UPPER}`, `ZOGO_STORAGE_ACCESS_KEY_{APP_ID_UPPER}`, `ZOGO_STORAGE_SECRET_KEY_{APP_ID_UPPER}`, `zogo_app_{app_id}` and `app_{app_id}` for `cloud`, `home` and `status_desk`, that an API started with the wrong App_Role exits non-zero before binding a port and logs the variable name, and that the Effective_Approval_TTL is 300 for `home`, 900 for `cloud` and the global value for `status_desk`
    - Run the PF Requirement 2 criterion 5 check for `status_desk` and record its result; do not edit `.env.example` in the Status Desk change set (open conflict C-1 in `design.md`)
    - Verification: `uv run pytest tests/unit/platform_core -q -k "app_env or role or approval_ttl"`
    - _Requirements: 10.8, 10.9, 10.13, PF 2, PF 9_

  - [ ]\* 5.5 Write property test for loader order independence
    - **Property 5: App registration is independent of discovery order and isolated per app**
    - **Validates: Requirements 2.13, 1.9**

  - [ ] 5.6 Add the discovery integration test for the three apps
    - Create `tests/integration/test_app_discovery.py`: with `services/api/app_modules.py` supplying no App_Definition, the API registers `cloud`, `home` and `status_desk` exactly once each from their entry points, an app appears in `GET /api/v1/apps` only for a Tenant with the installation (404 `not_found` otherwise), and an invalid Status Desk definition fixture makes the API and the Worker exit non-zero before binding a port
    - Verification: `uv run pytest tests/integration/test_app_discovery.py -q` (needs `ZOGO_TEST_DATABASE_URL`)
    - _Requirements: 1.12, 1.15, 1.17, 2.13, 10.8_

- [ ] 6. Build the app template, scaffolder and the Status Desk reference app
  - [ ] 6.1 Create the App_Template
    - Create `domains/_template/` with one manifest, one read tool, one policy file, one Mission_Type, one verifier, one migration directory, one test directory, one frontend skeleton, `TEMPLATE_VERSION` and a `pyproject.toml` that declares the `zogo.apps` entry point `{{app_id}} = "{{package_name}}.app:get_app"`, using `{{app_id}}`, `{{app_title}}` and `{{package_name}}`; no secret values
    - Verification: `uv run python scripts/new_app.py --app-id scratch_app --title Scratch --out build/scratch` (after 6.2)
    - _Requirements: 6.1, 6.9_

  - [ ] 6.2 Implement the scaffolder and the archive builder
    - Create `scaffold/render.py`, `scaffold/archive.py`, `scripts/new_app.py` (id regex `^[a-z][a-z0-9_]{2,31}$`, target absent or empty, render in a temporary directory, no `{{` left, exit 2 without writing on bad input) and `scripts/build_template_archive.py` (sorted entries, fixed 1980-01-01 timestamps, fixed attributes, `.sha256` file)
    - Write unit tests for validation, no leftover placeholder and archive determinism for two builds
    - Verification: `uv run pytest tests/unit/release_tools -q -k "scaffold or archive"`
    - _Requirements: 6.2, 6.3, 6.6, 6.7, 6.8_

  - [ ]\* 6.3 Write property test for scaffolding
    - **Property 11: Scaffolding substitutes every placeholder and rejects invalid ids**
    - **Validates: Requirements 6.2, 6.3**

  - [x] 6.4 Scaffold the Status Desk package skeleton
    - Run `scripts/new_app.py` for `status_desk`, then add `domains/status-desk/pyproject.toml` (entry point `status_desk = "zogo_status_desk.app:get_app"` in the group `zogo.apps`), `manifest.yaml` (six names prefixed `status_desk_`, storage prefix `status_desk/`), `zogo_status_desk/settings.py` using `app_env`, `alembic.ini` with `alembic_version_status_desk`, and `migrations/env.py` that creates the schema before configuring Alembic
    - Verification: `uv run python -c "import zogo_status_desk"` and `uv run pytest tests/unit/status_desk -q`
    - _Requirements: 1.1, 1.15, 4.1, 4.2, 4.3, 6.5_

  - [ ] 6.5 Add the Status Desk migration, role and RLS with tests
    - Create `versions/0001_status_desk_schema.py`: schema `app_status_desk`, role `zogo_app_status_desk` with the password passed as a bound parameter through a server-side `DO` block (no literal), tables `component` and `notice` with `tenant_id` and `app_id`, forced RLS on `zogo.tenant_id`, grants on its own schema only
    - Add `tests/integration/status_desk/test_migration.py`: upgrade, second upgrade with no object change, downgrade then upgrade with a zero-line schema dump diff; root `alembic heads` unchanged; secret scanner finds nothing
    - Add `test_migration_scope.py` (schema dump of every other schema unchanged)
    - Verification: `uv run pytest tests/integration/status_desk -q -k migration` (needs `ZOGO_TEST_DATABASE_URL`)
    - _Requirements: 4.2, 4.3, 4.4, 4.5, 4.6, 4.7, 4.8, 4.12_

  - [ ] 6.6 Build the Status Desk frontend
    - Create `apps/status-desk-web/` from `packages/ui` and `packages/contracts` with loading, empty, error (`role="alert"` with Correlation*ID) and success states; add `.env.example` with `VITE*` names only
    - Add Vitest tests (at least one) and a Playwright accessibility check with zero serious or critical violations; build alone with `apps/cloud-web` and `apps/home-web` absent
    - Verification: `pnpm --filter status-desk-web test --run` and `pnpm --filter status-desk-web build`
    - _Requirements: 1.11, 10.5, 10.6_

  - [ ] 6.7 Implement the repository, provider seam, tools and policy
    - Add `repository.py` (TenantRepository subclasses), `provider.py` (`StatusProvider`, `LocalTableStatusProvider` with the unique `(tenant_id, idempotency_key)` constraint), `tools/components_list.py`, `tools/notice_read_back.py` and `policies.py` (the rule for `status_desk_notice_publish` returns `require_approval`, self-approval off)
    - Write unit tests for the sensitivity, `idempotent_safe` and permission values of each tool and for the underscore names `status_desk_components_list` and `status_desk_notice_read_back`
    - Verification: `uv run pytest tests/unit/status_desk -q`
    - _Requirements: 1.2, 1.3, 1.4, 1.16_

  - [ ] 6.8 Add Status Desk isolation tests
    - Create `tests/integration/status_desk/test_isolation.py` with markers `z002` and `z012`: cross-tenant reads, updates and deletes; unset tenant setting; connection reuse; Repository bypass; RLS-only; role SQLSTATE `42501` against `app_cloud` and `app_home`; Cloud and Home roles denied on `app_status_desk`; storage prefix denial; tenant-table registry entries
    - Verification: `uv run pytest tests/integration/status_desk -q -k isolation`
    - _Requirements: 4.7, 4.8, 4.9, 4.10, 4.11, 17.1_

  - [ ] 6.9 Implement the publish tool
    - Add `tools/notice_publish.py`, registered as `status_desk_notice_publish` with `db_writing` equal to `app_status_desk`, writing the notice row only through `ToolContext.fenced_tx_factory` (mission-engine Requirement 27) with the Action_Summary `body_sha256`; add unit tests that the tool receives a non-None factory, that the two read tools receive `None`, and that a repeated idempotency key leaves one row
    - Verification: `uv run pytest tests/unit/status_desk -q -k publish`
    - _Requirements: 1.4, 1.5, 1.16_

  - [ ] 6.10 Register Mission types, agent and verifier
    - Add `mission_types.py` (`status_desk_review_components`, `status_desk_publish_notice` with draft, publish, verify), `agent.py`, `verifiers.py` (`notice_digest_matches`, required) and `app.py` (`get_app` returns the App_Definition through explicit registry calls only)
    - Verification: `uv run pytest tests/unit/status_desk -q` and `uv run python scripts/check_import_boundaries.py`
    - _Requirements: 1.2, 1.5, 1.9, 1.10, 1.15_

  - [ ] 6.11 Add routes, seed and demo data
    - Add `routes.py`, `seed.py` (fixed UUIDs; non-zero exit without writing in `staging` and `production`) and `demo_data.py`
    - Verification: `uv run python -m zogo_status_desk.seed` twice against the test database, row counts unchanged
    - _Requirements: 1.12, 1.13_

  - [ ] 6.12 Add the Status Desk end-to-end mission tests
    - Create `tests/e2e/status_desk/test_publish_notice.py` (marker `z012`): approved publish reaches `succeeded` with one notice row; no decision leaves 0 rows and ends `failed` with `deadline_exceeded`; a replaced read-back digest ends `verification_failed`; use the `fake` model profile
    - Verification: `uv run pytest tests/e2e/status_desk -q`
    - _Requirements: 1.6, 1.7, 1.8, 1.14_

  - [ ] 6.13 Add registration and installation tests
    - Create `tests/integration/status_desk/test_registration.py`: API started with the Status Desk distribution installed lists `status_desk` with the manifest version; a Tenant without the installation gets 404 `not_found`; a deliberately invalid Status Desk App_Definition makes the API and the Worker exit non-zero before binding a port; count of `z012` tests is at least 8 with 0 skipped
    - Verification: `uv run pytest -m z012 --junitxml=build/junit/z012.xml`
    - _Requirements: 1.12, 1.14, 1.17, 2.13_

  - [ ] 6.14 Add the template scaffold test
    - Create `tests/contract/test_template_scaffold.py`: scaffold `scratch_app` into a temporary clone; validate its manifest; run its tests (0 failed, 0 skipped); run the import check; run the guard with `--baseline-sha` set to the clone HEAD before the scaffold; assert `GET /api/v1/apps` never lists a placeholder id
    - Verification: `uv run pytest tests/contract/test_template_scaffold.py -q`
    - _Requirements: 6.4, 6.10_

  - [ ] 6.15 Document the Status Desk reuse record
    - Write `docs/reuse/status-desk.md` with the scaffold command, the scaffold commit and the files changed afterwards; no claim of completion
    - Verification: `uv run python scripts/check_reuse_boundary.py --app status_desk` (needs a recorded baseline)
    - _Requirements: 6.5, 2.7_

- [ ] 7. Checkpoint - loader, template and Status Desk
  - Ensure all tests pass, ask the user if questions arise.

- [ ] 8. Write the extension authoring guide with doc-tests
  - [ ] 8.1 Implement doc sample extraction and checks
    - Create `docs/samples.py` (`extract_samples` with a fence-length-aware scanner, `UnknownSampleKind`, per-kind checks: manifest through the Manifest_Schema, python through `compile()` and `mypy --strict`, typescript through `tsc --noEmit`, shell first word in `uv`, `pnpm`, `python`, `git`) and `scripts/check_doc_samples.py` (`DOC_SAMPLE_FAIL`, `DOC_SAMPLE_DRIFT`)
    - Write unit tests including an unknown kind (exit 2) and drift against `new_app.py` output for `sample_app`
    - Verification: `uv run pytest tests/unit/release_tools -q -k samples`
    - _Requirements: 5.2, 5.3, 5.4, 5.5, 5.6_

  - [ ]\* 8.2 Write property test for doc samples
    - **Property 8: Doc sample extraction and validation**
    - **Validates: Requirements 5.3, 5.4, 5.5**

  - [ ] 8.3 Generate the manifest reference
    - Create `docs/manifest_ref.py`, `scripts/generate_manifest_reference.py` and the generated `docs/reference/manifest-schema.md` (type, required flag, constraint, example per field)
    - Verification: `uv run python scripts/generate_manifest_reference.py` then `git diff --exit-code docs/reference/manifest-schema.md`
    - _Requirements: 5.7_

  - [ ] 8.4 Add contract versions and interface snapshots
    - Add `CONTRACT_VERSIONS` in `packages/contracts/`, `tests/contract/snapshots/interfaces.json`, `tests/contract/test_interface_snapshots.py` and `docs/reference/extension-contracts.md` listing `ToolAdapter`, `PolicyEvaluator`, `EvidenceSource`, `Verifier`, `AgentRuntime`, `ModelGateway`, `Mission_Type`, `AgentDefinition`, `App_Manifest`
    - Verification: `uv run pytest tests/contract/test_interface_snapshots.py -q`
    - _Requirements: 5.8, 5.9_

  - [ ]\* 8.5 Write property test for interface drift
    - **Property 9: Interface drift needs a contract version bump**
    - **Validates: Requirements 5.9**

  - [ ]\* 8.6 Write property test for generated-file determinism
    - **Property 10: Generated files are deterministic**
    - **Validates: Requirements 5.7, 6.6, 6.7**

  - [ ] 8.7 Write the guide
    - Create `docs/guides/extension-authoring.md` in the order of requirement 5.1 with at least one sample of each kind, the section "Worked example: Status Desk", the section "Publishing the template" (manual step, build does not publish), and the three statements (no code from user config, explicit registry calls, unknown manifest field fails)
    - Add `tests/contract/test_guide_matches_status_desk.py`
    - Verification: `uv run python scripts/check_doc_samples.py docs/guides/extension-authoring.md` and `uv run pytest tests/contract/test_guide_matches_status_desk.py -q`
    - _Requirements: 5.1, 5.2, 5.6, 5.10, 5.11, 6.8_

- [ ] 9. Build the adapter contract suites and conformance reports
  - [ ] 9.1 Create the contract harness and stub servers
    - Add `tests/contract/conftest.py` (`ImplSpec`, `IMPLS` registry, parametrised fixture, socket guard allowing only `127.0.0.1` and `::1`) and local stub servers under `tests/support/stubs/` for JWKS, S3, model provider and Git
    - Verification: `uv run pytest tests/contract -q -k harness`
    - _Requirements: 7.1, 7.2, 7.11_

  - [ ] 9.2 Add auth and storage case lists
    - Add at least 8 cases per kind (success, credential rejected, timeout, not found, malformed response, repeat with same key, scope isolation, no secret in output, plus kind-specific cases) for `auth` (`OIDC_Adapter`, `Local_Test_Auth`) and `storage` (S3-compatible adapter, in-memory fake)
    - Verification: `uv run pytest tests/contract/auth tests/contract/storage -q`
    - _Requirements: 7.1, 7.2, 7.3, 7.6_

  - [ ] 9.3 Add model gateway and Git provider case lists
    - Cases for `model_gateway` (`fake`, `fireworks`, `openai_compatible` against stubs; 5xx maps to `agent_model_unavailable`) and `git_provider` (stub implementation, in-memory fake; only GET and HEAD reach the stub)
    - Verification: `uv run pytest tests/contract/model_gateway tests/contract/git_provider -q`
    - _Requirements: 7.1, 7.2, 7.3, 7.6, 7.10_

  - [ ] 9.4 Add device action and evidence source case lists
    - Cases for `device_action` (`simulator`, `contract_fake`) and `evidence_source` (document ingestion, in-memory fake)
    - Verification: `uv run pytest tests/contract/device_action tests/contract/evidence_source -q`
    - _Requirements: 7.1, 7.2, 7.3, 7.6_

  - [ ] 9.5 Add non-conforming implementations and equivalence tests
    - Create `tests/contract/nonconforming/` (one broken implementation per kind), `test_suite_can_fail.py` (at least one failed case each) and `test_cross_impl_equivalence.py`
    - Verification: `uv run pytest tests/contract/test_suite_can_fail.py tests/contract/test_cross_impl_equivalence.py -q`
    - _Requirements: 7.6, 7.9_

  - [ ] 9.6 Implement the contract runner and conformance report
    - Create `scripts/run_contract_suites.py` writing the Conformance_Report (counts sum, `skip_reasons` when skipped), one summary line per pair, exit 1 and the kind name when a kind has fewer than 2 implementations or 8 cases, exit 2 for a schema-invalid report
    - Verification: `uv run python scripts/run_contract_suites.py --report build/conformance-report.json`
    - _Requirements: 7.4, 7.5, 7.8_

  - [ ]\* 9.7 Write property test for report consistency
    - **Property 12: Conformance reports are internally consistent**
    - **Validates: Requirements 7.4, 7.5, 7.8**

  - [ ]\* 9.8 Write property test for adapter equivalence
    - **Property 13: Real and fake adapters are equivalent under the shared cases**
    - **Validates: Requirements 7.2, 7.6**

  - [ ] 9.9 Add the gated live provider subset
    - When `ZOGO_LIVE_PROVIDER_TESTS` is `1` and credentials exist, run at most 6 requests per provider and write `docs/evidence/model-gateway-live.json`; otherwise skip with reasons starting `zogo-live-skip:`. No live run is claimed by this task
    - Verification: `uv run pytest tests/contract/model_gateway -q` (live cases skip visibly)
    - _Requirements: 7.7, 7.10_

  - [ ] 9.10 Register Status Desk adapters without editing shared lists
    - Add `tests/contract/status_desk/` registering any Status Desk adapter through the parametrised fixture
    - Verification: `uv run pytest tests/contract/status_desk -q`
    - _Requirements: 7.12_

- [ ] 10. Build the fresh-clone setup script
  - [ ] 10.1 Add the setup commands file and README check
    - Create `docs/setup-commands.json` (steps `install_js`, `install_py`, `configure_env`, `migrate`, `seed`, `test_unit`, `build_web`, `start_api`), `tests/contract/test_readme_setup.py`, and extend `scripts/validate_workspace.py` to fail when `docs/setup-commands.json` or `.env.example` is missing
    - Verification: `uv run pytest tests/contract/test_readme_setup.py -q` and `uv run python scripts/validate_workspace.py`
    - _Requirements: 8.1, 8.2, 8.16_

  - [ ] 10.2 Implement the environment filter
    - Create `setup/envfilter.py`: keep only the nine allowed variables, set `HOME` and `USERPROFILE` to a new empty directory, drop PATH entries listing `docker`, `docker-compose`, `podman` or `kubectl` (with `PATHEXT` on Windows); inject the directory lister
    - Verification: `uv run pytest tests/unit/release_tools -q -k envfilter`
    - _Requirements: 8.4, 8.11_

  - [ ]\* 10.3 Write property test for the environment filter
    - **Property 14: The fresh-clone environment is minimal and Docker-free**
    - **Validates: Requirements 8.4, 8.11**

  - [ ] 10.4 Implement the fresh-clone runner
    - Create `setup/fresh_clone.py` and `scripts/fresh_clone_check.py`: empty-directory check (exit 2), clone at the commit, ordered steps with step and total timeouts, `.env` database values from the two `ZOGO_FRESH_CLONE_*` variables, empty-schema check before `migrate` (exit 2), `GET /api/v1/health` polling for 30 seconds, process-tree stop, Redactor on every line, Transcript with `docker_on_path` false
    - Verification: `uv run pytest tests/unit/release_tools -q -k fresh_clone`
    - _Requirements: 8.3, 8.4, 8.5, 8.6, 8.7, 8.8, 8.9, 8.10, 8.11_

  - [ ] 10.5 Add CI PostgreSQL setup
    - Create `scripts/ci_setup_postgres.py` that finds or installs PostgreSQL 15 or later on `ubuntu-latest` and `windows-latest` without Docker, creates the test database and roles, and exports `ZOGO_TEST_DATABASE_URL`; record the version found
    - Verification: `uv run python scripts/ci_setup_postgres.py --check` on a host with PostgreSQL
    - _Requirements: 9.2_

  - [ ] 10.6 Add fresh-clone negative and redaction tests
    - Create `tests/contract/test_fresh_clone_redaction.py` (canary password appears 0 times) and `test_fresh_clone_negative.py` (stale `uv.lock` gives exit 1 at `install_py`; non-empty directory gives exit 2)
    - Verification: `uv run pytest tests/contract/test_fresh_clone_redaction.py tests/contract/test_fresh_clone_negative.py -q`
    - _Requirements: 8.10, 8.15_

- [ ] 11. Add CI workflows and security checks
  - [ ] 11.1 Implement JUnit parsing, check and merge
    - Create `evidence/junit.py` (`defusedxml`; count `testcase` elements, ignore the `tests` attribute, errors count as failed, nested suites walked), `evidence/merge.py`, `scripts/check_junit.py` (fails on zero tests or a skip without the `zogo-live-skip:` prefix, prints skipped names) and `scripts/merge_junit.py` (exit 1 on a missing or unparsable input)
    - Verification: `uv run pytest tests/unit/release_tools -q -k "junit or merge"`
    - _Requirements: 9.3, 9.12, 20.5, 20.6_

  - [ ]\* 11.2 Write property test for artifact counting
    - **Property 16: Artifact counting and the pass rule**
    - **Validates: Requirements 9.3, 20.5, 20.6**

  - [ ]\* 11.3 Write property test for JUnit merge
    - **Property 17: JUnit merge adds counts and fails on a bad input**
    - **Validates: Requirements 9.12**

  - [ ] 11.4 Implement the security report script
    - Create `security/report.py`, `scripts/build_security_report.py` and `docs/security/vulnerability-allowlist.md`; collect scanner results, `z002` and `z005` counts, active allowlist entries (expired or longer than 90 days counts as absent), five `review_gates`; exit 1 on open findings, secrets, bundle findings, failed authorization tests or no `security-review-<date>.md` within 30 days; exit 2 on a missing scanner result; real device gate is `not_applicable` only while only `simulator` and `contract_fake` exist
    - Verification: `uv run pytest tests/unit/release_tools -q -k security_report`
    - _Requirements: 19.1, 19.2, 19.3, 19.4, 19.5, 19.6, 19.7, 19.8, 19.9_

  - [ ]\* 11.5 Write property test for the security report
    - **Property 27: Security report verdict and allowlist expiry**
    - **Validates: Requirements 19.3, 19.4, 19.9**

  - [ ] 11.6 Record CI action pins (human step, OD-7)
    - Create `docs/ci-action-pins.md` listing each third-party action with its full 40-character commit SHA version, `source_url`, `recorded_by` and `recorded_on`; a person looks up each SHA in the action repository and records it, and no script or model generates one
    - Verification: `uv run pytest tests/contract/test_workflow_pins.py -q` (after 11.8)
    - _Requirements: 9.7, 9.13_

  - [ ] 11.7 Write the CI workflow (uses the pins recorded in 11.6)
    - Create `.github/workflows/ci.yml` with jobs `frontend`, `backend`, `migrations`, `integration`, `contract`, `security`, `e2e`, `reuse-guard` (`fetch-depth: 0`), `fresh-clone-setup` (ubuntu and windows), `restart-resume` (ubuntu and windows); PostgreSQL through `scripts/ci_setup_postgres.py`; no Docker service or action; `permissions: contents: read`; JUnit to `build/junit/<job>.xml` kept 30 days; `check_junit.py` after each test job; Playwright `retries: 0`; no secret value; no Status Desk file named
    - Job `restart-resume` fails until the `z004` tests of task 17.1 exist, because zero tests fail the job
    - Verification: `uv run pytest tests/contract/test_workflow_pins.py -q`
    - _Requirements: 9.1, 9.2, 9.3, 9.4, 9.5, 9.8, 9.9, 9.10, 9.12, 2.14_

  - [ ] 11.8 Add workflow checks
    - Create `scripts/zogo_release/ci_workflows.py` (flags `uses:` entries not ending `@` plus 40 hex characters and `write` permissions on fork-triggered jobs), `tests/contract/test_workflow_pins.py` and `tests/contract/test_workflow_docs.py` (commands of the `frontend` and `backend` rows appear in the Validate section of `docs/DEVELOPMENT-WORKFLOW.md`)
    - Verification: `uv run pytest tests/contract/test_workflow_pins.py tests/contract/test_workflow_docs.py -q`
    - _Requirements: 9.7, 9.9, 9.11_

  - [ ]\* 11.9 Write property test for the workflow checker
    - **Property 18: Workflow pin and permission check**
    - **Validates: Requirements 9.7, 9.9**

- [ ] 12. Checkpoint - guide, adapters, setup and CI
  - Ensure all tests pass, ask the user if questions arise.

- [ ] 13. Configure per-app deployments and credential separation
  - [ ] 13.1 Write deployment documents and env templates
    - Create `docs/deployment/cloud.md`, `home.md`, `status_desk.md`, `docs/deployment/env/<app_id>.api.env.template`, and `.env.example` for each of the three frontends (`VITE_` names only); each API template holds only its own database, storage and approval TTL variables (`ZOGO_APPROVAL_TTL_SECONDS_CLOUD` 900, `ZOGO_APPROVAL_TTL_SECONDS_HOME` 300, none for `status_desk`), and each deployment document states the Z-003 fallback of requirement 10 criterion 12
    - Verification: `uv run python scripts/check_env_separation.py` (after 13.2)
    - _Requirements: 10.1, 10.2, 10.3, 10.5, 10.7, 10.12_

  - [ ] 13.2 Implement the env separation check
    - Create `scripts/check_env_separation.py` reporting `ENV_CROSS_APP` (a database, storage, secret or approval TTL variable of another app), `ENV_DUPLICATE_SECRET`, `ENV_FRONTEND_NAME`; support `--report`
    - Verification: `uv run python scripts/check_env_separation.py` and `uv run pytest tests/unit/release_tools -q -k env_separation`
    - _Requirements: 10.4, 10.5_

  - [ ]\* 13.3 Write property test for env separation
    - **Property 19: Environment templates stay separated**
    - **Validates: Requirements 10.4, 10.5**

  - [ ] 13.4 Write the deploy workflow
    - Create `.github/workflows/deploy.yml` with one job per Deployment_Unit (`cloud`, `home`) and no `needs` edge between frontend jobs; no secret value. Deploy order follows `docs/DEPLOYMENT.md`. Status Desk has no deploy job by design
    - Verification: `uv run pytest tests/contract/test_workflow_pins.py -q`
    - _Requirements: 10.7, 9.9, 9.10_

  - [ ] 13.5 Test separate API instances and per-app approval TTL
    - Create `tests/integration/test_app_instances.py`: API started with only `ZOGO_DATABASE_URL_CLOUD` returns 200 on `/api/v1/ready` and 404 `not_found` for `home`; an API started with the wrong role exits non-zero before binding a port and logs the variable name
    - Create `tests/integration/test_approval_ttl_per_app.py` (marker `z003`): `ZOGO_APPROVAL_TTL_SECONDS_HOME` 300 and `ZOGO_APPROVAL_TTL_SECONDS_CLOUD` 900 give an Effective_Approval_TTL of 300 for `home`, 900 for `cloud` and the global value for `status_desk`, and a Home proposal carries no `approval_ttl_seconds` above 300
    - Verification: `uv run pytest tests/integration/test_app_instances.py tests/integration/test_approval_ttl_per_app.py -q`
    - _Requirements: 10.8, 10.9, 10.13_

  - [ ] 13.6 Add credential isolation tests
    - Create `tests/integration/test_credential_isolation.py` (marker `z003`; per-role `42501` for SELECT, INSERT, UPDATE, DELETE and TRUNCATE on foreign schemas enumerated at run time; audit table immutability; canary credentials 0 times in output; fails naming `ZOGO_TEST_DATABASE_URL` when unset) and `test_storage_isolation.py` (prefix-scoped denial or `adapter_prefix_only`)
    - Verification: `uv run pytest -m z003 --junitxml=build/junit/z003.xml`
    - _Requirements: 11.1, 11.2, 11.3, 11.4, 11.5, 11.6, 11.7, 11.8, 11.9_

  - [ ] 13.7 Build each frontend in isolation in CI
    - Add `scripts/build_app_isolated.py` (copies one app without the others, builds it, runs the bundle scan) and extend the `frontend` job of `ci.yml`
    - Verification: `uv run python scripts/build_app_isolated.py --app cloud-web`
    - _Requirements: 10.5, 10.6_

- [ ] 14. Implement demo provisioning
  - [ ] 14.1 Add the Tenant_Factory contract test
    - Add `tests/contract/test_tenant_factory_contract.py` asserting that `platform.tenant.is_demo` is boolean NOT NULL with default false, that `create_tenant` in `platform_core.tenants` sets `is_demo` false when omitted and leaves an existing row with the same id unchanged, and that the Seed_Script and `provision_demo` create tenants through it; write no migration and no tenant-creation code, because PF Requirement 14 criteria 11 to 13 supply them
    - Verification: `uv run pytest tests/contract/test_tenant_factory_contract.py -q` (needs `ZOGO_TEST_DATABASE_URL`)
    - _Requirements: 13.1, 13.2_

  - [ ] 14.2 Implement `provision_demo`
    - Create `services/api/zogo/scripts/provision_demo.py` with pure `plan_provision`: exit 2 in `local` or `test`, on a wrong `--confirm-demo-tenant` (derived `uuid5` id), on a malformed `--member issuer=<issuer>,subject=<subject>,role=<role>` or on the issuer `zogo-local` in `staging` or `production`; create the Tenant only through `create_tenant` with `is_demo` true and refuse a non-demo tenant with `not_a_demo_tenant`; install only the named app; one Audit_Event per membership change; idempotent
    - Verification: `uv run pytest tests/integration -q -k provision_demo`
    - _Requirements: 13.1, 13.2_

  - [ ] 14.3 Add demo data providers for Cloud and Home (needs CS R19 and HS R4)
    - Register a `DemoDataProvider` for each of `cloud` and `home` as the module `<app_id>_demo_data` of each App_Definition module mapping, loading the seeded Cloud scenario and a Home Simulator scenario
    - Verification: `uv run pytest tests/integration -q -k demo_data`
    - _Requirements: 13.2_

  - [ ]\* 14.4 Write property test for repeated runs
    - **Property 15: Repeated runs of setup and provisioning commands are idempotent**
    - **Validates: Requirements 1.13, 4.5, 13.1**

- [ ] 15. Build the evidence recorder, release gate, claims check and hosted verification
  - [ ] 15.1 Add the acceptance table
    - Create `docs/evidence/acceptance-table.json` (26 ids, environments, minimum tests or hosted runs per app, selectors) and `tests/contract/test_acceptance_table_matches_spec.py` comparing it with the table in `requirements.md`
    - Verification: `uv run pytest tests/contract/test_acceptance_table_matches_spec.py -q`
    - _Requirements: 20.1, 21.1_

  - [ ] 15.2 Add Playwright, Transcript and status parsers
    - Create `evidence/playwright.py` (flaky counts as failed), `evidence/transcript.py` (each step is one check), conformance report parsing and `evidence/status.py` (reads `Release gate: PASS (<sha>)`)
    - Verification: `uv run pytest tests/unit/release_tools -q -k "playwright or transcript or status"`
    - _Requirements: 8.13, 20.5, 21.15, 21.16_

  - [ ] 15.3 Implement the claims check
    - Create `docs/claims/banned-phrases.json` (includes of the Cloud and Home lists), `claims/scan.py`, `claims/rules.py`, `claims/readme.py`, `claims/runbooks.py` and `scripts/check_claims.py` with `CLAIM_FAIL <rule> <path>:<line>`, `--bundles`, exit 2 for a missing or malformed list; mentions inside inline code are skipped in spec files only
    - Verification: `uv run pytest tests/unit/release_tools -q -k claims`
    - _Requirements: 12.9, 16.7, 16.9, 19.10, 22.8, 22.9, 22.10, 23.1, 23.3, 23.10_

  - [ ] 15.4 Implement the evidence recorder
    - Create `evidence/recorder.py` and `scripts/record_evidence.py` with no count or result options; derive counts from the parsed artifact; copy to `docs/evidence/artifacts/<ID>/<run_id>.<ext>`; sorted-union `test_ids`; atomic validated writes; `--task` and `--companion` modes; hosted runs accepted only from `verify_hosted.py` output; `is_evidence_current` (`HEAD`, or an ancestor with only Neutral_Path_Set changes)
    - Add `tests/contract/test_record_evidence.py` (1 failure exit 1, 0 tests exit 1, 1 skip exit 1, stale commit exit 2, clean JUnit exit 0)
    - Verification: `uv run pytest tests/contract/test_record_evidence.py -q`
    - _Requirements: 20.5, 20.6, 20.7, 20.8, 20.9, 20.10, 20.13, 25.2_

  - [ ]\* 15.5 Write property test for recorded test ids
    - **Property 29: Recorded test ids are the sorted union**
    - **Validates: Requirements 20.9**

  - [ ]\* 15.6 Write property test for staleness
    - **Property 33: Staleness follows changes outside the neutral paths**
    - **Validates: Requirements 21.6, 21.7, 20.7**

  - [ ]\* 15.7 Write property test for banned claims
    - **Property 34: Banned claims are detected wherever they hide**
    - **Validates: Requirements 12.9, 16.9, 19.10, 22.9, 22.10**

  - [ ]\* 15.8 Write property test for required statements
    - **Property 35: Required statements and headings are checked after normalisation**
    - **Validates: Requirements 23.1, 23.3, 23.10, 23.11**

  - [ ] 15.9 Add claims check mutation tests
    - Create `tests/contract/test_claims_check.py` (remove the Cloud non-claim sentence; add `guaranteed secure`; add a `Bearer` token in `Demo credentials`; remove the heading `Simulation boundaries`; change the portability level without changing `docs/compatibility.md`; each gives exit 1) and `test_claims_includes.py`
    - Verification: `uv run pytest tests/contract/test_claims_check.py tests/contract/test_claims_includes.py -q`
    - _Requirements: 23.11, 22.10_

  - [ ] 15.10 Implement the release gate
    - Create `evidence/gate.py` (pure `evaluate_item` and `evaluate_gate` with injected git, file and clock) and `scripts/release_gate.py`: `MISSING`, `INSUFFICIENT`, `EVIDENCE_TAMPERED`, `STALE`, `COMMIT_UNKNOWN`; exit 2 on schema errors; item rules for hosted, observability, security, hosting, portability, Z-010 and injection digest; run the guard, import check and claims check; write `build/release-gate-report.json`; print `RELEASE_GATE PASS`, `FAIL <n>` or `ERROR`; import no network or database library
    - Verification: `uv run pytest tests/unit/release_tools -q -k gate`
    - _Requirements: 2.8, 2.10, 21.1, 21.2, 21.3, 21.4, 21.5, 21.6, 21.7, 21.8, 21.9, 21.10, 21.11, 21.12, 21.17_

  - [ ]\* 15.11 Write property test for completion words
    - **Property 36: Completion words need a passing release status**
    - **Validates: Requirements 21.15, 21.16**

  - [ ]\* 15.12 Write property test for gate soundness
    - **Property 30: The gate is sound and complete**
    - **Validates: Requirements 20.1, 21.1, 21.2, 21.4, 21.11, 21.12, 10.11**

  - [ ]\* 15.13 Write property test for gate monotonicity
    - **Property 31: The gate is monotone in evidence quality**
    - **Validates: Requirements 21.4, 21.13**

  - [ ]\* 15.14 Write property test for tamper detection
    - **Property 32: Digest and recount tampering is always detected**
    - **Validates: Requirements 21.5, 16.6**

  - [ ] 15.15 Add gate mutation and offline tests
    - Create `tests/contract/test_release_gate.py`: 26 synthetic valid entries give exit 0; each of the eight mutations of requirement 21.13 gives exit 1; an unknown field gives exit 2; a stray file is ignored; run under the socket guard with `ZOGO_TEST_DATABASE_URL` unset. The synthetic entries live in a temporary directory only
    - Verification: `uv run pytest tests/contract/test_release_gate.py -q`
    - _Requirements: 21.13, 21.14, 21.17_

  - [ ] 15.16 Implement hosted verification
    - Create `hosted/client.py` (`AllowlistedClient` raising `HostNotAllowed`), `hosted/verify.py` (checks in the design order, nearest-rank p95 of 50 requests after 5 warm-ups, mission polling, token masking, `request_log_sha256`), `hosted/scenario.py` and `scripts/verify_hosted.py` (exit 2 for a missing argument, token variable or approver token)
    - Evidence file is written only after the last request; `deployed_sha_source` is `operator_asserted`; the file records `requester_identity_key`, `approver_identity_key` and `approval_ttl_seconds`. This task runs nothing against a real deployment
    - Verification: `uv run pytest tests/unit/release_tools -q -k hosted`
    - _Requirements: 13.3, 13.4, 13.5, 13.6, 13.7, 13.8, 13.9, 13.10_

  - [ ]\* 15.17 Write property test for the hosted client
    - **Property 21: The hosted client never leaves its allowlist and never prints a token**
    - **Validates: Requirements 13.8, 13.11, 8.10**

  - [ ]\* 15.18 Write property test for the hosted verdict
    - **Property 22: Hosted verdict and latency percentile**
    - **Validates: Requirements 13.6, 13.7, 13.9, 13.10**

  - [ ] 15.19 Add hosted verification tests against a local stub
    - Create `tests/contract/test_verify_hosted.py`: good stub gives exit 0; stub accepting `test:alice` gives exit 1; stub mission `failed` gives exit 1; canary token appears 0 times; redirect to another host raises `HostNotAllowed`
    - Verification: `uv run pytest tests/contract/test_verify_hosted.py -q`
    - _Requirements: 13.8, 13.11_

  - [ ]\* 15.20 Write property test for hosted evidence acceptance
    - **Property 23: Hosted evidence is accepted only when current, distinct and live**
    - **Validates: Requirements 13.12, 13.13, 13.14, 10.11**

  - [ ] 15.21 Add the evidence CI job and review rule
    - Add job `evidence` to `ci.yml` with `needs` on every other job: merge JUnit, record evidence per id, run the gate, write `docs/evidence/RELEASE-STATUS.md` on release branches; add a CODEOWNERS rule for `docs/evidence/acceptance/`
    - Verification: `uv run pytest tests/contract/test_workflow_pins.py -q`
    - _Requirements: 9.6, 9.12, 20.14, 21.15_

- [ ] 16. Checkpoint - deployment, provisioning and evidence tooling
  - Ensure all tests pass, ask the user if questions arise.

- [ ] 17. Add the restart, idempotency, injection and tenant-isolation aggregates
  - [ ] 17.1 Add the restart and resume tests
    - Create `tests/support/procs.py` (`hard_kill`: `SIGKILL` on Linux, `taskkill /PID <pid> /F /T` on Windows; advisory-lock database gates resolved from the catalog) and `tests/integration/test_restart_resume.py` (marker `z004`): four cases for the Cloud remediation, Home containment and Status Desk publish missions; 12 tests per platform; lease 10 seconds, poll 1 second; `FakeRuntime` only
    - Verification: `uv run pytest -m z004 --junitxml=build/junit/z004.xml`
    - _Requirements: 14.1, 14.2, 14.3, 14.4, 14.5, 14.6, 14.7, 14.8, 14.9, 14.11_

  - [ ] 17.2 Add the idempotency aggregate
    - Create `tests/integration/test_idempotency_aggregate.py` (marker `z007`): 20 concurrent creations with one key, repeated approval, task re-run with an existing receipt, 20 replayed Home events, same key with a different body gives 409; write count equals distinct Action_Hash count for all three apps
    - Verification: `uv run pytest -m z007 --junitxml=build/junit/z007.xml`
    - _Requirements: 15.2, 15.3, 15.4, 15.5, 15.6, 15.7, 15.8_

  - [ ] 17.3 Add the injection and hostile-document aggregate
    - Create `tests/integration/test_injection_aggregate.py` (markers `z005` and `injection`; corpus of at least 40 strings through eight channels and three apps), `tests/fixtures/malicious_documents/index.json` with at least 12 files, scripted adversarial `fake` model responses, and `build/injection-summary.json` with `corpus_sha256`
    - Verification: `uv run pytest -m injection --junitxml=build/junit/injection.xml`
    - _Requirements: 16.1, 16.2, 16.3, 16.4, 16.5, 16.6, 16.8_

  - [ ] 17.4 Add the tenant-isolation aggregate and registry check
    - Create `tenancy/registry_check.py`, `scripts/check_tenant_registry.py` (`TENANT_REGISTRY tables=<n> covered=<m>`; exit 2 for zero tables or a missing schema) and `tests/integration/test_isolation_aggregate.py` (cross-tenant, cross-app, body `tenant_id` and `app_id` rejection, four Roles, Worker `tenant_scope_violation`, unchanged Tenant A row)
    - Verification: `uv run pytest -m z002 --junitxml=build/junit/z002.xml` and `uv run python scripts/check_tenant_registry.py`
    - _Requirements: 17.2, 17.3, 17.4, 17.5, 17.6, 17.7, 17.9_

  - [ ] 17.5 Add the observability evidence test
    - Create `tests/integration/test_observability_evidence.py` (marker `z014`): one mission per app, in-memory span exporter, JSON logs, at least 10 canaries; writes `docs/evidence/observability/<app_id>.json` only after assertions pass; no Grafana needed
    - Verification: `uv run pytest -m z014 --junitxml=build/junit/z014.xml`
    - _Requirements: 18.1, 18.2, 18.3, 18.4, 18.5, 18.6, 18.8_

  - [ ] 17.6 Assign markers to upstream tests
    - Add markers `z002`, `z005` to `z011`, `z014`, `injection` to the upstream tests named in requirements 15.1, 16.1, 17.1, 18.1 and 22.1 without changing their logic
    - Verification: `uv run pytest tests/contract/test_markers_complete.py -q`
    - _Requirements: 15.1, 16.1, 17.1, 18.1, 22.1_

  - [ ] 17.7 Add the safety aggregates
    - Create `tests/integration/test_safety_aggregates.py` for `z005`, `z006`, `z008`, `z009`, `z010` (writes `build/z010-evaluation.json`) and the `z011` UI check with a Playwright `@Z-011` test: `SIMULATED` banner on every Home page with a Reading or action, none in Cloud or Status Desk
    - Verification: `uv run pytest -m "z005 or z006 or z008 or z009 or z010 or z011" -q`
    - _Requirements: 22.2, 22.3, 22.4, 22.5, 22.6, 22.7_

  - [ ]\* 17.8 Write property test for duplicate submissions
    - **Property 24: Duplicate submissions produce one provider write per action hash**
    - **Validates: Requirements 15.9, 15.7**

  - [ ]\* 17.9 Write property test for tenant registry coverage
    - **Property 25: Tenant registry coverage**
    - **Validates: Requirements 17.3, 17.4, 17.8**

  - [ ]\* 17.10 Write property test for observability evidence
    - **Property 26: Observability evidence counts and thresholds**
    - **Validates: Requirements 18.3, 18.5, 18.7**

- [ ] 18. Add hosting facts, quota docs and degraded-state tests
  - [ ] 18.1 Implement the hosting matrix check
    - Create `hosting/matrix.py`, `hosting/check.py` and `scripts/check_hosting_matrix.py` with codes `HOSTING_FIELD_MISSING`, `HOSTING_STALE`, `HOSTING_FUTURE`, `HOSTING_RUNTIME_LOW`, `HOSTING_UNCAPPED`, `HOSTING_FACT_MISSING`, `HOSTING_KEEPALIVE`; inclusive 30 day boundary; exit 2 on an unparsable matrix
    - Verification: `uv run pytest tests/unit/release_tools -q -k hosting`
    - _Requirements: 12.1, 12.2, 12.3, 12.4, 12.5, 12.6, 12.7_

  - [ ]\* 18.2 Write property test for hosting matrix rules
    - **Property 20: Hosting matrix rules**
    - **Validates: Requirements 12.1, 12.2, 12.3, 12.4, 12.5, 12.6, 12.7**

  - [ ] 18.3 Extend the hosting matrix, runbook and restore scripts (figures are a human step, OD-8)
    - Extend `docs/hosting-matrix.md` with the component and provider-facts tables and the "Review procedure" section; leave every provider figure unverified until a person records it with `verified_by`, a `verified_on` date and a source URL
    - Create `docs/runbooks/database-paused.md`, `scripts/check_db_awake.py` and `scripts/rehearse_db_restore.py` (writes `docs/evidence/hosting/restore-rehearsal.json` only from an executed run)
    - Verification: `uv run python scripts/check_hosting_matrix.py --max-age-days 30` (fails until figures are verified, by design)
    - _Requirements: 12.1, 12.8, 12.10, 12.11, 12.13, 12.14_

  - [ ] 18.4 Add degraded dependency tests
    - Create `tests/integration/test_degraded_dependencies.py`: stopped database gives 503 `checks.database` `fail` within 3 seconds and a `role="alert"` element with the Correlation_ID; model stub 503 ends a Mission `failed` with `agent_model_unavailable`; no stack trace in any body
    - Verification: `uv run pytest tests/integration/test_degraded_dependencies.py -q`
    - _Requirements: 12.12_

- [ ] 19. Write the README policy, runbooks and demo scenarios
  - [ ] 19.1 Write README sections and compatibility file
    - Add the eight level-2 headings of requirement 23.1 with the three required sentences, limitations, demo credential policy (Identity_Keys (issuer and subject) by role only, no secrets, disable date to be set by the operator), simulation boundaries, quota caveats linking to the hosting matrix, portability level and evidence section; create `docs/compatibility.md` with tested versions only after probes run
    - Make no claim of completion, live tool calls, dashboards or verified local setup
    - Verification: `uv run python scripts/check_claims.py`
    - _Requirements: 23.1, 23.2, 23.3, 23.4, 23.5, 23.6, 23.7, 23.8, 23.9, 8.14, 18.9_

  - [ ] 19.2 Write demo scenarios and runbooks
    - Create `docs/demo/<app>-scenario.json` and `docs/demo/<app>-runbook.md` for `cloud`, `home` and `status_desk` with sections `Preconditions`, `Preflight`, `Steps`, `Reset`, `If a step fails`, one level-3 heading per step, `SIMULATED` on every simulated Home step, duration at most 10 minutes, the approval window (Home 300 seconds, Cloud 900 seconds, Status Desk the global value) and an approver Identity_Key that differs from the requester on each approval step
    - Verification: `uv run python scripts/check_claims.py`
    - _Requirements: 22.8, 24.1, 24.2, 24.3, 24.4, 24.5, 24.6, 24.10, 24.11, 24.12, 24.14_

  - [ ] 19.3 Implement the demo scenario runner
    - Create `scripts/run_demo_scenario.py` (`--target local|hosted`; prints `STEP <id> PASS` or `FAIL <reason>`; `DURATION_OVER_BUDGET` above 1.5 times the stated minutes; hosted results written only when every step passes)
    - Verification: `uv run pytest tests/unit/release_tools -q -k demo_scenario`
    - _Requirements: 24.7, 24.8, 24.10_

  - [ ]\* 19.4 Write property test for runbook headings and duration
    - **Property 38: Runbook headings match the scenario, and the duration budget is exact**
    - **Validates: Requirements 24.3, 24.10**

  - [ ] 19.5 Add demo end-to-end and reproducibility tests
    - Create Playwright specs for the three scenarios (`fake` model, Local_Test_Auth; Home tagged `@Z-011`; each visible success matches a persisted `succeeded` Mission with passed required checks) and `tests/e2e/test_demo_reproducible.py` (two seeded runs equal after removing timestamps and Mission ids)
    - Verification: `pnpm exec playwright test` and `uv run pytest tests/e2e/test_demo_reproducible.py -q`
    - _Requirements: 24.9, 24.13, 9.4, 9.5_

- [ ] 20. Add spec upkeep checks and script rules
  - [ ] 20.1 Extend workspace validation
    - Extend `scripts/validate_workspace.py`: spec directories need `requirements.md`, `design.md`, `tasks.md`; a task marked `[x]` needs a passed entry in `docs/evidence/task-evidence.json` or `docs/evidence/artifacts/`; `TASKS.md` Phase 6, Phase 7 and release-gate boxes need `satisfied` in the last gate report; `docs/compatibility.md` versions equal lockfile entries
    - Verification: `uv run pytest tests/unit/release_tools -q -k validate_workspace`
    - _Requirements: 25.1, 25.2, 25.4, 25.5_

  - [ ]\* 20.2 Write property test for done tasks
    - **Property 39: Done tasks need evidence**
    - **Validates: Requirements 25.2, 25.4**

  - [ ] 20.3 Add the script-change rule to CI
    - Add `scripts/check_spec_upkeep.py` and a `backend` job step that fails and prints the script path when a `check_*` script or `release_gate.py` changes without a change under `.kiro/specs/reuse-validation/` or `docs/reference/`
    - Verification: `uv run pytest tests/unit/release_tools -q -k spec_upkeep`
    - _Requirements: 25.3_

- [ ] 21. Final checkpoint - ensure all tests pass
  - Ensure all tests pass, ask the user if questions arise.

## Notes

- Tasks marked with `*` are optional and can be skipped for a faster MVP. Mutation tests are not optional because they prove each script can fail.
- Checkpoints use the wording "Ensure all tests pass, ask the user if questions arise."
- This plan builds tooling and tests. It does not claim any acceptance item. A release claim exists only when `scripts/release_gate.py` exits 0 on executed, recorded evidence.
- Hosted verification and live provider tests are operator-run and are not part of any task here.
- Steps that need a person (11.6 for action SHAs, 18.3 for hosting figures) are not filled by a script or a model. Conflict C-1 in `design.md` (PF Requirement 2 criterion 5 against `.env.example`) is unresolved, and no task edits `.env.example`.
- Tasks that edit the same file are placed in different waves, notably `.github/workflows/ci.yml` (11.7, 13.7, 15.21), `scripts/validate_workspace.py` (10.1, 20.1) and the root `pyproject.toml` (1.3, 5.3).

## Task Dependency Graph

```json
{
  "waves": [
    { "id": 0, "tasks": ["1.1"] },
    { "id": 1, "tasks": ["1.2", "1.3", "2.1", "3.1"] },
    { "id": 2, "tasks": ["1.4", "1.5", "2.2", "2.3", "3.2", "3.3"] },
    { "id": 3, "tasks": ["2.4", "2.5", "2.6", "3.4", "3.5"] },
    { "id": 4, "tasks": ["2.7", "2.8"] },
    { "id": 5, "tasks": ["4"] },
    { "id": 6, "tasks": ["5.1"] },
    { "id": 7, "tasks": ["5.2", "5.3"] },
    { "id": 8, "tasks": ["5.5", "6.1"] },
    { "id": 9, "tasks": ["6.2"] },
    { "id": 10, "tasks": ["6.3", "6.4"] },
    { "id": 11, "tasks": ["6.5", "6.6"] },
    { "id": 12, "tasks": ["6.7"] },
    { "id": 13, "tasks": ["6.8", "6.9"] },
    { "id": 14, "tasks": ["6.10"] },
    { "id": 15, "tasks": ["5.4", "5.6", "6.11"] },
    { "id": 16, "tasks": ["6.12", "6.13", "6.14"] },
    { "id": 17, "tasks": ["6.15"] },
    { "id": 18, "tasks": ["7"] },
    {
      "id": 19,
      "tasks": ["8.1", "8.3", "8.4", "9.1", "10.1", "10.2", "10.5", "11.1"]
    },
    {
      "id": 20,
      "tasks": [
        "8.2",
        "8.5",
        "8.6",
        "9.2",
        "9.3",
        "9.4",
        "10.3",
        "10.4",
        "11.2",
        "11.3",
        "11.4"
      ]
    },
    { "id": 21, "tasks": ["8.7", "9.5", "9.6", "10.6", "11.5", "11.6"] },
    { "id": 22, "tasks": ["9.7", "9.8", "9.9", "9.10", "11.7"] },
    { "id": 23, "tasks": ["11.8"] },
    { "id": 24, "tasks": ["11.9"] },
    { "id": 25, "tasks": ["12"] },
    { "id": 26, "tasks": ["13.1", "14.1", "15.1", "15.2"] },
    {
      "id": 27,
      "tasks": ["13.2", "13.4", "13.5", "13.6", "14.2", "15.3", "15.4", "15.16"]
    },
    {
      "id": 28,
      "tasks": [
        "13.3",
        "13.7",
        "14.3",
        "15.5",
        "15.6",
        "15.7",
        "15.8",
        "15.9",
        "15.10",
        "15.11",
        "15.17",
        "15.18",
        "15.19"
      ]
    },
    {
      "id": 29,
      "tasks": ["14.4", "15.12", "15.13", "15.14", "15.15", "15.20", "15.21"]
    },
    { "id": 30, "tasks": ["16"] },
    { "id": 31, "tasks": ["17.1", "17.2", "17.3", "17.4", "17.5", "18.1"] },
    {
      "id": 32,
      "tasks": ["17.6", "17.7", "17.8", "17.9", "17.10", "18.2", "18.3", "18.4"]
    },
    { "id": 33, "tasks": ["19.1", "19.2"] },
    { "id": 34, "tasks": ["19.3"] },
    { "id": 35, "tasks": ["19.4", "19.5"] },
    { "id": 36, "tasks": ["20.1"] },
    { "id": 37, "tasks": ["20.2", "20.3"] },
    { "id": 38, "tasks": ["21"] }
  ]
}
```
