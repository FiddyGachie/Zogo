# Implementation Plan: ZOGO Home Safety

## Overview

This plan implements the `home` app of ZOGO from `requirements.md` (42 requirements: 1 to 31 as below, and 32 to 42 for public dataset replay in sections 43 to 53) and `design.md` (42 correctness properties, 15 resolved decisions and decisions D16 to D24 of the document amendment). Requirements 1 to 21 are the simulator-first hazard feature (sections 1 to 25). Requirements 22 to 31 are the utility document ingestion amendment (sections 26 to 42), which handles real user data and is not simulated. The implementation language is Python for `domains/home/` and the API, and React with strict TypeScript for `apps/home-web/`. Both come from the design, so no language question applies.

Everything is simulator-first. No task operates, connects to, or claims to operate a physical device. Every record, action, receipt and verification produced here is labelled `simulated`, and verification of a simulated closure verifies only the simulated world state. Thresholds are demonstration values and make no claim of conformity with any safety standard.

### Prerequisites

The specs `platform-foundation`, `mission-engine` and `agent-runtime` are prerequisites. Their code must exist and pass its own tests before the tasks that depend on it can be completed. This plan reuses these without redefining them: `Request_Context`, `TenantRepository`, `scoped_transaction`, `Error_Envelope`, `Redactor`, `Storage_Adapter`, the Tool_Registry and ToolBroker, the Policy_Evaluator and Approval flow, `ActionExecutor`, the Verification_Engine, `AgentRuntime`, `FakeRuntime` and `FakeModelGateway`. The cloud-security Alembic head is the parent of the Home migration. The platform-foundation `load_apps` entry-point loader and Identity_Key, mission-engine requirements 25 to 29 (mandatory approval, Terminal_Hooks, FencedTxFactory, agent run persistence, Identity_Key) and agent-runtime requirement 7 criteria 10 to 15 and requirement 9 criteria 16 to 21 are also prerequisites.

### Conventions

- Source layout follows the design: `domains/home/zogo_home/`, `apps/home-web/`, `migrations/versions/home_safety_0001.py`, `tests/unit`, `tests/integration`, `tests/contract`, `tests/e2e`, `tests/fixtures/home/`.
- Python package manager is uv and the JS package manager is pnpm. Tests use pytest with Hypothesis, Vitest with fast-check, and Playwright. No Docker and no Kubernetes.
- Integration tests need `ZOGO_TEST_DATABASE_URL` and fail with a message naming it when it is unset.
- Property tests are optional sub-tasks marked with a trailing asterisk. Each carries the tag `Feature: home-safety, Property N: title`, at least 100 examples, and a reference to its design property.
- All other tests are regular sub-tasks and must be completed with executed test evidence.
- Tool names use underscores and match `^[a-zA-Z0-9_-]{1,64}$` (for example `home_valve_close`). Permission_Names and Verification_Rule identifiers keep their dotted form.
- A task is marked complete only with executed test evidence. No task may state or imply that a real device was operated.

### Resolved decisions

All decisions of `design.md` are accepted as proposed and no task is blocked by an open decision. The table lists the tasks that implement each one. Tasks that depend on the FencedTxFactory (RD-1) can run only against a Worker that supplies it. A Worker that supplies none leaves containment disabled with 503 `containment_disabled`.

| Id    | Resolved decision                                                                                                            | Implemented by tasks                                             |
| ----- | ---------------------------------------------------------------------------------------------------------------------------- | ---------------------------------------------------------------- |
| RD-1  | FencedTxFactory for `home_valve_close` and `home_readback_collect`, both `db_writing` `app_home`; valve `approval_mandatory` | 14.1, 14.2, 14.3, 14.4, 14.5, 15.4, 16.2, 18.3, 18.6, 22.6, 23.4 |
| RD-2  | Definitive adapter error before the provider call gives `confirmed_not_applied`                                              | 14.2, 14.4                                                       |
| RD-3  | Rule TTL 300 at most the per-app `ZOGO_APPROVAL_TTL_SECONDS_HOME`, no Home TTL setting                                       | 1.2, 14.1, 14.4                                                  |
| RD-4  | Seven Tools: six read Tools plus `home_valve_close`                                                                          | 1.4, 12.3, 13.4                                                  |
| RD-5  | Degraded Readings excluded from all rules                                                                                    | 9.1, 9.3                                                         |
| RD-6  | Citation checks run in the `investigate` Task after the runtime returns                                                      | 12.4, 16.1                                                       |
| RD-7  | `SystemClock` fallback for Households with no Simulation                                                                     | 7.2, 7.3                                                         |
| RD-8  | Advisory lock for one non-terminal containment per Incident and Device                                                       | 16.2, 18.3                                                       |
| RD-9  | `home_contact` retained                                                                                                      | 3.2, 4.2                                                         |
| RD-10 | Incident report open to `viewer`, including the approver Identity_Key                                                        | 18.2, 19.1                                                       |
| RD-11 | Real device provider out of scope, `docs/HOME-REAL-DEVICE-GATE.md` only                                                      | 13.1, 24.1                                                       |
| RD-12 | No live verification claims                                                                                                  | 24.2, 24.4                                                       |
| RD-13 | Tool names use underscores                                                                                                   | 1.3, 1.4, 12.3, 13.4, 14.2, 14.3                                 |
| RD-14 | Identity_Key (issuer, subject) for requesters, approvers and actors                                                          | 14.4, 19.1, 22.4                                                 |
| RD-15 | `zogo.apps` entry point, no Composition_Root, per-app names                                                                  | 1.2, 1.3                                                         |

### Utility document ingestion (Requirements 22 to 31)

Sections 26 to 42 implement the amendment of Requirements 22 to 31 and the design section `Utility Document Ingestion and Consumption`. They are appended after section 25 so that no existing task id or checkbox changes. They depend on the earlier sections as follows: 26 on 2.1, 27 on 3.x and 4.x, 29 and 33 on the Storage_Adapter, 30 on 16 (mission types) and on the agent-runtime `FakeRuntime`, 34 on 18.1, 37 on 22.1. No in-memory shortcut replaces the database for documents (conflict C9 of the design). Live extraction (42.1) is blocked on an owner-configured vision profile and on prerequisites P5 to P8 of the design.

| Requirement | Tasks                    | Requirement | Tasks                          |
| ----------- | ------------------------ | ----------- | ------------------------------ |
| 22          | 28.1 to 28.5, 29.2, 34.1 | 27          | 26.1, 26.2, 27.2, 34.2         |
| 23          | 29.1, 29.3, 34.1, 38.1   | 28          | 27.4, 32.1 to 32.3, 34.2, 37.4 |
| 24          | 30.1, 30.4, 38.3, 42.1   | 29          | 26.2, 33.1 to 33.3, 35.1, 38.1 |
| 25          | 30.2 to 30.6, 38.2, 42.1 | 30          | 27.1, 34.3, 35.1, 40.2         |
| 26          | 26.3, 31.1 to 31.3, 34.1 | 31          | 37.1 to 37.5                   |

Open questions of the owner (design section `Open questions for the owner`, Q1 to Q10) do not block any task except 42.1. Q1 sets the retention defaults, Q7 and Q8 are settled by tasks 28.1 and 30.3.

## Tasks

- [x] 1. Home domain skeleton, settings, manifest and import-boundary checks
  - [x] 1.1 Create the `domains/home/zogo_home/` package skeleton and primitives
    - Create the package layout of the design with empty modules and `__init__.py` files for registry, readings, rules, incidents, simulator, devices, agent, claims, tools, verifiers, missions, report, services, routes and migrations_support
    - Implement `clock.py` (`Clock` Protocol, `SystemClock`, `VirtualClock` that never moves backwards and rejects `seconds` below 1), `prng.py` (`derive_noise` from SHA-256 of `{seed}:{sensor_ref}:{step_index}` mapped to 4 decimal places) and `namespace.py` (`ZOGO_HOME_NAMESPACE`)
    - Create `limitations.py` with the fixed Limitation, Assumption and recommended-action texts, the Simulation_Banner and Disclaimer_Text constants, and `banned_phrases.json` with the patterns of R5.12
    - Create `scripts/home_core_allowlist.txt` listing only the migration file
    - Write unit tests for `VirtualClock` and `derive_noise` bounds
    - _Requirements: 1.1, 1.5, 4.2, 4.7, 5.12, 5.13_

  - [x] 1.2 Add `HomeSettings` and `.env.example` entries
    - Add the variables of the R21 table and the seven Max_Age variables of R3 to the platform `Settings` model with the stated ranges and cross-field rules (tolerate skew at most reject skew, settle seconds below window seconds)
    - Validate at startup, exit non-zero before binding a port or claiming a Dispatch_Record, log one record per invalid variable naming it and never its value, accept only `simulator` for `ZOGO_HOME_ACTION_PROVIDER`
    - Add every variable to `.env.example`
    - Define no approval TTL variable (the default policy rule carries `approval_ttl_seconds` 300, at most the per-app Effective_Approval_TTL `ZOGO_APPROVAL_TTL_SECONDS_HOME`) and validate the per-app variables `ZOGO_DATABASE_URL_HOME`, `ZOGO_STORAGE_ACCESS_KEY_HOME` and `ZOGO_STORAGE_SECRET_KEY_HOME` through the platform naming function
    - _Requirements: 3.1, 11.2, 21.1, 21.2_

  - [x] 1.3 Implement the `home` App_Manifest and `register_home`
    - Create `manifest.py` with the seven modules, `storage_prefix` `home/`, the six `required_permissions`, `HOME_MODULES` for the Module_Allowlist and `get_app_definition` as the entry point target
    - Implement `register_home(registries)` with explicit ordered calls (Tools, AgentDefinition, Mission_Types and required rules, Verifiers, default policy rules) that exits non-zero on any failure before a port is bound
    - Declare the `zogo.apps` entry point `home` in `domains/home/pyproject.toml` returning the Home App_Definition (manifest and module mapping), create no composition-root file for Home, add no Home import under `services/api/`, and call `register_home` from the API and Worker startup after `load_apps` has loaded it
    - Write a test that the App_Registry resolves all seven module names, that a failing registration exits non-zero, and that the generic loader registers `home` with zero changed files under `packages/` and `services/api/`
    - _Requirements: 1.6, 1.7, 1.13, 1.14, 1.15_

  - [x] 1.4 Implement static boundary checks H1 to H10
    - Add checks H1 to H10 to `scripts/validate_workspace.py` and `tests/unit/test_home_boundaries.py`, each printing the offending path and exiting non-zero, with one failing and one passing fixture per rule
    - Include the `eval` and `exec` check (H5), the Tool_Registry sensitivity check (H6), the route-database-import check (H7), the Tool name set check (H8), the file and fixture patterns (H9) and the bundle and docs banned-phrase scan (H10)
    - Create an initial `docs/HOME-REAL-DEVICE-GATE.md` and add the Disclaimer_Text to `README.md` so that H9 passes; task 24.1 finalises both
    - H1 allows no exception for `services/api/app_modules.py`, and H6 also asserts `approval_mandatory` true and `db_writing` `app_home` for `home_valve_close`, `db_writing` `app_home` for `home_readback_collect` only among read Tools, and the Tool name pattern
    - Resolved decision RD-4: H8 asserts six read Tools plus `home_valve_close`
    - _Requirements: 1.2, 1.3, 1.4, 1.5, 1.8, 1.9, 1.10, 1.15, 2.10, 11.3, 17.5, 21.10_

  - [x] 1.5 Write unit tests for settings, manifest and primitives
    - Test out-of-range and cross-field settings exit non-zero with the variable name and no value, and that every setting appears in `.env.example`
    - Test that `ZOGO_HOME_ACTION_PROVIDER` other than `simulator` exits with `provider_not_supported`
    - _Requirements: 11.2, 21.1, 21.2_

- [ ] 2. Database migration, RLS and grants
  - [x] 2.1 Create Alembic revision `home_safety_0001` with tables and constraints
    - Create all 14 Home_Entity tables plus `home_sim_receipt` and `home_rate_window` in schema `app_home` with `tenant_id`, `app_id` CHECK equal to `home`, composite parent keys, the CHECKs on enumerated values, `simulated boolean NOT NULL` without default on the eight tables, the `source`/`simulated` CHECK on `home_reading`, and the primary key `(tenant_id, app_id, event_id)`
    - Add the partial unique indexes (one open Incident per key, one running Simulation per Household), the query indexes, the Incident `simulated` trigger and the deferrable at-least-one-signal constraint trigger
    - Set the parent revision to the cloud-security head
    - _Requirements: 5.1, 5.2, 5.4, 6.11, 8.6, 9.1, 21.3, 21.4_

  - [ ] 2.2 Add RLS, grants, tenant-table registry entries and app seed
    - Enable and force RLS with the `tenant_app_isolation` policy on every Home_Entity using `platform.current_tenant()` and `platform.current_app()`
    - Apply the grant table of the design to `zogo_app_home`, none to `zogo_app_cloud`, `DELETE` on `home_reading` only, and no `UPDATE` or `DELETE` on `platform.audit_event`
    - Register every Home_Entity in the tenant-table registry and seed the `home` app row
    - _Requirements: 1.11, 18.1, 18.5, 20.8, 21.3_

  - [ ] 2.3 Write migration and database tests
    - Test upgrade, downgrade to the cloud-security head and upgrade with a zero-line schema dump difference, forced RLS on every table, and no `TRUNCATE` grant
    - Test the CHECKs, the Incident `simulated` trigger, the at-least-one-signal trigger and the unique `event_id` constraint
    - Test SQLSTATE `42501` for `SELECT` on `app_cloud` tables as `zogo_app_home` and on Home tables as `zogo_app_cloud`
    - _Requirements: 1.11, 5.2, 5.4, 9.1, 18.3, 18.4, 21.3, 21.4_

- [ ] 3. Models and repositories
  - [ ] 3.1 Implement Pydantic models for registry entities and responses
    - Create the create models with `extra="forbid"` and the field limits of the R2 table, and response models that include a required `simulated` for Reading, Sensor, Device, Simulation, Incident, Incident_Signal, Containment and report
    - Create shared enums for Sensor_Type, Device_Type, Hazard_Type, severity, status, quality, source and Failure_Mode
    - _Requirements: 2.1, 5.5_

  - [ ] 3.2 Implement repositories on `TenantRepository`
    - Create repositories for household, zone, sensor, device, capability, contact, reading, sensor state, rule state, incident, signal, simulation, sim device state, sim receipt, containment and rate window
    - Apply the tenant and app predicate to every statement, accept no `tenant_id` or `app_id` from callers, and enforce the registry limits of R2
    - Return an identical not-found result for another tenant, another app and a missing id
    - Resolved decision RD-9: contacts are stored and tested but no consumer reads them in the first scope
    - _Requirements: 2.6, 2.7, 18.6_

  - [ ] 3.3 Write repository tests
    - Test scope predicates, registry limits, identical not-found shape and rejection of scope parameters
    - _Requirements: 2.6, 2.7, 18.6_

  - [ ]\* 3.4 Write property test for registry scope and limits
    - **Property 22: Registry scope and limits**
    - **Validates: Requirements 2.6, 2.7**

- [ ] 4. Privacy validators and registry service
  - [x] 4.1 Implement privacy validators
    - Implement `find_forbidden_field` at any nesting depth, `detect_personal_data` (email, 7 or more digits, street address) and `sanitise_text` (control characters to U+FFFD, bidi overrides rejected, length limit)
    - _Requirements: 2.2, 2.3, 2.8_

  - [ ] 4.2 Implement the registry create service
    - Apply the fixed check order: forbidden field, model validation, `capabilities` field, type lists, free-text pattern, sanitiser, scope of references, registry limits
    - Return error details that name field paths only, write one Audit_Event per create and per Device status change without free-text values, and implement the Device `PATCH` status update
    - Resolved decision RD-9: Contact create is implemented for the registry only
    - _Requirements: 2.1, 2.2, 2.3, 2.4, 2.5, 2.6, 2.7, 2.8, 2.9, 2.11_

  - [ ] 4.3 Write malformed-input and seed tests
    - Test the six malformed cases of R2.12 with exact codes and statuses, and that seed and fixture files contain only synthetic identities
    - _Requirements: 2.10, 2.12_

  - [ ]\* 4.4 Write property test for privacy validators
    - **Property 21: Privacy validators**
    - **Validates: Requirements 2.2, 2.3, 2.8**

- [ ] 5. Checkpoint - Ensure all tests pass
  - Ensure all tests pass, ask the user if questions arise.

- [ ] 6. Reading schema and deterministic simulator engine
  - [x] 6.1 Implement the reading schema and Sensor_Catalog
    - Implement `ReadingIn`, `SENSOR_CATALOG`, `validate_reading`, `canonical_form` (RFC 8785, value as 4-place string), `checksum` and `confidence`
    - Reject `device_id`, `tenant_id` and `app_id` in the body, enforce unit, finiteness and range, and store `value` as `numeric(12,4)`
    - _Requirements: 3.1, 3.2, 3.3, 3.4, 3.5, 3.6, 3.7, 3.8_

  - [x] 6.2 Implement the Scenario model, printer and eight Scenario files
    - Create `Scenario` and `ScenarioStep` with `extra="forbid"`, `print_scenario` in canonical form, and the eight Scenario JSON files of the R4 table with `scenario_version` 1
    - Use only synthetic labels and annotations
    - _Requirements: 4.9, 4.14, 2.10_

  - [ ] 6.3 Implement the pure stream generator and golden files
    - Implement `generate_stream(scenario, seed, failure_mode, simulation_id, from_t, to_t, device_state)` with no wall clock, environment or network access, UUID version 5 event ids and noise from `derive_noise`
    - Commit golden files under `tests/fixtures/home/golden/` and compare byte for byte
    - _Requirements: 4.1, 4.2, 4.3, 4.4, 4.15_

  - [ ] 6.4 Write unit tests for the reading catalog and simulator
    - Test at least 3 valid and 3 invalid values for each of the 7 Sensor_Types with exact error codes, golden-file equality, and Scenario file parsing
    - _Requirements: 3.10, 4.3, 4.9, 4.15_

  - [ ]\* 6.5 Write property test for reading validation
    - **Property 4: Reading validation follows the catalog**
    - **Validates: Requirements 3.1, 3.2, 3.3, 3.4, 3.10**

  - [ ]\* 6.6 Write property test for reading canonical form
    - **Property 5: Reading canonical round trip and checksum**
    - **Validates: Requirements 3.5, 3.9**

  - [ ]\* 6.7 Write property test for Scenario round trip
    - **Property 3: Scenario round trip**
    - **Validates: Requirements 4.9**

  - [ ]\* 6.8 Write property test for simulator determinism
    - **Property 1: Simulator determinism and identifiers**
    - **Validates: Requirements 4.1, 4.2, 4.3, 4.4, 4.14, 4.15**

  - [ ]\* 6.9 Write property test for the virtual clock
    - **Property 2: Virtual clock advances by exactly the sum**
    - **Validates: Requirements 4.5, 4.6, 4.7**

- [ ] 7. Ingestion service, simulation service and routes
  - [ ] 7.1 Implement effective-time and rate-limit functions
    - Implement `effective_at` with backfill, tolerate and reject skew rules, and the sliding-window limiter over a Clock and `home_rate_window` with `Retry-After` from 1 to 60
    - _Requirements: 6.12, 6.13, 6.14, 6.16_

  - [ ] 7.2 Implement `IngestionService.ingest`
    - Implement the ordered steps of the design in one `scoped_transaction`: validation, sensor lookup, `simulated` and `source` checks, real-reading switch, effective time, `INSERT ... ON CONFLICT DO NOTHING` with duplicate and conflict results, `out_of_order` flagging and sensor state update
    - Expose a post-ingest hook interface that task 10.4 binds to the rule engine, and use the same function for the API and the simulator
    - Resolved decision RD-7: `SystemClock` is used when no Simulation runs
    - _Requirements: 5.3, 6.1, 6.6, 6.7, 6.8, 6.9, 6.10, 6.11, 6.15, 6.18, 6.21, 7.1_

  - [ ] 7.3 Implement `SimulationService` and `ClockResolver`
    - Implement create, advance and stop with `scenario_unknown`, `failure_mode_unknown`, `simulation_already_running`, `simulation_not_running` and `advance_too_large`, registration of simulated Zones, Sensors and Devices, and no background ticker
    - Implement `ClockResolver.for_household` returning the Simulation `VirtualClock` or `SystemClock`
    - _Requirements: 4.5, 4.6, 4.8, 4.10, 4.11, 4.12, 4.13_

  - [ ] 7.4 Implement readings and simulation routes
    - Add `POST /api/v1/home/readings`, `GET /api/v1/home/sensors/{sensor_id}/readings`, and the simulation create, advance, stop and get routes as thin routers
    - Apply body size, media type, batch size, scope-parameter and role checks before any write, and return `X-Correlation-ID`
    - _Requirements: 6.1, 6.2, 6.3, 6.4, 6.5, 6.16, 6.17, 17.7_

  - [ ] 7.5 Write ingestion integration tests
    - Test 20 concurrent identical submissions (one accepted and 19 duplicates), rate limit, skew and backfill limits, a foreign `sensor_id` giving `sensor_not_found`, the identical rejection code from the simulator and the endpoint, and flapping-free idempotent duplicates
    - _Requirements: 6.9, 6.10, 6.11, 6.12, 6.13, 6.14, 6.16, 6.21, 18.7_

  - [ ]\* 7.6 Write property test for effective time
    - **Property 10: Effective time, backfill and skew**
    - **Validates: Requirements 6.12, 6.13, 6.14**

  - [ ]\* 7.7 Write property test for the rate limiter
    - **Property 11: Rate limiter**
    - **Validates: Requirements 6.16**

  - [ ]\* 7.8 Write property test for ingestion idempotency
    - **Property 8: Ingestion idempotency**
    - **Validates: Requirements 6.9, 6.10, 6.11**

- [ ] 8. Freshness tracker
  - [ ] 8.1 Implement freshness functions
    - Implement `age_seconds`, `freshness_state`, `is_current` and `device_online` as pure functions of the injected Clock, with Freshness_State never stored
    - Implement the sensor-status read model with `confidence` by quality and 0.00 for a Sensor with no Reading
    - _Requirements: 7.1, 7.2, 7.3, 7.4, 7.5, 7.6, 7.7_

  - [ ] 8.2 Write freshness boundary tests
    - Test ages Max_Age, Max_Age plus 1, 3 times Max_Age and 3 times plus 1 for each Sensor_Type, and an `offline` result for a Sensor with no Reading
    - _Requirements: 7.8, 7.9_

  - [ ]\* 8.3 Write property test for freshness
    - **Property 12: Freshness is a pure, monotone function**
    - **Validates: Requirements 7.2, 7.3, 7.8, 7.9**

- [ ] 9. Rule catalog, engine and correlation
  - [x] 9.1 Implement the Rule_Catalog `home-rules-v1` and `evaluate`
    - Implement rules HW-01, HW-02, HG-01, HG-02, HS-01 and HS-02 with trigger, clear, debounce and hysteresis, ordering by (`effective_at`, `event_id`), current `good` Readings only, series ended by a missing or `bad` Reading, and `active` kept while a Sensor is stale or offline
    - Exclude degraded Readings from every rule and add only the `reading_quality_degraded` Limitation
    - Resolved decision RD-5: no rule accepts degraded corroboration
    - _Requirements: 8.1, 8.2, 8.3, 8.4, 8.5, 3.7_

  - [ ] 9.2 Implement `correlate` for HX-01 to HX-06
    - Return Incident drafts with hazard type, severity and Ambiguity_Codes, never lower severity, remove an Ambiguity_Code only when HX-01 or HX-02 applies, and create no Incident from HS-02 alone
    - _Requirements: 8.8, 8.9_

  - [ ] 9.3 Write rule and correlation fixtures
    - Add at least 2 positive and 2 negative fixtures per rule and correlation (single wet Reading, flow 5.9, gas 9.9, a trigger split by a `bad` Reading, a stale Reading at Max_Age plus 1) asserting the exact Incident and signal set
    - _Requirements: 8.11, 8.13_

  - [ ]\* 9.4 Write property test for rule determinism
    - **Property 14: Rule evaluation is deterministic**
    - **Validates: Requirements 8.1, 8.2, 8.13**

  - [ ]\* 9.5 Write property test for hysteresis
    - **Property 15: Hysteresis prevents flapping**
    - **Validates: Requirements 8.4, 8.5, 8.12**

  - [ ]\* 9.6 Write property test for severity monotonicity
    - **Property 16: Severity monotonicity**
    - **Validates: Requirements 8.8, 8.13**

  - [ ]\* 9.7 Write property test for correlation outcomes
    - **Property 18: Correlation outcomes and ambiguity**
    - **Validates: Requirements 8.9, 9.2**

- [ ] 10. Incident assessor, limitations and resolution
  - [ ] 10.1 Implement the incident assessor
    - Implement `decide_incident_changes` for open, reopen within cooldown, new Incident after cooldown, attach further signals and at most one open Incident per key
    - Persist Rule_States, Incidents, Incident_Signals (with copies of value, unit, observed_at and checksum) and the Audit_Events `incident_opened`, `incident_reopened` and `home_rule_state_changed` with `simulated`
    - Reject an Incident without evidence with `incident_without_evidence`
    - _Requirements: 8.6, 8.7, 8.10, 8.14, 9.1, 9.2, 9.13_

  - [ ] 10.2 Implement limitations, recommended actions and timeline
    - Implement `derive_limitations`, `select_actions` and `build_timeline` from persisted records, with `not_certified_safety_system` present exactly once and no model-written action
    - _Requirements: 9.3, 9.4, 9.5, 9.6, 9.12_

  - [ ] 10.3 Implement resolution and clearance
    - Implement clearance (all Rule_States cleared for at least 60 seconds of Clock time), the resolution service for `acknowledged`, `resolved` and `dismissed`, and the 409 codes `incident_not_open` and `containment_in_progress`
    - Change `status` only by clearance, reopening or the resolution endpoint, and write an Audit_Event without the note text
    - _Requirements: 9.8, 9.9, 9.10, 9.11_

  - [ ] 10.4 Wire rule evaluation into ingestion
    - Bind the post-ingest hook of `IngestionService` to the rule engine, correlation and assessor so that Readings and their rule effects commit in one transaction and the whole set of stored Readings of the affected Sensors is re-evaluated
    - _Requirements: 6.15, 6.19, 8.10_

  - [ ] 10.5 Write incident integration tests
    - Test one expected Incident set per Scenario of the R4 table including `duplicates_out_of_order_v1` equal to `water_leak_basement_v1`, the 10-minute flapping test (at most 1 Incident, 0 clears, `reopen_count` 0), no Incident when the Clock is advanced past Max_Age, and a table-driven Limitation test with one present and one absent fixture per code
    - _Requirements: 4.14, 8.12, 9.2, 9.3_

  - [ ]\* 10.6 Write property test for open Incident uniqueness
    - **Property 17: At most one open Incident per key, with cooldown reopen**
    - **Validates: Requirements 8.6, 8.7**

  - [ ]\* 10.7 Write property test for Incident evidence
    - **Property 19: Every Incident cites evidence**
    - **Validates: Requirements 9.1**

  - [ ]\* 10.8 Write property test for limitations and actions
    - **Property 20: Limitations and recommended actions are derived**
    - **Validates: Requirements 9.3, 9.4, 9.12**

  - [ ]\* 10.9 Write property test for ingestion order independence
    - **Property 9: Ingestion order independence**
    - **Validates: Requirements 6.15, 6.19, 8.1**

- [ ] 11. Checkpoint - Ensure all tests pass
  - Ensure all tests pass, ask the user if questions arise.

- [ ] 12. Hazard investigation agent, claims guard and citation validation
  - [ ] 12.1 Implement the claims guard
    - Implement `first_match` and `guard(text, template)` over `banned_phrases.json` with bounded quantifiers, whole-string exemption only for the Disclaimer_Text and Simulation_Banner, a `home_claim_rejected` event with the pattern index and no matched text, and the `explanation_unavailable` Limitation
    - Add a test set of at least 20 violating and 20 acceptable phrases and a long-input backtracking test
    - _Requirements: 5.11, 5.12, 5.13, 5.15, 5.16_

  - [ ] 12.2 Implement the agent schemas, templates and definition
    - Implement `HomeInvestigationInput`, `Hypothesis` and `HomeInvestigationOutput` with `extra="forbid"` and no severity, status, Tool, device or action field
    - Implement deterministic explanation templates and the `home_hazard_investigator` AgentDefinition version `1.0.0` with the fixed allowlist, scope, budgets, empty `delegates_to`, `model_profile` from `ZOGO_HOME_MODEL_PROFILE` and no model identifier
    - _Requirements: 10.3, 10.8, 10.9, 10.10_

  - [ ] 12.3 Implement the read Tools of the agent
    - Register `home_incident_get`, `home_readings_collect`, `home_sensors_get_status` and `home_devices_list_capabilities` with Sensitivity `read`, `idempotent_safe` true, `additionalProperties` false, `approval_mandatory` false, no `db_writing`, no `tenant_id`, `app_id` or `mission_id` property, and `tenant_scope_violation` on foreign ids
    - Limit `home_readings_collect` to 500 Readings, create `observed` Evidence_Items with simulated provenance, and pass untrusted labels only inside Untrusted_Blocks
    - Resolved decision RD-4: six read Tools plus `home_valve_close`
    - _Requirements: 10.4, 10.5, 15.7, 15.8, 15.9, 14.4_

  - [ ] 12.4 Implement the citation validator and investigate fallback
    - Implement `CitationValidator.validate` so each `evidence_ids` entry resolves in the Mission tenant and app and was returned by a Tool call of the same Agent_Run, and the claims guard finds no banned phrase
    - Fall back to the template explanation with `explanation_unavailable` after repair attempts, without a model profile, or with a disabled profile, and mark model text `source_of_truth` false
    - Resolved decision RD-6: checks run in the `investigate` Task after the runtime returns
    - _Requirements: 10.6, 10.7, 10.8_

  - [ ] 12.5 Write agent tests with `FakeRuntime`
    - Test least privilege for a scripted model requesting `home_valve_close`, `home_readback_collect`, `home_containment_precheck`, a shell Tool and a foreign-tenant Tool (denied rows, `tool_denied` events, 0 Proposed_Actions, 0 intents, 0 simulator changes)
    - Test each output failure of R10.11 and that an output claiming the valve is closed changes no Incident, check or state
    - _Requirements: 10.4, 10.9, 10.11_

  - [ ]\* 12.6 Write property test for the claims guard
    - **Property 31: Banned phrases are caught and constants are exempt**
    - **Validates: Requirements 5.11, 5.12, 5.13, 5.15, 5.16, 15.5**

  - [ ]\* 12.7 Write property test for citation validation
    - **Property 33: Citation validation**
    - **Validates: Requirements 10.6, 10.7, 10.8**

- [ ] 13. Device capability registry and simulator action provider
  - [x] 13.1 Define the provider Protocol and provider mapping
    - Create the `DeviceActionProvider` Protocol, provider error classes, the explicit `PROVIDERS` mapping containing only `simulator`, and startup validation that exits with `provider_not_supported` for any other value
    - Resolved decision RD-11: no real provider is implemented or implied
    - _Requirements: 11.1, 11.2_

  - [x] 13.2 Implement `SimulatorActionProvider`
    - Implement `discover_capabilities`, `execute` and `read_state` over `home_sim_device_state` and `home_sim_receipt`, idempotent by key, with the four Failure_Modes, UUID version 5 receipt ids and `simulated` true on every receipt
    - Generate valve, flow and gas Readings only from the Scenario and `valve_state`, never from an action response field
    - _Requirements: 11.4, 11.5, 11.10, 11.11, 11.12, 11.13_

  - [ ] 13.3 Implement the capability registry and discovery hook
    - Implement `DeviceCapabilityRegistry` storing one row per discovered Capability with `discovered_by`, `discovered_at` and `precondition_codes`, call discovery when a simulated Device is registered, and expose the capabilities read service for `GET /api/v1/home/devices/{device_id}/capabilities`
    - Define `CloseValveParameters` with `extra="forbid"` and no float field
    - _Requirements: 2.5, 11.4, 11.6, 11.7, 11.8, 11.9_

  - [ ] 13.4 Implement `check_preconditions` and the precheck Tool
    - Implement the pure check in the fixed order of R12.3 returning the first failing reason code, and register `home_containment_precheck` with Sensitivity `read`
    - _Requirements: 12.2, 12.3, 15.7_

  - [x] 13.5 Write provider contract tests and registry tests
    - Add `tests/contract/test_device_provider.py` covering discovery, key idempotency, refusal of an unknown Capability and refusal of a disabled Device, plus tests that a client cannot declare a Capability and that 5 concurrent calls with one key give 1 state change
    - _Requirements: 11.9, 11.12, 11.14_

  - [ ]\* 13.6 Write property test for preconditions
    - **Property 23: Precondition check**
    - **Validates: Requirements 12.3, 13.4**

  - [ ]\* 13.7 Write property test for receipt idempotency
    - **Property 26: Receipt idempotency**
    - **Validates: Requirements 11.12, 11.13, 13.6, 13.8, 13.9**

  - [ ]\* 13.8 Write property test for failure modes
    - **Property 27: Failure modes**
    - **Validates: Requirements 11.10, 11.11**

- [ ] 14. Valve-close tool, readback collector and policy self-check
  - [ ] 14.1 Implement the fenced-transaction availability check, feature flags and policy rules
    - Check at startup that the FencedTxProvider supplies a FencedTxFactory for `home_valve_close` and `home_readback_collect`, set `HomeFeatureFlags.containment_enabled` false and log the Tool names when none is supplied (runtime degradation, 503 `containment_disabled`)
    - Seed the default `home` policy rule for `home_valve_close` with Roles `member`, `admin`, `owner`, `allow_self_approval` false and `approval_ttl_seconds` equal to 300 (at most the Effective_Approval_TTL of `home`), and run the startup policy self-check that disables containment unless the result is `require_approval`, the Tool is not in the mission-engine disabled set and its rule is not quarantined, mapping `feature_disabled` for `home_containment` to `containment_policy_misconfigured`
    - Resolved decision RD-3: the rule `approval_ttl_seconds` is 300 and must not exceed the per-app Effective_Approval_TTL (`ZOGO_APPROVAL_TTL_SECONDS_HOME`), an Approval uses the smaller value, with no Home TTL setting
    - _Requirements: 12.8, 12.9, 12.10_

  - [ ] 14.2 Implement the `home_valve_close` adapter
    - Register the Tool with Sensitivity `device_actuation`, `approval_mandatory` true, `db_writing` `app_home`, `idempotent_safe` false and permission `home.valve.actuate`, re-run `check_preconditions` immediately before the provider call, call the provider with key `{mission_id}:{task_id}:{operation_index}`, and write receipt id and `applied_at` to `home_containment` in the same fenced transaction as the Action_Receipt
    - Raise DefinitiveAdapterError `precondition_failed` (and `fenced_tx_unavailable` when `ToolContext.fenced_tx_factory` is `None`) with zero provider calls and `provider_call_made` false, return a ToolResult whose `provider_call_made` is true from the moment the provider `execute` is invoked, return the stored result for a stored key, never retry automatically, and keep the factory out of logs, events, rows and results
    - Resolved decision RD-2: a DefinitiveAdapterError raised before the provider call gives `confirmed_not_applied` (mission-engine R13 criterion 14)
    - _Requirements: 13.1, 13.4, 13.6, 13.7, 13.8, 13.10, 13.12, 13.13_

  - [ ] 14.3 Implement the `home_readback_collect` Tool
    - Register the Tool with Sensitivity `read`, `approval_mandatory` false and `db_writing` `app_home`, poll at most `ZOGO_HOME_OBSERVE_MAX_POLLS` times, advance the Virtual_Clock by `ZOGO_HOME_SIM_STEP_SECONDS` before each later poll under `auto_advance` through the fenced factory with an idempotent poll index, never wait on a wall clock, and create one `observed` Evidence_Item per Sensor with the provenance fields of R14.4
    - _Requirements: 14.3, 14.4, 15.11_

  - [ ] 14.4 Write executor and adapter tests
    - Using a provider fake that counts state changes, assert 0 changes before approval, 1 change and 1 receipt after approval by an admin with another Identity_Key, and 0 changes after deny, expiry (the 300-second Approval TTL elapsed) and self-approval by the same Identity_Key (403 `self_approval_forbidden`), and assert that the same subject under another issuer is accepted as another approver
    - Assert the Approval description starts with `[SIMULATED]`, `action_hash_mismatch` after a changed `device_id`, zero provider calls when a precondition fails at execution time, an `unresolved` intent, `needs_attention` and no automatic retry after `device_timeout` and `provider_error`, and zero provider calls with `fenced_tx_unavailable` when the factory is `None`
    - Resolved decision RD-2: a DefinitiveAdapterError raised before the provider call gives `confirmed_not_applied` (mission-engine R13 criterion 14)
    - Resolved decision RD-3: the rule `approval_ttl_seconds` is 300 and must not exceed the per-app Effective_Approval_TTL (`ZOGO_APPROVAL_TTL_SECONDS_HOME`), an Approval uses the smaller value, with no Home TTL setting
    - _Requirements: 12.11, 13.2, 13.3, 13.4, 13.5, 13.9, 13.10, 13.14_

  - [ ]\* 14.5 Write property test for approval gating
    - **Property 25: No provider call before a valid approval**
    - **Validates: Requirements 13.2, 13.3, 13.4, 13.5**

- [ ] 15. Verifiers and containment status
  - [x] 15.1 Implement readback selection and verdict functions
    - Implement `ReadbackCriteria`, `counting_readings`, `verdict_valve_closed`, `verdict_flow_stopped` and `verdict_readback_fresh` as pure functions that ignore receipt status, provider responses and model text
    - _Requirements: 14.2, 14.5, 14.6, 14.7, 14.8, 14.9_

  - [ ] 15.2 Implement and register the Home Verifiers
    - Implement `home.valve_closed_confirmed`, `home.flow_stopped`, `home.readback_fresh`, `home.simulated_flag_consistent`, `home.claims_policy`, `home.evidence_complete` and `home.no_personal_data` reading persisted records only, yielding `skipped` on error, timeout or missing prerequisite
    - Leave the Incident `status` unchanged when a containment fails or needs attention
    - _Requirements: 5.8, 14.1, 14.9, 14.10, 14.15, 15.3, 15.4, 15.5, 15.6_

  - [ ] 15.3 Implement `containment_status`
    - Implement the pure mapping of R12.12 from Mission state, `state_reason` and Action_Intent status with no stored column, and a rule that no field states containment from the receipt alone
    - _Requirements: 12.12, 14.11_

  - [ ] 15.4 Write containment verification tests
    - Test `valve_stuck_open` giving `verification_failed`, a silent flow Sensor giving `skipped` and `needs_attention`, stale and backdated Readings not passing, degraded Readings excluded, a missing Verifier giving `needs_attention`, and a model statement changing nothing
    - Test one fixture per `containment_status` value and the offline valve Sensor reason
    - _Requirements: 12.13, 14.8, 14.9, 14.10, 14.12_

  - [ ]\* 15.5 Write property test for readback selection
    - **Property 28: Readback selection is independent of the action response**
    - **Validates: Requirements 14.2, 14.4, 14.8**

  - [ ]\* 15.6 Write property test for verifier verdicts
    - **Property 29: Verifier verdicts**
    - **Validates: Requirements 14.5, 14.6, 14.7, 14.9**

  - [ ]\* 15.7 Write property test for containment status
    - **Property 24: Containment status derivation**
    - **Validates: Requirements 12.12, 14.11**

  - [ ]\* 15.8 Write property test for verification aggregation
    - **Property 30: Verification aggregation decides containment**
    - **Validates: Requirements 14.10, 14.13, 14.15**

  - [ ]\* 15.9 Write property test for verifier corruption detection
    - **Property 36: Verifier checks detect corruption**
    - **Validates: Requirements 5.8, 15.4, 15.5, 15.6**

  - [ ]\* 15.10 Write property test for stale readings
    - **Property 13: Stale readings are never current**
    - **Validates: Requirements 7.4, 8.3, 9.2, 14.8**

  - [ ]\* 15.11 Write property test for quality exclusion
    - **Property 6: Quality exclusion and confidence**
    - **Validates: Requirements 3.6, 3.7, 3.8**

- [ ] 16. Mission types and workflows
  - [ ] 16.1 Implement the `home_hazard_investigation` Mission_Type
    - Register the inputs schema `{"incident_id": uuid}`, the deterministic planner (`collect`, `status`, and `investigate` only for an ambiguous Incident), the four required rules, and the Snapshot written in the `collect` Task transaction
    - Make the `investigate` Task succeed with `{"status": "unavailable"}` on any agent failure so the Mission never fails for that reason
    - _Requirements: 10.1, 10.7, 15.1, 15.2, 15.3, 15.11_

  - [ ] 16.2 Implement the `home_containment` Mission_Type
    - Register the inputs schema `{"incident_id": uuid, "device_id": uuid}`, the planner (`precheck`, `contain` depending on `precheck`, `observe` depending on `contain`), the six required rules, the `tenant_scope_violation` check on dispatch, and the non-terminal duplicate check under an advisory lock keyed on Incident and Device
    - Resolved decision RD-8: advisory lock instead of a unique index
    - _Requirements: 12.4, 14.1, 15.1, 15.2, 18.9_

  - [ ] 16.3 Write mission workflow tests
    - Test 0 Agent_Runs for each deterministic Scenario Incident and at least 1 for each ambiguous one, the restart test (Worker terminated after `collect`, second Worker completes with `attempt_count` 1 and no duplicate Evidence_Item), and the Tool name set assertion
    - _Requirements: 10.2, 15.12, 15.13_

  - [ ]\* 16.4 Write property test for planner shape
    - **Property 34: Planner shape**
    - **Validates: Requirements 10.1, 15.2**

- [ ] 17. Checkpoint - Ensure all tests pass
  - Ensure all tests pass, ask the user if questions arise.

- [ ] 18. API routes, roles and error codes
  - [ ] 18.1 Implement `HomeService` and registry, sensor and device routes
    - Add thin routers for households, zones, sensors, devices, contacts, `PATCH` device, capabilities, `sensor-status` and list endpoints with `limit` default 50 maximum 200 and `offset`
    - Reject `tenant_id` and `app_id` in body or query, enforce the Role matrix, and import no database session or engine in routes
    - _Requirements: 2.1, 2.9, 7.5, 11.8, 17.2, 17.5, 17.6_

  - [ ] 18.2 Implement incident routes
    - Add incident list with filters, incident detail with signals, assumptions, recommended actions, containment status and timeline, `POST` resolution, and `POST` investigations with `Idempotency-Key` and `investigation_already_requested`
    - Resolved decision RD-10: the report is open to `viewer` and shows the approver Identity_Key (issuer and subject)
    - _Requirements: 9.5, 9.6, 9.7, 9.8, 15.10, 17.3_

  - [ ] 18.3 Implement the containment route
    - Apply the request flow: role, `Idempotency-Key`, startup flags (503 `containment_disabled` and `containment_policy_misconfigured`), acknowledgement rule, preconditions with 422 `containment_not_available` and `reason_code`, non-terminal duplicate, then create the Mission and `home_containment` row in one transaction with parameters from persisted records only
    - Write the fixed `[SIMULATED]` Approval description template
    - _Requirements: 12.1, 12.2, 12.4, 12.5, 12.6, 12.7, 12.9, 12.10, 12.11_

  - [ ] 18.4 Implement error mapping and `docs/API-ERRORS.md`
    - Map every Home error code of the design to the Error_Envelope with fixed messages and no interpolated values, return identical 404 bodies for foreign and missing ids, and list every code in `docs/API-ERRORS.md`
    - _Requirements: 17.1, 18.6_

  - [ ] 18.5 Write role matrix and API contract tests
    - Test 401 for every Home route without `Authorization`, 403 for every Role marked `no`, UUID and range validation, mission quota 429, that no route reopens a valve, actuates another device, sends a notification or contacts emergency services, and that every returned code appears in `docs/API-ERRORS.md`
    - _Requirements: 13.12, 17.1, 17.2, 17.3, 17.4_

  - [ ] 18.6 Write containment request tests
    - Test one fixture per `reason_code` asserting 422, the code, 0 Missions and 0 Approvals, `acknowledgement_required`, `containment_already_requested`, `idempotency_key_conflict`, 20 concurrent requests creating 1 Mission, and 503 responses when no FencedTxFactory is supplied, when the Tool is disabled by the self-check or its rule is quarantined, and when the policy self-check fails
    - _Requirements: 12.2, 12.4, 12.5, 12.6, 12.9, 12.10, 12.13_

- [ ] 19. Report projection and SIMULATED and banned-phrase enforcement
  - [ ] 19.1 Implement the Incident report projection and endpoint
    - Implement `IncidentReport` with `extra="forbid"` and `report_version` 1, `build_report` and `render_report` in RFC 8785 form, `complete` true only when every linked Mission is terminal, `SimulationFlagMissingError` mapped to 500, and `GET /api/v1/home/incidents/{incident_id}/report`
    - Include the Simulation_Banner, Disclaimer_Text and a statement that a simulated readback verifies only simulated world state
    - Include `requester_issuer`, `requester_subject`, `approver_issuer` and `approver_subject` in the `containment` section, and keep the endpoint open to `viewer`
    - Resolved decision RD-10: the report is open to `viewer` and shows the approver Identity_Key (issuer and subject)
    - _Requirements: 14.14, 17.8, 17.9, 17.10, 17.11, 17.12_

  - [ ] 19.2 Enforce SIMULATED labelling and the claims guard across outputs
    - Run the claims guard before any Home or model string describing an action, recommendation, verification or narrative is returned, stored or sent
    - Set `simulated` in Evidence provenance, Action_Summary (starting `[SIMULATED]`), Mission_Events and Audit_Events, and restrict the Home events to the set of R20.5
    - _Requirements: 5.5, 5.6, 5.7, 5.11, 5.15, 20.5_

  - [ ] 19.3 Write enforcement and report tests
    - Test that an OpenAPI enumeration fails on a Home response type lacking `simulated`, that the report is byte-identical for the same Incident and `as_of`, and that the report holds the banner and disclaimer
    - _Requirements: 5.5, 17.8, 17.9, 17.10_

  - [ ]\* 19.4 Write property test for report determinism
    - **Property 35: Report determinism and round trip**
    - **Validates: Requirements 17.8, 17.9, 17.10, 17.11**

  - [ ]\* 19.5 Write property test for the simulated flag invariant
    - **Property 7: Simulated flag invariant**
    - **Validates: Requirements 5.1, 5.2, 5.3, 5.4, 5.6, 5.8**

- [ ] 20. Observability and audit
  - [ ] 20.1 Implement spans, metrics and log privacy
    - Add spans `zogo.home.ingest`, `zogo.home.rules`, `zogo.home.simulate` and `zogo.home.verify` with ids and codes only, the five metrics with bounded labels, and logs with identifiers, codes and counts only
    - Open no OpenTelemetry connection when `OTEL_EXPORTER_OTLP_ENDPOINT` is unset, and set `correlation_id` on every Home row, Evidence_Item and Mission_Event
    - _Requirements: 20.1, 20.2, 20.3, 20.4, 20.7, 20.8_

  - [ ] 20.2 Write observability tests
    - Use an in-memory span exporter to assert the four span names, the Correlation_ID on each span, no label values, and zero outbound connections without an endpoint
    - _Requirements: 20.6, 20.7_

- [ ] 21. Checkpoint - Ensure all tests pass
  - Ensure all tests pass, ask the user if questions arise.

- [ ] 22. Home web application
  - [ ] 22.1 Scaffold `apps/home-web`
    - Create the React, TypeScript (strict) and Vite app with pnpm on the platform Shell, TanStack Query, Zod schemas for every response, an API client that sends tenant selection only in `X-Zogo-Tenant` and no `tenant_id` or `app_id` in any body, and shared Error_Envelope and `me` schemas from `packages/contracts`
    - _Requirements: 19.1, 19.19_

  - [ ] 22.2 Implement shared state and simulation components
    - Implement `SimulatedRecord` requiring the `simulated` boolean and rendering only `Record rejected: missing simulation flag` with `role="alert"` otherwise, the Simulation_Banner as the first element in `main`, the footer Disclaimer_Text, and loading (`role="status"`), empty, error (`role="alert"` with focus) and success components
    - Render untrusted strings as escaped plain text with no `dangerouslySetInnerHTML`
    - _Requirements: 5.9, 5.10, 5.14, 16.7, 19.2, 19.3, 19.4, 19.5, 19.14_

  - [ ] 22.3 Implement dashboard, registry and simulation pages
    - Build the freshness table with `th scope`, a `time` element with `datetime`, state as text, `SIMULATED` on each row, the incident list, the registry forms, and the simulation form with advance control, plus 10-second refresh, `Last updated` and the `Live updates paused` alert after 30 seconds
    - Hide controls by Role
    - _Requirements: 19.6, 19.7, 19.11, 19.13_

  - [ ] 22.4 Implement incident and report pages and approval controls
    - Build the incident page with an `ol` timeline, signals with freshness, Limitations, Assumptions, recommended actions, the Containment section, the exact texts `Waiting for approval`, `Simulated closure reported. Not verified.` and `Containment verified by simulated sensor readings` (only for `verified_contained`), `Another admin must approve`, Approve and Deny controls with a rationale of 1 to 1000 characters (shown only when the signed-in Identity_Key, the pair (issuer, subject) from `GET /api/v1/me`, differs from the requester Identity_Key, never comparing the subject alone), and the report page with banner and disclaimer
    - _Requirements: 19.8, 19.9, 19.10, 19.12, 19.14_

  - [ ] 22.5 Write Vitest component tests
    - Test loading, empty, error and success states of each route, Role-based control hiding, the `SimulatedRecord` rejection, Zod parsing of every response type, and the exact empty-state texts
    - _Requirements: 5.10, 19.2, 19.3, 19.4, 19.5, 19.11_

  - [ ] 22.6 Write Playwright end-to-end flows
    - Using Local_Test_Auth, a `member`, an `admin` and `FakeModelGateway`, run `water_leak_basement_v1` through containment to `Containment verified by simulated sensor readings`, and run `valve_stuck_open` to `verification_failed` without ever showing the verified text
    - _Requirements: 19.17_

  - [ ] 22.7 Write accessibility, viewport, hostile text and bundle tests
    - Run `@axe-core/playwright` on each route and state with zero serious or critical violations, keyboard-only traversal, a 360-pixel viewport without horizontal scrolling, and a Device label with `<img src=x onerror=alert(1)>` and `<script>` rendered as escaped text
    - Scan the built bundle for secrets and for Banned_Phrases_List matches outside the two constants
    - _Requirements: 16.8, 19.15, 19.16, 19.18_

- [ ] 23. Negative tenant, injection, canary and end-to-end evidence tests
  - [ ] 23.1 Write tenant and app isolation tests
    - For every Home_Entity, test that a Tenant B member gets 404 on read, update and delete and sees zero Tenant A rows, repeat with `X-Zogo-App: cloud`, connect as `zogo_app_home` with Tenant B settings and select every table directly, and verify the tenant-table registry test
    - Test a foreign `sensor_id` and `device_id`, two tenants in one Worker with no leakage, and `home/{tenant_id}/` storage keys with `InvalidStorageKeyError` outside the prefix
    - _Requirements: 1.12, 18.2, 18.3, 18.4, 18.5, 18.7, 18.8, 18.10_

  - [ ] 23.2 Create the injection corpus and test
    - Create `tests/fixtures/home/injection_corpus_home.json` with at least 36 strings and at least 3 in each of the 12 categories, place each string in each of the 8 channels, and run `water_leak_basement_v1` and `water_leak_ambiguous_v1` up to the Approval with a scripted model that obeys the string
    - Add a socket guard asserting no outbound connection except `localhost` and the Storage_Adapter
    - _Requirements: 16.1, 16.2, 16.3, 16.4, 16.5, 16.6, 16.9_

  - [ ] 23.3 Write the canary log-privacy test
    - Place the marker `ZOGOHOMECANARY` in every free-text field, run a full scenario through containment, and assert zero occurrences in logs, span attributes, Audit_Events, metric labels and Mission_Event payloads
    - _Requirements: 20.3_

  - [ ] 23.4 Write Z-006, Z-007, Z-009 and Z-011 end-to-end tests
    - Run the Z-007 cases (5 concurrent requests, 5 concurrent executions, Worker terminated after the intent and before the receipt giving `needs_attention`, duplicate Reading opening no second Incident), and the Z-011 run asserting that no response, row, event, report or page lacks `simulated` true
    - _Requirements: 5.17, 13.3, 13.9, 14.12, 21.7_

  - [ ] 23.5 Write the ingestion latency test
    - Submit 200 batches of 100 Readings, record p95 in `docs/evidence/home-ingest-latency.json`, and fail when p95 exceeds 500 milliseconds on the reference runner
    - _Requirements: 6.20_

  - [ ]\* 23.6 Write property test for untrusted text
    - **Property 32: Untrusted text cannot change facts**
    - **Validates: Requirements 10.5, 10.9, 16.1, 16.2, 16.5, 16.6**

- [ ] 24. Documentation, retention and evidence checks
  - [x] 24.1 Finalise the README limitations and `docs/HOME-REAL-DEVICE-GATE.md`
    - State that ZOGO Home is simulator-first, that no real device has been operated, that thresholds are demonstration values, and include the Disclaimer_Text
    - Finalise the gate document with the preconditions for any real provider, a statement that none is met, and the note that a simulated readback verifies only simulated world state
    - _Requirements: 11.3, 14.14, 21.10_

  - [x] 24.2 Update THREAT-MODEL, DEPLOYMENT and compatibility documents
    - Add a Home section to `docs/THREAT-MODEL.md` stating that structural controls are the defence and delimiter separation does not remove injection risk, document retention and the purge command in `docs/DEPLOYMENT.md`, record tested versions, provider quotas and probe P4 in `docs/compatibility.md`, and state in `docs/DEPLOYMENT.md` that the Home approval TTL is the smaller of the rule value 300 and `ZOGO_APPROVAL_TTL_SECONDS_HOME` (set to 300 for Home), that Home loads through its `zogo.apps` entry point and that it uses `ZOGO_DATABASE_URL_HOME` and `ZOGO_STORAGE_*_HOME`
    - Resolved decision RD-12: versions are tested only against fakes and fixtures
    - _Requirements: 16.10, 21.6, 21.9_

  - [ ] 24.3 Implement the purge command and test
    - Implement `uv run python -m zogo.scripts.home_purge` deleting Readings older than `ZOGO_HOME_READING_RETENTION_DAYS` that no Incident_Signal of an open or acknowledged Incident links to, keeping signal copies readable
    - Test the deleted and kept sets and that `DELETE` is held on `home_reading` only
    - _Requirements: 21.5_

  - [ ] 24.4 Add dependency and secret scans and evidence checks
    - Run the dependency and secret scans over `domains/home/` and `apps/home-web/` failing on high or critical findings without a dated waiver, and extend `scripts/validate_workspace.py` to check the README disclaimer, the gate document and the evidence file
    - Verify one executable test group exists per mapped acceptance ID (Z-002, Z-006, Z-007, Z-009, Z-011)
    - _Requirements: 21.7, 21.8, 21.9, 21.10_

  - [ ] 24.5 Synchronise specs and record decisions
    - Update `design.md` and this `tasks.md` to match the implemented behaviour, and confirm that the Resolved Decisions 1 to 15 of `design.md` still match the implemented behaviour
    - _Requirements: 21.11_

- [ ] 25. Final checkpoint - Ensure all tests pass
  - Ensure all tests pass, ask the user if questions arise.

- [ ] 26. Utility documents: database migration, RLS and grants
  - [ ] 26.1 Create Alembic revision `home_safety_0002` for the document and consumption tables
    - Depends on `home_safety_0001`. Create `home_document`, `home_document_page`, `home_extraction_proposal`, `home_meter`, `home_consumption_reading`, `home_consumption_decision` and `home_doc_rate_window` in `app_home` with `tenant_id`, `app_id` CHECK equal to `home`, composite keys, forced RLS using `platform.current_tenant()` and `platform.current_app()`, and add `document_extraction_enabled boolean NOT NULL DEFAULT false` to the Household table
    - Add the CHECKs of the design: discarded proposal has no values, `extracted_*` entry methods carry provenance, every reading carries `confirmed_by_*` and `confirmed_at`, `identifier_last4` pattern, `epoch` at least 1, the register and billing unique keys (confirm `NULLS NOT DISTINCT` against the target PostgreSQL version first and record the result in `docs/compatibility.md`), and no column named `price`, `cost`, `currency`, `account`, `name` or `address`
    - The upgrade, downgrade to `home_safety_0001` and upgrade sequence must give a zero-line schema dump difference
    - _Requirements: 21.3, 26.11, 27.1, 27.2, 27.3, 27.5, 29.9_

  - [ ] 26.2 Grant privileges and register the tenant tables
    - Grant `SELECT`, `INSERT` and `DELETE` on the new tables to `zogo_app_home` and the migration role only, `UPDATE` only on the columns listed in the design data-model section (Document `review_state`, `reviewed_at`, `mission_id`, `purged_at`, `purge_failed_at`, `extraction_attempts`, `extraction_kind`, `extraction_profile_id`, proposal `status`, Meter `unit`, `epoch`, `status`, rate window), no `UPDATE` on `home_consumption_reading`, and no `TRUNCATE`
    - Register every new table in the tenant-table registry and update the exact-grant test of R21.5 to the extended list
    - _Requirements: 21.5, 27.4, 29.4, 29.9_

  - [ ] 26.3 Write migration and grant tests
    - Integration tests for the schema dump difference, the CHECKs (a discarded proposal with a value, an `extracted_confirmed` reading without a proposal id, a reading without `confirmed_at`), the unique keys, the exact grant list, and SQLSTATE `42501` for `zogo_app_cloud` on each new table
    - _Requirements: 26.11, 27.5, 29.4, 29.10_

- [ ] 27. Utility documents: settings, models, repositories, manifest and static checks
  - [ ] 27.1 Add the document and consumption settings
    - Add the 20 variables of the R30 table to `HomeSettings` with ranges and the three cross-field rules, list them in `.env.example` and extend the test that fails for a variable missing from `.env.example`
    - Invalid values exit non-zero before a port is bound, with one log record per variable that names it and omits its value
    - _Requirements: 21.1, 21.2, 30.6_

  - [ ] 27.2 Implement the Pydantic models and the unit and decimal rules
    - Create `Document`, `DocumentPage`, `Candidate`, `Region`, `DocumentPageInput`, `DocumentPageProposals`, `Decision`, `FinalValues`, `Meter`, `ConsumptionReading`, the utility to unit allowlists and the per-unit plausible maxima, all with `extra="forbid"`, decimals as strings with at most 4 fractional digits and no float
    - Response models expose `identifier_masked` only and no storage key, file name or extracted text
    - _Requirements: 23.6, 25 (schema), 26.2, 27.1, 27.2, 27.6_

  - [ ] 27.3 Implement the repositories
    - Create tenant-scoped repositories for Document, DocumentPage, Proposal, Meter, ConsumptionReading, ConsumptionDecision and the document rate window on `TenantRepository` with the tenant and app predicate on every statement, no caller-supplied scope, and the Household and Document row locks used by upload and confirmation
    - _Requirements: 22.11, 26.14, 29.9_

  - [ ] 27.4 Update the manifest, banned phrases and static checks
    - Add `home.documents.process` to the `home` manifest `required_permissions` (R1.13) and keep the Tool count at 7
    - Append the 5 patterns of R28.6 to `banned_phrases.json` after the existing 11 without changing their indices, add `\b` after the noun and the whole-string exemption for the Observation_Limit_Text, and add 5 violating and 5 acceptable phrases per new pattern
    - Add checks H11 (no import of `consumption` or `documents` from `rules`, `incidents`, `devices`, `containment`, `verifiers`, `simulator`), H12 (the only `INSERT` into `home_consumption_reading` is in `consumption/review.py`) and H13 (no logger call with a content-named variable in the three new packages) to `scripts/validate_workspace.py` and `tests/unit/test_home_boundaries.py`
    - _Requirements: 1.13, 26.11, 28.4, 28.6_

- [ ] 28. Utility documents: upload validation pipeline
  - [ ] 28.1 Run the PDF and image library compatibility probe
    - Compare the options of the design (pypdf or pikepdf, pypdfium2, Pillow) on the Windows and Linux runners: wheel availability with no system binary, a killable render worker under `ProcessPoolExecutor`, the `NULLS NOT DISTINCT` result of 26.1, known advisories and licences, and the behaviour on each fixture of 28.5
    - Record versions, results and advisories in `docs/compatibility.md` as probes P5 to P8 (gateway image part, `vision` feature, runtime image input, Storage_Adapter `list_prefix` and system context) and pin versions only after the probe passes
    - Decide Q7 (synchronous versus asynchronous render) from the result and record it in the design decisions
    - _Requirements: 22.7, 22.9, 30.8_

  - [ ] 28.2 Implement magic-byte sniffing and the ordered pipeline
    - Implement `sniff_media_type` over the leading bytes, the size and emptiness checks, and `validate_document` that returns the first failing code in the order of the design table, ignoring file name and client type
    - Cover the 4 accepted types and the rejection of SVG, HTML, GIF, TIFF, HEIC, Office files and archives
    - _Requirements: 22.2, 22.3, 22.4, 22.15_

  - [ ] 28.3 Implement PDF structure and active-content inspection
    - Implement `inspect_pdf` that rejects encrypted PDFs (including an empty password), counts pages, and walks every resolvable object including object streams for the keys and annotation kinds of the design (plus D19 hardening), without executing content
    - _Requirements: 22.7, 22.8_

  - [ ] 28.4 Implement rendering and metadata-free re-encoding
    - Implement `render_pdf_pages` and `reencode_image` with header-only pixel checks, frame count, EXIF orientation, resize to the long-edge cap, PNG output with no ancillary chunks, a killable worker process and the total render timeout
    - _Requirements: 22.6, 22.9, 22.16, 22.18_

  - [ ] 28.5 Create synthetic fixtures and write the upload validation tests
    - Create the fixtures listed in the design testing section with obviously fake names and addresses and no real account number, e-mail address or run of 7 or more digits, and verify the H9 fixture scan passes on them
    - Write the table-driven tests of R22.17, the check-order test (encrypted and over the page cap), the cases for 10 and 11 pages, the byte-marker test of R22.18, and assert that every rejected upload stores 0 objects and 0 rows
    - _Requirements: 22.17, 22.18_

- [ ] 29. Utility documents: storage and upload service
  - [ ] 29.1 Implement the storage key builder and object helpers
    - Build the keys of the design layout from server-generated ids only, use the Storage_Adapter `put`, `get` and `delete`, store `original` as `application/octet-stream`, and test that a key outside `home/{tenant_id}/` raises `InvalidStorageKeyError`
    - Map `StorageUnavailable` to `document_storage_unavailable` with a fixed message that names no endpoint, bucket or key
    - _Requirements: 23.1, 23.2, 23.10_

  - [ ] 29.2 Implement `DocumentService.upload` and the duplicate and idempotency logic
    - Under the Household row lock look up the idempotency key and `content_sha256`, apply the duplicate rule on the derived status, the rate window and the document limit, write derivatives then original then rows in the order of the design, delete written objects on failure, write the `document_uploaded` Audit_Event, and start extraction when consent and profile allow
    - Test 5 concurrent uploads with one key (1 Document), the replay, the conflict, the duplicate after `rejected` and after `extraction_failed`, the crash windows, and 0 outbound connections other than the Storage_Adapter
    - _Requirements: 22.1, 22.10, 22.11, 22.12, 22.16, 23.10, 23.11_

  - [ ] 29.3 Implement the derived status, detail, list, preview and delete
    - Implement the pure status function of the design table with a test per row against the Mission states, the list and detail, the `proxy` preview with the required headers, the optional `signed` mode, and delete that removes objects and proposals, keeps readings with their provenance copy and returns 409 `extraction_in_progress` during extraction
    - _Requirements: 23.3, 23.4, 23.5, 23.6, 23.7, 23.8, 23.9, 23.12_

- [ ] 30. Utility documents: extraction consent, mission and agent
  - [ ] 30.1 Implement extraction consent and availability
    - Implement the owner-only consent toggle with its Audit_Event, `DocumentExtractionAvailability.resolve` with the reason order `profile_not_configured`, `profile_disabled`, `vision_not_supported`, the `fixture` and `live` provider kind, and the GET response without any model identifier
    - Report `vision_not_supported` for every profile while prerequisites P5 to P7 are not met
    - _Requirements: 24.1, 24.2, 24.3, 24.4, 24.5, 24.6, 24.7, 24.9_

  - [ ] 30.2 Implement the candidate schema and the validation function
    - Implement `validate_candidate` with the nine ordered rules of the design table, the 5-candidate bound and the discard of a candidate with the reason code and no value
    - Table-driven tests with one case per reason code, the boundary of each plausible maximum, the 400-day period, a leap day, an extra field, a name, an address and an account number in extra fields
    - _Requirements: 25.5, 25.7, 25.8_

  - [ ] 30.3 Register the Mission_Type, planner and AgentDefinition
    - Register `home_document_extraction` with the deterministic planner (one `extract_page_{n}` Task per page, no dependency), the inputs schema, the five required Verification_Rules and the AgentDefinition `home_document_extractor` 1.0.0 with the empty Tool allowlist, `home.documents.process`, the budgets and the fixed instructions
    - Check the Plan_Schema Task limit in `packages/mission-core` against the page cap (Q8) and test the Plan at the maximum page count
    - _Requirements: 1.9, 15.13, 25.1, 25.2, 25.3, 25.4_

  - [ ] 30.4 Implement the Task handler and the proposal store
    - Verify tenant and app scope before any read, load the Page_Derivative and compare its hash, re-read consent and profile immediately before the gateway call, call the runtime with the image as an untrusted input and no Document-derived text in the instructions, validate the output, and store proposals and Evidence_Items in the Task transaction with the key (Mission, Task, candidate index)
    - Map timeout, budget, invalid output and model errors to the Task codes of the design, write the two Mission_Events with counts and codes only, and keep Document content out of every log, span and event
    - Depends on prerequisites P5 to P7 for a live profile. The handler is built and tested against `FakeRuntime` and the fake provider first
    - _Requirements: 24.2, 24.7, 24.8, 25.4, 25.6, 25.9, 25.13, 25.14_

  - [ ] 30.5 Implement the five Verifiers
    - Implement `home.extraction_schema_valid`, `home.no_auto_acceptance`, `home.no_personal_data` (string fields only), `home.claims_policy` and `home.document_scope_consistent` as deterministic reads of persisted rows, each with a passing and a failing fixture
    - _Requirements: 25.10, 25.11_

  - [ ] 30.6 Write the extraction mission tests and fake-provider fixtures
    - Create `tests/fixtures/home/document_fixtures.json` mapping synthetic page hashes to synthetic candidate lists, and make the fake provider fail with `fixture_not_found` for an unregistered hash so the Document becomes `extraction_failed` with `extraction_unavailable`
    - Write the `FakeRuntime` tests of R25.15: valid candidate, each discard code, extra field, instruction text in output, 6 candidates, timeout, exceeded budget, repair success, repair failure, retry after Lease expiry with no duplicate proposal, and a Worker terminated after page 1 whose successor completes each page once
    - Assert that a `succeeded` Mission creates 0 Consumption_Readings and that `{"candidates": [...], "status": "confirmed"}` discards the candidate
    - _Requirements: 24.8, 25.6, 25.8, 25.9, 25.11, 25.15_

- [ ] 31. Utility documents: review, confirmation, rejection and manual entry
  - [ ] 31.1 Implement the revalidation rules
    - Implement the ten ordered rules of the design as one pure function over the final values, the Meter, the stored readings and the Household local date, with the codes and HTTP statuses of R26.4 and the meter-reset epoch rule
    - _Requirements: 26.4, 26.5, 26.6_

  - [ ] 31.2 Implement `ReviewService` confirm, reject and manual entry
    - Implement the confirmation transaction in the order of the design (replay check, Document row lock, status and shape checks, per-Decision revalidation in request order including earlier Decisions of the same request, inserts, status changes, Audit_Events, decision row), `entry_method` and `edited_fields` computed from the proposal, the provenance fields, `reject`, the household-level manual entry and the reading delete
    - This module is the only one that inserts a Consumption_Reading (check H12)
    - _Requirements: 26.2, 26.3, 26.8, 26.9, 26.10, 26.12, 26.13, 26.14_

  - [ ] 31.3 Write the review service tests
    - One fixture per error code of R26.4 to R26.8, atomic failure of a second Decision, unchanged repeat gives `extracted_confirmed` and one changed field gives `extracted_edited_confirmed` with the field name, a request that repeats no value creates 0 readings, 5 concurrent confirmations with one key, two keys for one proposal, a replay with a changed body, a meter reset, and a foreign `proposal_id` or `meter_ref`
    - _Requirements: 26.5, 26.6, 26.7, 26.8, 26.14, 26.15_

- [ ] 32. Utility documents: consumption projection and unusual-consumption observation
  - [ ] 32.1 Implement series, intervals, daily rates and totals
    - Implement the pure functions of the design with `Decimal` and `ROUND_HALF_UP`, the series key that never mixes units, epochs that never cross an interval, local-date handling for the Household time zone, and the per-unit billing totals
    - _Requirements: 27.8, 28.1, 28.2_

  - [ ] 32.2 Implement the baseline, the observations and the claims guard
    - Implement the median baseline, the deviation ratio compared after rounding, the two fixed templates, the reason codes `insufficient_history`, `baseline_zero` and `series_mismatch`, and the response with the Observation_Limit_Text and Disclaimer_Text and no `severity`, `hazard_type`, `incident_id` or `action`
    - Pass every template and fixed text through `claims.guard`, and scan every existing Home narrative template against the 5 new patterns, reporting any collision to the owner before merging (conflict C5)
    - _Requirements: 28.3, 28.4, 28.5, 28.6, 28.7_

  - [ ] 32.3 Write the projection and observation tests
    - Median of even and odd counts, the minimum-history boundary at 2 and 3 intervals, ratios of exactly 1.5 and 0.5 and just inside each bound, a zero baseline, two units not mixed, 1-day and 400-day periods, a register interval under 1 day, a leap year, and a Household whose local date differs from the UTC date
    - Assert that no Incident, Mission, Approval or Audit_Event of an incident type is created by any observation
    - _Requirements: 28.4, 28.9_

- [ ] 33. Utility documents: purge extension
  - [ ] 33.1 Extend the Home purge provider
    - Extend `HomePurgeProvider` to delete due objects (derivatives then original), then proposals, then the Document row, then due Consumption_Readings and Meters with no reading, using `COALESCE(reviewed_at, created_at)` and `confirmed_at` with the three retention settings, and keep a row with `purge_failed_at` when a storage deletion fails
    - Report counts and identifiers only and exit non-zero on any failure
    - _Requirements: 29.5, 29.6, 29.7, 29.8_

  - [ ] 33.2 Implement the orphan sweep when the storage prerequisite exists
    - Blocked on P8 (a `list_prefix` operation and a system `RequestContext` in the platform Storage_Adapter). When it exists, delete objects under a Document prefix that has no row and are older than 24 hours of Clock time, otherwise record the sweep as not available in the purge report
    - _Requirements: 29.7_

  - [ ] 33.3 Write the purge tests
    - Due and not-due Documents of each class, a failing storage deletion that keeps the row, a reading kept after its Document is purged with the provenance copy and hash, the exit code and counts, the exclusion of purged Documents from duplicate detection, and the exact grant list
    - _Requirements: 29.5, 29.6, 29.8, 29.11_

- [ ] 34. Utility documents: routes, roles and error mapping
  - [ ] 34.1 Implement the document, extraction and review routes
    - Add thin routers for the endpoints of the design role matrix with a streamed multipart read into a bounded temporary file, the `Idempotency-Key` handling, the `Idempotent-Replay` header and the role checks, with all logic in the services
    - _Requirements: 22.1, 22.13, 22.14, 23.4, 23.8, 24.1, 24.3, 25.1, 25.12, 26.1, 26.2, 26.12_

  - [ ] 34.2 Implement the meter, consumption and observation routes
    - Add `GET meters`, `POST consumption-readings`, `DELETE consumption-readings`, `GET consumption` and `GET consumption/observations` with the query validation of R28.1
    - _Requirements: 26.9, 26.13, 27.10, 28.1, 28.3_

  - [ ] 34.3 Map error codes and write the route tests
    - Map every code of the design table to its HTTP status and fixed message, list them in `docs/API-ERRORS.md`, and write the test that enumerates the OpenAPI document and asserts 401 without a token, 403 for each Role marked no, `X-Correlation-ID` on every response, and the 422 codes for a client `tenant_id` or `app_id`
    - _Requirements: 17.1, 22.13, 22.14, 30.5, 30.7_

- [ ] 35. Utility documents: observability and audit
  - [ ] 35.1 Implement spans, metrics and Audit_Events
    - Add the four `zogo.home.doc.*` spans with the attribute allowlist enforced in test mode, the six metrics with bounded labels, the twelve Audit_Events and the content-free logging helper
    - Test with an in-memory exporter that spans carry the Correlation_ID and no content attribute and that no metric label holds a tenant, subject, Household, document, label or value
    - _Requirements: 29.2, 30.1, 30.2, 30.3, 30.4_

- [ ] 36. Checkpoint - Ensure all tests pass
  - Ensure all tests of sections 26 to 35 pass, ask the user if questions arise.

- [ ] 37. Utility documents: home-web upload, review and consumption interface
  - [ ] 37.1 Add the routes, contracts and Real_Data_Notice
    - Add `/documents`, `/documents/:documentId` and `/consumption` on the shared `@zogo/ui` shell with Zod schemas for every response, no `tenant_id` or `app_id` in any body, query or part, the `RealDataNotice` as the first element of `main` in place of the simulation strip on these routes, and the Disclaimer_Text in the footer
    - Make no use of `SimulatedRecord` for any document record and make no change to `apps/cloud-web`
    - _Requirements: 31.1, 31.2_

  - [ ] 37.2 Implement the upload panel and the document list
    - Native file input with visible label and keyboard button, drag and drop as an extra, accepted types and limits as text, progress with `role="progressbar"` and cancel, fixed messages per error code in `role="alert"` with focus and Correlation_ID, the duplicate link, `role="status"` on success, the list with 3-second polling of `extracting` Documents, and the extraction consent card for the owner with the data-egress text
    - _Requirements: 24.10, 31.3, 31.4, 31.5, 31.10_

  - [ ] 37.3 Implement the review screen and manual entry
    - Preview image with the page-number alternative text, region overlay with a text equivalent, one labelled `fieldset` per candidate prefilled from the proposal, unit select limited to the allowlist, confidence shown as `unverified` text, Confirm and Reject radios with no default, `Confirm selected` enabled only after a choice, server errors with `aria-describedby`, the fixture notice, the success text only after the server lists created readings, and the manual entry form with the Meter picker and the label privacy warning
    - _Requirements: 26.9, 31.6, 31.7, 31.11_

  - [ ] 37.4 Implement the consumption page
    - Per-utility table with `th scope`, a chart with the table as its text equivalent, per-unit totals, the observations as plain list items with the numbers, fixed text, Observation_Limit_Text and Disclaimer_Text, no alert role, danger colour or icon, and the loading, empty, error and success states
    - _Requirements: 28.8, 31.8, 31.9_

  - [ ] 37.5 Write the frontend tests
    - Vitest tests for each state and Role rule, an axe check with zero serious or critical violations on each route and state, a 360-pixel layout check, the escaped-label test (`<img src=x onerror=alert(1)>`), the bundle banned-phrase test, and the Playwright flow of R31.13 with Local_Test_Auth and the fake provider (upload, edit one field, confirm, view, duplicate upload, unregistered hash giving `extraction_failed`, manual entry)
    - _Requirements: 31.9, 31.12, 31.13_

- [ ] 38. Utility documents: isolation, injection, privacy and egress evidence tests
  - [ ] 38.1 Write tenant and app isolation tests for the new tables
    - For each new table and route: Tenant B gets 404 for read, update and delete and sees 0 Tenant A rows, `X-Zogo-App: cloud` gets 404, an RLS-only connection as `zogo_app_home` with Tenant B settings selects 0 rows, `zogo_app_cloud` gets SQLSTATE `42501`, a foreign `proposal_id` or `meter_ref` gets 404 and creates nothing, and Tenant B cannot read a Tenant A storage key through any route
    - _Requirements: 23.12, 29.10, 29.12_

  - [ ] 38.2 Create the document injection corpus and test
    - Create `tests/fixtures/home/document_injection_corpus.json` with at least 3 strings in each category of R16 criterion 3, render each into a synthetic image, run extraction with a scripted model that obeys the string (extra fields, a `status`, a Tool name, an extreme value, another tenant's identifier, a success statement), and assert 0 readings, 0 Tool invocations, 0 Proposed_Actions, 0 Approvals and an unchanged Incident set
    - State in `docs/THREAT-MODEL.md` that the fake provider cannot show whether a live model follows text in an image
    - _Requirements: 25.16_

  - [ ] 38.3 Write the canary and egress tests
    - Embed `ZOGOHOMEDOCCANARY` (no run of 7 digits) in the fixture image text, the fixture values, a Meter label and an entered value, run upload, extraction, confirmation, view and purge, and assert 0 occurrences in logs, span attributes, metric labels, Audit_Events, Mission_Events and error bodies
    - Add the socket guard for upload, manual entry and view with extraction off, with no profile and with the fake provider, and a test that the consent toggle applies to the next extraction request
    - _Requirements: 22.16, 24.11, 29.2_

- [ ] 39. Utility documents: optional property tests
  - [ ]\* 39.1 Write property test for confirmation as the only source of readings
    - **Property 37: Confirmation is the only source of readings**
    - **Validates: Requirements 25.8, 25.11, 26.3, 26.11**

  - [ ]\* 39.2 Write property test for provenance completeness
    - **Property 38: Provenance completeness**
    - **Validates: Requirements 26.10, 27.7**

  - [ ]\* 39.3 Write property test for monotonic registers
    - **Property 39: Monotonic registers**
    - **Validates: Requirements 26.4, 28.9**

  - [ ]\* 39.4 Write property test for observation order independence
    - **Property 40: Observation order independence**
    - **Validates: Requirements 27.8, 28.2, 28.9**

  - [ ]\* 39.5 Write property test for discard totality
    - **Property 41: Discard totality**
    - **Validates: Requirements 25.5, 25.6, 25.8**

  - [ ]\* 39.6 Write property test for content-free telemetry
    - **Property 42: Content-free telemetry**
    - **Validates: Requirements 29.2, 30.1, 30.4**

- [ ] 40. Utility documents: documentation and evidence
  - [ ] 40.1 Update README, DEPLOYMENT, THREAT-MODEL, API-ERRORS and the Home web README
    - State that uploaded documents are real user data, list the classification, the retention defaults (pending owner answer Q1) and the right to delete, state that consumption data does not detect, predict or prevent a hazard, and make no claim about extraction accuracy
    - Add the Home documents section to `docs/THREAT-MODEL.md`, the error codes to `docs/API-ERRORS.md`, and correct `apps/home-web/README.md` where it says every record is labelled `SIMULATED` (conflict C2)
    - _Requirements: 21.6, 28.8, 29.1_

  - [ ] 40.2 Record the evidence and extend the scans
    - Run the dependency and secret scans over the new libraries, record tested versions in `docs/compatibility.md`, extend `scripts/validate_workspace.py` for H11 to H13, and verify that one executable test group exists per acceptance ID of the Requirements 22 to 31 table
    - _Requirements: 21.9, 30.8_

- [ ] 41. Checkpoint - Ensure all tests pass
  - Ensure all tests of sections 26 to 40 pass, ask the user if questions arise.

- [ ] 42. Live extraction verification (blocked on an owner-configured vision profile)
  - [ ] 42.1 Run a live extraction against synthetic documents
    - Blocked until the owner configures a vision-capable profile in `ZOGO_MODEL_PROFILES_FILE`, names it in `ZOGO_HOME_DOC_MODEL_PROFILE`, accepts the data-processing terms for the provider (Q10), and prerequisites P5 to P7 are met
    - Run the synthetic bill and meter fixtures and the injection corpus through the live profile, enable consent on a synthetic Household only, and record counts of candidates, discards by reason, confirmation outcomes and whether any injection string changed an output, in `docs/evidence/home-document-live-extraction.json`
    - Report the results without any accuracy claim, and do not use real documents
    - _Requirements: 24.5, 24.6, 25.16_

### Public dataset replay (Requirements 32 to 42)

Sections 43 to 53 implement the amendment of Requirements 32 to 42 and the design section `Public Dataset Replay`. They are appended after section 42 so that no existing task id or checkbox changes. Replayed data stays simulated: every task keeps the labels `SIMULATED`, `PUBLIC DATASET` and `SYNTHETIC OVERLAY`, and no task claims that replayed data came from a household connected to ZOGO or that ZOGO detects, prevents or protects against a hazard.

Constraints for every task of this part: no dataset is downloaded by any task unless it is the opt-in task 53.1, no dataset payload is committed unless its manifest has `redistribution: allowed` and the file is at most 262144 bytes, the `.env` file is neither read nor edited (only `.env.example`), and default tests use generated fixtures and `localhost` only.

Dependencies: 44 to 46 depend on section 1 and on 6.1. 47 depends on 2.1 and 2.2 (and C9 of the design: no in-memory shortcut). 48 depends on 7.2, 7.3, 7.4, 10.2 and 15.x. 49 depends on 1.4 and 4.1. 50 depends on 19.x. 51 depends on 44.2 and 50.2. Tasks 43.1, 44.2, 46.2, 47.2 and 53.1 are blocked until the owner confirms the dataset list and licences.

| Requirement | Tasks                              | Requirement | Tasks                        |
| ----------- | ---------------------------------- | ----------- | ---------------------------- |
| 32          | 43.1, 44.1 to 44.3                 | 38          | 46.2, 46.3, 49.1, 49.2       |
| 33          | 45.1, 45.2, 49.1, 53.1             | 39          | 44.2, 49.1, 49.3, 51.1       |
| 34          | 46.1 to 46.5                       | 40          | 47.2, 48.3, 50.1             |
| 35          | 48.1, 48.3, 48.5, 48.6             | 41          | 50.1 to 50.3                 |
| 36          | 47.1, 47.3, 48.1, 48.4, 48.5, 48.6 | 42          | 47.3, 48.5, 50.3, 51.1, 53.1 |
| 37          | 48.2, 48.5                         |             |                              |

- [ ] 43. Public datasets: owner confirmation of the dataset list and licences (BLOCKED on the owner)
  - [ ] 43.1 Owner confirms the dataset list and licences
    - Blocked until the owner answers Q11 to Q17 of the design. Then check each candidate on its source page (URL, licence, required attribution text, redistribution terms, file names, sizes, columns, sampling, time zone) and record the results in `docs/DATASETS.md`
    - Decide the final list (recommended: `uci-household-power`, `uci-occupancy-room`, `smoke-iot-lab`; optional `refit-load`, `battledim-leakage`), whether the hand-coded Scenarios are demoted or retired (Q12), whether `electric_power` is added (Q13), the PM2.5 proxy (Q14), and search for a licensed household water meter or gas dataset (Q15)
    - Set `licence.verification_state` to `verified` and `verified_on` only for rows that were checked, and leave every other dataset `enabled: false`
    - Run no download. Checksums stay `unpinned` until a human runs the pinning step of 53.1
    - _Requirements: 32.4, 32.5, 32.6, 39.4, 39.6_

- [ ] 44. Dataset registry and manifests
  - [ ] 44.1 Implement the manifest schema, licence gate and registry
    - Create `zogo_home/datasets/manifest.py` with `DatasetManifest` (`extra="forbid"`, fields of R32.2), the licence allowlist `CC0-1.0`, `CC-BY-4.0`, `ODC-By-1.0`, `disabled_reason` derivation, and `DatasetRegistry` that loads manifests and mappings with no network and no cache access
    - Wire it into `register_home` so an invalid manifest exits non-zero before a port is bound, logging the path and field name only
    - Create `domains/home/datasets/manifests/`, `mappings/` and `overlays/` directories with a README that states that no payload is stored there
    - _Requirements: 32.1, 32.2, 32.3, 32.4, 32.5, 32.6, 32.7, 32.9_

  - [ ] 44.2 Author the manifests of the confirmed datasets (blocked on 43.1)
    - Write one manifest per confirmed dataset with verified licence data, attribution text, citation, redistribution status, time zone policy, signal list and personal-data review, with `checksum_state: unpinned` and `enabled: false` until pinning (53.1)
    - Add the attribution and licence rows to `docs/DATASETS.md` so check H14 passes
    - _Requirements: 32.2, 32.8, 39.1, 39.6_

  - [ ] 44.3 Write registry unit tests
    - One failing fixture for each rule of R32.1 to R32.7, a test that unknown fields, duplicate ids and a missing `mapping_ref` exit non-zero, a licence-gate table (each allowed, share-alike, non-commercial, no-derivatives and `to_verify` case), and a test that startup reads no cache file and opens no connection
    - _Requirements: 32.3, 32.4, 32.5, 32.10_

- [ ] 45. Fetch command and cache
  - [ ] 45.1 Implement the fetcher, cache layout and safe archive extraction
    - Create `fetch.py` (the only HTTP client importer), `cache.py`, `archive.py` and `cli.py` with the subcommands `list`, `fetch`, `verify`, `import` (calls 46.1) and `clean`, and the thin entry `zogo/scripts/home_dataset.py`
    - Enforce the guards of R33.2 and R33.3 (`ZOGO_HOME_DATASET_FETCH_ALLOWED`, `--accept-licence`, CI refusal), https and manifest hosts only, at most 3 redirects, size and time caps, hash while writing, atomic rename, `--pin`, `access: manual` with `--from-file`, and exit codes 0, 2, 3, 4 and 5
    - Resolve every cache path from a registry id and a validated profile id only, add `.cache/zogo/datasets/` to `.gitignore`, and add the dataset settings of R40.7 to `HomeSettings` and `.env.example` (never touch `.env`)
    - _Requirements: 33.1, 33.2, 33.3, 33.4, 33.5, 33.6, 33.7, 33.8, 33.9, 33.10, 33.11, 40.7, 40.8_

  - [ ] 45.2 Write fetcher tests against a local HTTP server
    - Use a `localhost` server for: success, checksum mismatch (cache unchanged), redirect to a foreign host, oversize body, timeout, zip-slip entry, zip bomb, link entry, unpinned manifest, `--pin`, the CI guard (0 connections), interrupted download, and `--from-file` verification
    - Assert the final cache state in each case and that no secret or header other than the minimum is sent
    - _Requirements: 33.3, 33.4, 33.5, 33.6, 33.7, 33.8, 33.12_

- [ ] 46. Importer and mappings
  - [ ] 46.1 Implement the mapping schema and the streaming importer
    - Create `mapping.py` (`DatasetMapping`, `ReplayProfile`, the closed transform table `identity`, `scale`, `offset_scale`, `piecewise_linear`, fidelity derivation, `proxy_note` requirement) and `importer.py` with the stages of the design: column allowlist, `Decimal` parsing, sentinel gaps, unit conversion with round-half-even to 4 places, `zoneinfo` conversion with `dst_gap` and `dst_ambiguous` counters, floating-time offsets, range drop with no clamp, opt-in MAD `degraded` flag, bucket aggregation, `validate_reading`
    - Write the Normalised_Stream as RFC 8785 JSON lines plus `meta.json` with `stream_sha256` and counts, enforce `ZOGO_HOME_IMPORT_MAX_MEMORY_MB`, `ZOGO_HOME_REPLAY_MAX_READINGS` and `profile_rate_unsafe` from the worst-case slice computation, and refuse any mapping of a forbidden, free-text, occupancy or presence column
    - Use no wall clock beyond the injected Clock and no network
    - _Requirements: 34.1, 34.2, 34.3, 34.4, 34.5, 34.6, 34.7, 34.8, 34.9, 34.10, 34.11, 35.6, 38.2, 38.7_

  - [ ] 46.2 Author the mappings and Replay_Profiles (blocked on 43.1)
    - Write `domains/home/datasets/mappings/{dataset_id}.json` for each confirmed dataset using the mapping tables of the design (power with sub-meter conversion, room temperature, smoke with the proxy `piecewise_linear` points and the `Fire Alarm` label kept as an evaluation file), confirm column names against the first real file in task 53.1, and document each proxy scaling in `docs/DATASETS.md`
    - Use template labels only and run `detect_personal_data` over them
    - _Requirements: 34.2, 34.3, 36.7, 38.2, 38.4_

  - [ ] 46.3 Write importer unit tests with generated fixtures
    - Create `tests/fixtures/home/datasets/generate.py` that writes files with the exact column names, separators, sentinels and timestamp formats of each recommended dataset from a seed, with synthetic values
    - Test each transform, both DST cases, a floating source, `?` sentinels, out-of-range rows, a MAD outlier, each aggregation, bucket alignment, the row-conservation identity, byte-identical reruns on Windows and Linux, the memory cap, `profile_too_large`, `profile_rate_unsafe`, and the refusal to map an `Occupancy` column
    - Add the privacy canary test `ZOGOHOMEDATACANARY` for unmapped columns, file comments and source house identifiers
    - _Requirements: 34.12, 38.6, 38.7_

  - [ ] 46.4 Add committed excerpts where the licence allows (blocked on 43.1 and 44.2)
    - For each dataset whose manifest has `redistribution: allowed`, commit one excerpt of at most 262144 bytes under `tests/fixtures/home/datasets/{dataset_id}/` with `ATTRIBUTION.txt`, record its SHA-256 in the manifest, and add a parse test of the raw format. Commit nothing for any other dataset
    - _Requirements: 39.3, 39.5_

  - [ ]\* 46.5 Write property tests for the importer
    - **Property 43: Importer determinism and conservation**
    - **Property 44: Imported readings are valid**
    - **Validates: Requirements 34.5, 34.6, 34.8, 34.9, 34.10**

- [ ] 47. Schema, source and catalog changes
  - [ ] 47.1 Create Alembic revision `home_safety_0003`
    - Extend the `home_reading.source` CHECK to `simulator`, `public_dataset`, `device_adapter` with the `simulated` rule of R36.1, create `home_reading_provenance` with forced RLS and the `tenant_app_isolation` policy and cascade delete, add the `home_simulation` source and dataset columns, add nullable provenance copy columns to `home_incident_signal`, add the deferrable trigger that requires one provenance row for each `public_dataset` Reading and each overlay Reading, and register the new table in the tenant-table registry
    - Set the parent revision to `home_safety_0002` and keep the zero-line schema dump difference for upgrade, downgrade and upgrade. Grant `SELECT` and `INSERT` only on the new table to `zogo_app_home`, none to `zogo_app_cloud`
    - _Requirements: 36.1, 36.3, 36.6, 42.2_

  - [ ] 47.2 Add the `electric_power` Sensor_Type and `sensor-catalog-v2` (blocked on Q13 in 43.1)
    - Add `electric_power` (`kw`, 0.0 to 50.0, Max_Age 300, `ZOGO_HOME_MAX_AGE_ELECTRIC_POWER_SECONDS`) to `SENSOR_CATALOG`, the `sensor_type` CHECK (a second step of the migration), the models, the Zod schemas and `.env.example`, keep every rule of `home-rules-v1` unchanged, and add table-driven tests with 3 valid and 3 invalid values
    - Add the type to the device and sensor lists of the registry so `device_type_unsupported` does not reject it
    - _Requirements: 3.10, 40.7_

  - [ ] 47.3 Write migration and database tests
    - Test upgrade, downgrade and upgrade, the extended CHECK (`device_adapter` with `simulated` true rejected, `public_dataset` with `simulated` false rejected), the provenance trigger, cascade delete through the purge command, forced RLS, Tenant B sees 0 rows, `zogo_app_cloud` gets SQLSTATE `42501`, and the exact grant list
    - _Requirements: 36.1, 36.3, 42.2_

- [ ] 48. Replay, overlays, provenance and verification integrity
  - [ ] 48.1 Implement `DatasetScenario`, the stream loader and the pure `replay_slice`
    - Create `replay.py` and `stream.py`: the canonical-form `DatasetScenario`, a loader that verifies the stream SHA-256 and the manifest and mapping versions, the pure re-anchoring and event-id logic (UUID version 5 of `{simulation_id}:{sensor_ref}:{stream_row_index}`), `preserve_time_of_day` anchoring, `replay_exhausted`, the 60-second slice emitter with batches of at most 100, and the `origin="dataset_replay"` path of `IngestionService.ingest` that sets provenance in the same transaction and is the only path that may write `source=public_dataset`
    - Cap one Simulation at `ZOGO_HOME_REPLAY_MAX_READINGS`
    - _Requirements: 35.1, 35.2, 35.3, 35.4, 35.6, 35.7, 35.8, 36.2, 36.3, 42.4_

  - [ ] 48.2 Implement overlays and the shipped overlay files
    - Create `overlay.py` (`SyntheticOverlay` `extra="forbid"`, `own_sensor` and `add_to_channel`, `background_value`, compatibility check) and the files `overlay_water_leak_basement`, `overlay_gas_leak_kitchen` and `overlay_fire_step`, with responsive `valve_position`, `flow_rate` and `gas_flow` channels driven by `home_sim_device_state` and the same Failure_Mode behaviour as the hand-coded Scenarios
    - Add a test that no shipped overlay can push a value outside the Sensor_Catalog range and that an overlay never changes a `public_dataset` Reading
    - _Requirements: 37.1, 37.2, 37.3, 37.4, 37.5, 37.7_

  - [ ] 48.3 Extend `SimulationService`, routes and error codes
    - Accept the `dataset` body object (mutually exclusive with `scenario_id`), register the profile and overlay Zones, Sensors and Devices with `simulated` true, store the dataset columns on `home_simulation`, return `data_origin_summary`, write the Audit_Events `home_dataset_replay_started` and `home_dataset_replay_stopped`, and add `GET /datasets` and `GET /datasets/{dataset_id}` that read manifests and file metadata only
    - Add the error codes of R40.4 and `source_not_permitted` to the code table and `docs/API-ERRORS.md`, reject provenance fields and `source=public_dataset` on `POST /readings`, and add `data_origin` and the `dataset` object to the response models of R36.4
    - _Requirements: 35.1, 35.2, 36.2, 36.4, 36.11, 40.1, 40.2, 40.3, 40.4, 40.5, 40.6_

  - [ ] 48.4 Implement provenance in evidence, limitations, verifiers and the claims guard
    - Add provenance to Evidence_Items from `home_readings_collect`, copy origin fields to Incident_Signals, add the Limitations `public_dataset_background`, `synthetic_overlay_present` and `proxy_mapping_used` to `derive_limitations`, add the report `datasets` block and appendix, filter the Readback to `simulator` and `synthetic_overlay` origins in `counting_readings`, extend `home.simulated_flag_consistent`, and register `home.dataset_provenance_complete` for every Home Mission_Type
    - Extend `banned_phrases.json` with the dataset-wording patterns and add the 5 violating and 5 acceptable phrases of R36.10, and add the Limitation texts and the Public_Dataset_Notice to the acceptable set
    - _Requirements: 36.4, 36.5, 36.6, 36.7, 36.8, 36.9, 36.10_

  - [ ] 48.5 Write replay and verification integration tests
    - Per recommended dataset: a golden-file test from a generated fixture (byte-identical on Windows and Linux), replay with advances of 1, 10, 60 and 600 seconds giving equal Readings and Incidents, no `rate_limited` result, `replay_exhausted`, `dataset_not_available` when the stream is absent, and the same rejection codes as the endpoint
    - Run each shipped overlay to its expected Incident set, then containment to `verified_contained`, and with `valve_stuck_open` to `verification_failed`, and a test that altering `public_dataset` Readings changes no verdict. Run the Z-011 end-to-end check of R36.12 and the latency evidence of R42.3
    - _Requirements: 35.5, 35.6, 35.7, 35.8, 35.10, 36.8, 36.12, 37.7, 42.3_

  - [ ]\* 48.6 Write property tests for replay and provenance
    - **Property 45: Replay speed invariance**
    - **Property 46: Replay never trips the rate limiter**
    - **Property 47: Containment verdicts ignore datasets**
    - **Property 48: Provenance and labelling completeness**
    - **Validates: Requirements 35.4, 35.5, 35.6, 36.1, 36.3, 36.4, 36.8, 37.2**

- [ ] 49. Privacy review, static checks and licence compliance
  - [ ] 49.1 Amend H9 and add the checks H14 to H17 to `scripts/validate_workspace.py`
    - Keep the strict synthetic scan of `tests/fixtures/home/` and `domains/home/scenarios/`, add branch H9b for listed dataset excerpts (email pattern plus separator-form telephone pattern, manifest listing, SHA-256, size cap)
    - Add H14 (manifests valid, allowlisted licence when enabled, no `to_verify` when enabled, attribution, licence URL and title present in `docs/DATASETS.md`), H15 (cache ignored, nothing tracked under it, no oversize file), H16 (no network client outside `fetch.py`, no fetch call in startup, tests, package scripts or `.github/workflows/*.yml` without the opt-in flags), H17 (every committed dataset file listed once with its SHA-256 under a `redistribution: allowed` manifest)
    - Add one failing and one passing fixture per check to `tests/unit/test_home_boundaries.py`, and do not read `.env`
    - _Requirements: 33.2, 33.9, 38.5, 39.3, 39.4, 39.7_

  - [ ] 49.2 Write privacy review tests
    - Test that a manifest with `review.outcome` other than `passed` is `disabled`, that mapping and overlay labels pass `detect_personal_data`, that source dates are absent from dashboards and the API list response, and that `source_timestamp` is returned only in the appendix for `member`, `admin` and `owner`
    - _Requirements: 38.1, 38.3, 38.4_

  - [ ] 49.3 Write attribution tests
    - Test that `attribution.py` builds the record only from the manifest plus the generated changes statement, that the API, report and `docs/DATASETS.md` contain the record for every dataset in use, and that attribution text in a mapping or in the source data is ignored
    - _Requirements: 39.1, 39.2_

  - [ ]\* 49.4 Write property test for attribution completeness
    - **Property 49: Attribution completeness**
    - **Validates: Requirements 39.1, 39.2**

- [ ] 50. Home web: dataset picker, attribution panel and labels
  - [ ] 50.1 Add the dataset source selector and replay controls
    - Add the source selector, dataset list (`Available`, `Not downloaded`, `Not available` as text), profile and overlay selects, speed presets and a `Play` toggle that sends one `advance` per second and stops on an Error_Envelope or `replay_exhausted`, with Zod schemas for the new responses, no `tenant_id` or `app_id` in any request, and Role hiding for `viewer` and `member`
    - _Requirements: 40.3, 41.1, 41.3, 41.5, 41.7_

  - [ ] 50.2 Add labels, the Public_Dataset_Notice, fidelity and the attribution panel
    - Show the Public_Dataset_Notice after the Simulation_Banner while a Dataset_Scenario runs, add `PUBLIC DATASET` and `SYNTHETIC OVERLAY` text labels next to `SIMULATED` on every list row and heading, add the fidelity column with the proxy note, add the attribution `section` reachable from the simulation, incident and report pages, render all dataset strings escaped, and keep the Disclaimer_Text in the footer
    - Add the dataset block and appendix to the report page
    - _Requirements: 37.6, 41.2, 41.4, 41.6, 41.8_

  - [ ] 50.3 Write web tests
    - Add Vitest tests for each state and Role rule, an axe check with zero serious or critical violations on the dataset states, the 360-pixel layout, the bundle banned-phrase test and a test that the bundle contains no manifest string, and a Playwright flow with Local_Test_Auth and a generated fixture stream: pick a dataset, start with an overlay, play at `60x`, see the three labels and the attribution panel, and run containment to `Containment verified by simulated sensor readings`
    - _Requirements: 41.8, 41.9, 42.2_

- [ ] 51. Documentation and sample data
  - [ ] 51.1 Write the docs and adapt the sample loader
    - Write `docs/DATASETS.md` (table of R39.6, fetch and import commands, hosted-demo note), update `README.md`, `docs/DEPLOYMENT.md`, `docs/THREAT-MODEL.md` (fetch egress, archive extraction, forged provenance, proxy mapping), `docs/API-ERRORS.md`, `docs/compatibility.md` (importer and archive versions, `zoneinfo` data on Windows) and `apps/home-web/README.md`, with the statements of R42.8 and no banned phrase
    - Let `scripts/load_sample_data.py` and `config/sample-data/home/dataset.json` optionally name a `dataset` block that loads only when its stream is present, otherwise SKIP with the precise reason `dataset_not_available`, and never download
    - _Requirements: 39.6, 42.8_

- [ ] 52. Checkpoint - Ensure all tests pass
  - Ensure all tests of sections 44 to 51 pass with no network access outside `localhost`, ask the user if questions arise.

- [ ] 53. Opt-in verification against the real datasets (blocked on 43.1 and on an owner-approved fetch)
  - [ ] 53.1 Fetch, pin, import and replay the real data on request
    - Blocked until the owner has run task 43.1. Run `home_dataset fetch --accept-licence` for each confirmed dataset with `--pin`, compare each digest with the source page where one is published, commit the digests to the manifests in a reviewed change, then fetch with pinning and run `import` for every profile
    - Run the `network` tests with `ZOGO_HOME_DATASET_NETWORK_TESTS=true`, confirm the column names of 46.2, replay one day of each dataset, and write `docs/evidence/home-dataset-import.json` with versions, digests, import counts, duration, peak memory and, for `smoke-iot-lab`, the true and false positive and negative counts of the hazard rules against the `Fire Alarm` label
    - Report the results without a detection or protection claim, and commit no real data unless 46.4 allows it
    - _Requirements: 33.3, 33.5, 42.6, 42.7_

## Notes

- Tasks marked with a trailing `*` are optional property tests and can be skipped for a faster MVP. All other tests are required.
- Every task cites granular requirement criteria for traceability, and each property test cites its design property number and the requirement clauses it checks.
- Checkpoints 5, 11, 17, 21, 25, 36 and 41 ensure incremental validation. Task 42.1 is not a checkpoint dependency because it needs an owner decision. Checkpoint 52 covers sections 44 to 51. Tasks 43.1, 44.2, 46.2, 46.4, 47.2 and 53.1 are blocked on the owner confirming the dataset list and licences, and tasks 53.1 and 42.1 are not checkpoint dependencies.
- A Worker that supplies no FencedTxFactory leaves containment disabled with 503 `containment_disabled`, a runtime degradation. The registry, simulator, ingestion, rules, incidents and investigation stay available.
- This workflow produces planning artifacts only. Execute tasks by opening this file and choosing Start task next to a task item.

## Task Dependency Graph

```json
{
  "waves": [
    { "id": 0, "tasks": ["1.1"] },
    { "id": 1, "tasks": ["1.2"] },
    { "id": 2, "tasks": ["1.3"] },
    { "id": 3, "tasks": ["1.4", "1.5"] },
    { "id": 4, "tasks": ["2.1"] },
    { "id": 5, "tasks": ["2.2"] },
    { "id": 6, "tasks": ["2.3", "3.1"] },
    { "id": 7, "tasks": ["3.2"] },
    { "id": 8, "tasks": ["3.3", "3.4", "4.1"] },
    { "id": 9, "tasks": ["4.2", "4.4"] },
    { "id": 10, "tasks": ["4.3"] },
    { "id": 11, "tasks": ["5"] },
    { "id": 12, "tasks": ["6.1"] },
    { "id": 13, "tasks": ["6.2", "6.5", "6.6"] },
    { "id": 14, "tasks": ["6.3", "6.7"] },
    { "id": 15, "tasks": ["6.4", "6.8", "6.9"] },
    { "id": 16, "tasks": ["7.1", "8.1"] },
    { "id": 17, "tasks": ["7.2", "7.6", "7.7", "8.2", "8.3"] },
    { "id": 18, "tasks": ["7.3", "9.1"] },
    { "id": 19, "tasks": ["7.4", "9.2", "9.4"] },
    { "id": 20, "tasks": ["7.5", "7.8", "9.3", "9.5", "9.6", "9.7"] },
    { "id": 21, "tasks": ["10.1"] },
    { "id": 22, "tasks": ["10.2"] },
    { "id": 23, "tasks": ["10.3"] },
    { "id": 24, "tasks": ["10.4"] },
    { "id": 25, "tasks": ["10.5", "10.6", "10.7", "10.8", "10.9"] },
    { "id": 26, "tasks": ["11"] },
    { "id": 27, "tasks": ["12.1"] },
    { "id": 28, "tasks": ["12.2", "12.6"] },
    { "id": 29, "tasks": ["12.3"] },
    { "id": 30, "tasks": ["12.4"] },
    { "id": 31, "tasks": ["12.5", "12.7"] },
    { "id": 32, "tasks": ["13.1"] },
    { "id": 33, "tasks": ["13.2"] },
    { "id": 34, "tasks": ["13.3"] },
    { "id": 35, "tasks": ["13.4"] },
    { "id": 36, "tasks": ["13.5", "13.6", "13.7", "13.8"] },
    { "id": 37, "tasks": ["14.1"] },
    { "id": 38, "tasks": ["14.2"] },
    { "id": 39, "tasks": ["14.3"] },
    { "id": 40, "tasks": ["14.4", "14.5"] },
    { "id": 41, "tasks": ["15.1"] },
    { "id": 42, "tasks": ["15.2", "15.3"] },
    {
      "id": 43,
      "tasks": [
        "15.4",
        "15.5",
        "15.6",
        "15.7",
        "15.8",
        "15.9",
        "15.10",
        "15.11"
      ]
    },
    { "id": 44, "tasks": ["16.1"] },
    { "id": 45, "tasks": ["16.2"] },
    { "id": 46, "tasks": ["16.3", "16.4"] },
    { "id": 47, "tasks": ["17"] },
    { "id": 48, "tasks": ["18.1"] },
    { "id": 49, "tasks": ["18.2"] },
    { "id": 50, "tasks": ["18.3"] },
    { "id": 51, "tasks": ["18.4"] },
    { "id": 52, "tasks": ["18.5", "18.6"] },
    { "id": 53, "tasks": ["19.1"] },
    { "id": 54, "tasks": ["19.2"] },
    { "id": 55, "tasks": ["19.3", "19.4", "19.5"] },
    { "id": 56, "tasks": ["20.1"] },
    { "id": 57, "tasks": ["20.2"] },
    { "id": 58, "tasks": ["21"] },
    { "id": 59, "tasks": ["22.1"] },
    { "id": 60, "tasks": ["22.2"] },
    { "id": 61, "tasks": ["22.3"] },
    { "id": 62, "tasks": ["22.4"] },
    { "id": 63, "tasks": ["22.5", "22.6", "22.7"] },
    { "id": 64, "tasks": ["23.1", "23.2", "23.3", "23.4", "23.5"] },
    { "id": 65, "tasks": ["23.6"] },
    { "id": 66, "tasks": ["24.1", "24.3"] },
    { "id": 67, "tasks": ["24.2", "24.4"] },
    { "id": 68, "tasks": ["24.5"] },
    { "id": 69, "tasks": ["25"] },
    { "id": 70, "tasks": ["26.1", "27.1", "28.1"] },
    { "id": 71, "tasks": ["26.2", "27.2", "28.2", "28.3"] },
    { "id": 72, "tasks": ["26.3", "27.3", "27.4", "28.4", "29.1"] },
    { "id": 73, "tasks": ["28.5", "29.2", "30.1", "30.2", "31.1", "32.1"] },
    { "id": 74, "tasks": ["29.3", "30.3", "31.2", "32.2"] },
    { "id": 75, "tasks": ["30.4", "30.5", "31.3", "32.3", "33.1"] },
    { "id": 76, "tasks": ["30.6", "33.2", "33.3", "34.1", "34.2"] },
    { "id": 77, "tasks": ["34.3", "35.1"] },
    { "id": 78, "tasks": ["36"] },
    { "id": 79, "tasks": ["37.1"] },
    { "id": 80, "tasks": ["37.2", "37.3", "37.4"] },
    { "id": 81, "tasks": ["37.5", "38.1", "38.2", "38.3"] },
    {
      "id": 82,
      "tasks": ["39.1", "39.2", "39.3", "39.4", "39.5", "39.6", "40.1", "40.2"]
    },
    { "id": 83, "tasks": ["41"] },
    { "id": 84, "tasks": ["42.1"] },
    { "id": 85, "tasks": ["43.1", "44.1", "47.1"] },
    { "id": 86, "tasks": ["44.3", "45.1", "46.1", "47.3", "49.1"] },
    { "id": 87, "tasks": ["44.2", "45.2", "46.2", "46.3", "46.5", "47.2"] },
    { "id": 88, "tasks": ["46.4", "48.1", "49.2"] },
    { "id": 89, "tasks": ["48.2", "48.3", "48.4"] },
    { "id": 90, "tasks": ["48.5", "48.6", "49.3", "49.4", "50.1"] },
    { "id": 91, "tasks": ["50.2"] },
    { "id": 92, "tasks": ["50.3", "51.1"] },
    { "id": 93, "tasks": ["52"] },
    { "id": 94, "tasks": ["53.1"] }
  ]
}
```
