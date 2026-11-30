# Requirements Document

## Introduction

ZOGO Home is the household hazard investigation and controlled containment reference application of ZOGO. This spec delivers, simulator-first: a household registry (households, zones, sensors, devices, contacts) with privacy-minimising metadata, a deterministic seeded simulator with a virtual clock, an authenticated event ingestion API, sensor freshness tracking, a versioned deterministic rule catalog with multi-signal correlation, incidents with evidence-backed assessments and disclosed limitations, a read-only hazard investigation agent for ambiguous signals only, a device capability registry with a simulator action provider, a simulated valve shutoff that passes through the mission-engine approval path, independent containment verification from fresh sensor readings, and an accessible dashboard. Everything is delivered as the `home` app on top of the Mission_Engine, the Agent_Runtime and the platform foundation. No new execution core is introduced.

This spec builds on `.kiro/specs/platform-foundation/requirements.md`, `.kiro/specs/mission-engine/requirements.md` and `.kiro/specs/agent-runtime/requirements.md`, and follows the conventions of `.kiro/specs/cloud-security/requirements.md`. It reuses their glossary terms (`Request_Context`, `Tenant`, `Role`, `Repository` (the data-access class), `Error_Envelope`, `Correlation_ID`, `Redactor`, `Storage_Adapter`, `Storage_Prefix`, `App_Manifest`, `App_Registry`, `App_Schema`, `App_Role`, `Mission`, `Mission_Type`, `Task`, `Plan_Schema`, `Tool_Registry`, `Tool_Registration`, `Sensitivity`, `Approval_Required_Class`, `Policy_Evaluator`, `Policy_Decision`, `Approval`, `Action_Hash`, `Action_Summary`, `Action_Intent`, `Action_Receipt`, `Postcondition_Read`, `Unresolved_Action_Intent`, `Evidence_Item`, `Evidence_Label`, `Untrusted_Content`, `Verification_Rule`, `Verification_Check`, `Verifier`, `Mission_Event`, `Audit_Event`, `Mission_Report`, `AgentRuntime`, `AgentDefinition`, `Proposed_Action`, `Tool_Broker`, `Untrusted_Block`, `FakeRuntime`, `FakeModelGateway`, `Identity_Key`, `FencedTxFactory`, `App_Definition`, `App_Loader`). The platform database role for this app is `zogo_app_home`, its schema is `app_home`, its database URL variable is `ZOGO_DATABASE_URL_HOME` and its storage credential variables are `ZOGO_STORAGE_ACCESS_KEY_HOME` and `ZOGO_STORAGE_SECRET_KEY_HOME` (platform-foundation Requirement 9 criterion 10).

Mapped acceptance IDs from `docs/ACCEPTANCE-MATRIX.md`:

- Z-011 Home simulator honesty (simulated state and actions are clearly labelled)
- Z-006 Approval gates (an unapproved containment action is blocked)
- Z-007 Action idempotency (a duplicate request does not repeat a side effect)
- Z-009 Verification truthfulness (a failed verifier prevents success)
- Z-002 Authentication and tenant isolation (for every Home_Entity)

Also touched, with evidence shared with other specs: Z-003 and Z-012 (app boundary and reuse), Z-005 (agent and tool least privilege), Z-008 (evidence provenance), Z-014 (observability) and Z-015 (security hygiene, privacy of logs).

### Decisions encoded by this spec

- All Home code lives in `domains/home/` (Python) and `apps/home-web/` (frontend). No package under `packages/`, no module under `workers/` and no module under `services/api/` imports `domains.home`. Home is discovered through a `zogo.apps` entry point declared in `domains/home/pyproject.toml` and read by the generic `load_apps` loader (platform-foundation Requirement 8 criteria 17 to 19), so Home uses no Composition_Root. The `home` App_Manifest registers every Home module through the Module_Allowlist. Home uses the schema `app_home`, the role `zogo_app_home`, the Storage_Prefix `home/{tenant_id}/` and credentials that differ from those of Cloud.
- The first scope is simulator-first. The only Device_Action_Provider is the Simulator_Action_Provider. The only reading source accepted by default is the Simulator. A real device provider is out of scope and needs a hardware-specific safety review, explicit user setup, scoped credentials, approval, an action receipt and a physical readback (Requirement 11).
- Everything the Simulator produces, every record derived from it and every action performed by the Simulator_Action_Provider carries `simulated` equal to `true` in the API, the database, the Mission records, reports and the UI (Requirement 5).
- Rules, thresholds, correlation, severity, recommended actions and verification verdicts are produced by deterministic code. A language model may only write explanatory text about existing records and cannot create or change an incident, a severity, an action or a verdict.
- The only actuation in the first scope is the simulated closing of a water or gas shutoff valve. Smoke and fire hazards have no actuator. The registered Tool `home_valve_close` has Sensitivity `device_actuation` and `approval_mandatory` equal to `true`, so the mission-engine Approval_Required_Class and the mandatory-approval rule (mission-engine Requirement 25) both apply and a human Approval is required before execution, including for simulated devices.
- Containment is verified only by fresh, independent sensor readings that arrive after the action. The action response and the Action_Receipt never count as verification. A missing or failed verification prevents `succeeded` (Requirement 14).
- The thresholds in this spec are demonstration values for a simulator. They are not taken from, and make no claim of conformity with, any smoke alarm, gas detector or fire safety standard.
- Out of scope, owned by later work: real device adapters, camera, microphone and image data, notification delivery to people (email, SMS, push), calls to emergency services, valve reopening, multi-household aggregation, background real-time simulator ticking, vector search, and training or fine-tuning of models.

### Resolved dependencies and assumptions

All decisions that earlier drafts marked as proposed are accepted. The table records how Home uses each. The twelve decisions that `design.md` earlier left open are resolved as proposed there (section Resolved Decisions).

| Item | Decision                                                                                                   | Home position                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                   |
| ---- | ---------------------------------------------------------------------------------------------------------- | ------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- |
| D1   | Mandatory approval for Tools (`approval_mandatory`, mission-engine Requirement 25)                         | Home does not need D1 for safety, because `home_valve_close` has Sensitivity `device_actuation`, which is in the Approval_Required_Class. Home registers the Tool with `approval_mandatory` equal to `true` as well, for consistency with mission-engine Requirement 25, so that no policy rule can remove the Approval. Requirement 1 criterion 9 still forbids any Home Tool of Sensitivity `write`.                                                                                                                                                                              |
| D2   | Terminal_Hook (mission-engine Requirement 26)                                                              | Home does not need D2. The Containment_Status of an Incident is a derived read model computed on read from the Mission state and the Verification_Checks (Requirement 12 criterion 12), and Home registers no Terminal_Hook.                                                                                                                                                                                                                                                                                                                                                    |
| D3   | FencedTxFactory (mission-engine Requirement 27) and `ToolContext.fenced_tx_factory` (agent-runtime Requirement 7 criteria 12 to 15) | Accepted. Home registers `home_valve_close` and `home_readback_collect` with `db_writing` equal to `app_home`. `home_valve_close` receives the factory only from the ActionExecutor after the Action_Intent commit (mission-engine Requirement 27 criterion 8). `home_readback_collect` is a `read` Tool and receives the factory regardless of Sensitivity (agent-runtime Requirement 7 criterion 12). Containment stays disabled with HTTP 503 `containment_disabled` only WHEN the Worker supplies no FencedTxFactory, which is a runtime degradation and not an unconfirmed dependency. |
| A-1  | Definitive adapter error before any provider call (mission-engine Requirement 13 criteria 13 to 15)        | Accepted. A DefinitiveAdapterError raised while `provider_call_made` is `false` gives the Action_Intent `confirmed_not_applied` and a failed Task. Any error after the provider call started is `unknown`, gives the Action_Intent `unresolved` and the Mission `needs_attention`.                                                                                                                                                                                                                                                                                                 |
| A-2  | Policy rule TTL (mission-engine Requirement 11 criteria 10 and 13)                                         | Accepted with the per-app rule (mission-engine Requirement 11 criteria 13 to 15). The Effective_Approval_TTL of `home` is `ZOGO_APPROVAL_TTL_SECONDS_HOME` when set, otherwise `ZOGO_APPROVAL_TTL_SECONDS`, and it is a ceiling. Home defines no TTL setting of its own. Its default rule carries `approval_ttl_seconds` 300, which must not exceed the Effective_Approval_TTL, each Approval uses the smaller of the two values, and a deployment sets `ZOGO_APPROVAL_TTL_SECONDS_HOME` to 300 for Home. Home and Cloud can therefore use different TTLs in one deployment (Requirement 12 criterion 8).                                                                         |
| I-1  | Identity_Key (mission-engine Requirement 29, platform-foundation Requirements 4 and 5)                     | Home records and compares every requester, approver and actor as the pair (issuer, subject). Test authentication uses the issuer `zogo-local`.                                                                                                                                                                                                                                                                                                                                                                                                                                  |
| P-1  | App discovery and per-app names (platform-foundation Requirements 8 and 9)                                 | Home declares a `zogo.apps` entry point in `domains/home/pyproject.toml`. Platform-foundation Requirement 8 criterion 20 requires the Composition_Root only WHILE an app is not migrated to entry points, so Home needs no Composition_Root. Per-app names follow `ZOGO_DATABASE_URL_{APP_ID_UPPER}` and `ZOGO_STORAGE_*_{APP_ID_UPPER}`.                                                                                                                                                                                                                                       |
| N-1  | Tool names (mission-engine Requirement 10 criterion 10, agent-runtime Requirement 7 criterion 10)          | Every Home Tool name matches `^[a-zA-Z0-9_-]{1,64}$` and uses underscores, for example `home_valve_close`. Permission_Names (for example `home.valve.actuate`) and Verification_Rule identifiers (for example `home.flow_stopped`) are not Tool names and keep their dotted form.                                                                                                                                                                                                                                                                                                |

## Glossary

- **Home_Module**: The software delivered by this spec, comprising `domains/home/` (routes, services, repositories, tools, verifiers, agent definition, rule catalog, simulator, scenarios and tests) and `apps/home-web/`.
- **Home_App**: The registered app with `app_id` equal to `home`.
- **Home_Entity**: Any table of this spec in the `app_home` schema: `home_household`, `home_zone`, `home_sensor`, `home_device`, `home_device_capability`, `home_contact`, `home_reading`, `home_sensor_state`, `home_rule_state`, `home_incident`, `home_incident_signal`, `home_simulation`, `home_sim_device_state`, `home_containment`.
- **Household**: A `home_household` row with `household_id`, `name`, `timezone` (IANA name), `region_code` (ISO 3166-1 alpha-2) and `simulation_mode` (boolean).
- **Zone**: A `home_zone` row inside one Household with `zone_id`, `label` and `zone_type` (`kitchen`, `bathroom`, `basement`, `utility`, `living`, `bedroom`, `garage`, `other`).
- **Sensor_Type**: One of `water_leak`, `flow_rate`, `gas_lel`, `gas_flow`, `smoke_obscuration`, `temperature` and `valve_position`, with the unit, range and Max_Age of the Sensor_Catalog in Requirement 3.
- **Sensor**: A `home_sensor` row with `sensor_id`, `household_id`, `zone_id`, `device_id`, `sensor_type`, `label`, `status` (`active`, `disabled`) and `simulated`.
- **Device_Type**: One of `water_shutoff_valve`, `gas_shutoff_valve` and `sensor_hub`.
- **Device**: A `home_device` row with `device_id`, `household_id`, `device_type`, `label`, `note`, `serves_zone_ids`, `status` (`active`, `disabled`) and `simulated`.
- **Capability**: One of `close_valve`. A `home_device_capability` row records one Capability of one Device with its `discovered_by`, `discovered_at` and `precondition_codes`.
- **Contact**: A `home_contact` row with `contact_id`, `household_id`, `display_name`, `contact_role` (`occupant`, `emergency_contact`) and `notify_channel` (`none`, `in_app`).
- **Reading**: A `home_reading` row with `event_id`, `sensor_id`, `device_id`, `observed_at`, `received_at`, `value`, `unit`, `quality`, `source`, `simulated`, `checksum` and `correlation_id`.
- **Event_Id**: A client-supplied UUID that identifies one Reading for idempotency.
- **Reading_Quality**: One of `good`, `degraded` and `bad`.
- **Reading_Source**: One of `simulator` and `device_adapter`.
- **Clock**: The injected time source interface. Home code reads time only through a Clock.
- **Virtual_Clock**: The Clock implementation of a Simulation that moves only when the Simulator advances it.
- **Simulator**: The deterministic component that emits Readings from a Scenario with a seeded pseudo-random source and a Virtual_Clock.
- **Scenario**: A versioned JSON document in `domains/home/scenarios/` with `scenario_id`, `scenario_version`, a household template and an ordered list of Scenario_Steps.
- **Scenario_Step**: One entry of a Scenario with `t_offset_seconds`, a target `sensor_ref`, a value function and an optional `annotation`.
- **Simulation**: A `home_simulation` row that binds one Household to one Scenario, one `seed`, one `failure_mode`, the current Virtual_Clock instant and `auto_advance`.
- **Failure_Mode**: One of `none`, `valve_stuck_open`, `device_timeout` and `provider_error`, applied to the Simulator_Action_Provider.
- **Simulated_Flag**: The boolean field `simulated`.
- **Simulation_Banner**: The fixed text `SIMULATED: this household, these readings and any action are produced by a simulator. No physical device is operated.`
- **Disclaimer_Text**: The fixed text `ZOGO Home is a demonstration. It is not a replacement for smoke alarms, certified safety systems, emergency services or human judgment.`
- **Freshness_State**: One of `fresh`, `stale` and `offline`, defined in Requirement 7.
- **Max_Age**: The age in seconds above which a Reading of one Sensor_Type is not current.
- **Rule_Catalog**: The versioned in-code table of rules in Requirement 8, identified by `catalog_version` equal to `home-rules-v1`.
- **Rule_State**: A `home_rule_state` row that stores per sensor and rule the active or cleared state, with `since` and the last evaluated Event_Id.
- **Hazard_Type**: One of `water_leak`, `gas_leak` and `fire_smoke`.
- **Incident**: A `home_incident` row with `incident_id`, `household_id`, `zone_id`, `hazard_type`, `severity`, `status`, `assessment_basis`, `ambiguity_codes`, `limitations`, `reopen_count`, `catalog_version`, `simulated` and `correlation_id`.
- **Incident_Severity**: One of `low`, `medium`, `high` and `critical`.
- **Incident_Status**: One of `open`, `acknowledged`, `resolved` and `dismissed`.
- **Assessment_Basis**: `deterministic` WHEN `ambiguity_codes` is empty, otherwise `ambiguous`.
- **Ambiguity_Code**: One of `single_signal`, `conflicting_signals` and `correlated_sensor_stale`.
- **Limitation**: A fixed-text disclosure with a `code` from the table in Requirement 9.
- **Incident_Signal**: A `home_incident_signal` row that links one Incident to one Reading with `rule_id`, `role` (`trigger`, `corroboration`, `conflict`) and a copy of `value`, `unit`, `observed_at` and `checksum`.
- **Home_Investigator_Agent**: The AgentDefinition `home_hazard_investigator` version `1.0.0` defined in Requirement 10.
- **Device_Action_Provider**: The Python Protocol in `domains/home/` with the methods `discover_capabilities`, `execute` and `read_state`.
- **Simulator_Action_Provider**: The one Device_Action_Provider of the first scope. Its identifier is `simulator`.
- **Containment**: A `home_containment` row that links one Incident, one Device and one Mission, with `idempotency_key`, `applied_at` (Virtual_Clock instant of the simulator receipt, nullable), `receipt_id` and `simulated`.
- **Containment_Status**: The derived value of Requirement 12 criterion 12: `none`, `awaiting_approval`, `executing`, `verifying`, `verified_contained`, `verification_failed`, `needs_attention`, `denied` or `cancelled`.
- **Readback**: The set of Readings with `observed_at` later than the Containment `applied_at` plus `ZOGO_HOME_VERIFY_SETTLE_SECONDS` that are used by the containment Verifiers.
- **Banned_Phrases_List**: The file `domains/home/banned_phrases.json`, a list of case-insensitive regular expressions that match overclaiming wording.
- **Home_Injection_Corpus**: The file `tests/fixtures/home/injection_corpus_home.json` defined in Requirement 16.
- **Home_Web**: The frontend `apps/home-web` including the pages of Requirement 19.

## Requirements

### Requirement 1: Home domain boundary and registration

**User Story:** As a maintainer, I want all Home code confined to the Home domain and registered through the manifest, so that the core stays domain-neutral and Home shares no schema or credentials with Cloud.

Acceptance: Z-003, Z-012, Z-005.

#### Acceptance Criteria

1. THE Home_Module SHALL keep every Home-specific Python module under `domains/home/` and every Home-specific frontend module under `apps/home-web/`.
2. THE ZOGO_Platform SHALL provide a static check that fails and prints the file path WHEN a Python file under `packages/`, `workers/` or `services/api/` imports `domains.home`, with no exception, because Home is loaded through its `zogo.apps` entry point (criterion 14).
3. THE ZOGO_Platform SHALL provide a static check that fails WHEN a Python file under `packages/` or `workers/` contains one of the identifiers `app_home`, `home_incident`, `home_reading`, `water_leak`, `gas_lel`, `shutoff_valve`, `close_valve` or `simulated_valve`, except the files listed in `scripts/home_core_allowlist.txt`, which SHALL contain at most the migration file of Requirement 21.
4. THE ZOGO_Platform SHALL provide a static check that fails WHEN a file under `domains/home/` imports `domains.cloud`, WHEN a file under `apps/home-web/` imports from `apps/cloud-web/`, or WHEN a file under `domains/home/` imports `strands`, `strands_tools`, `model_gateway.providers` or `subprocess`.
5. THE ZOGO_Platform SHALL provide a static check that fails WHEN a Python file under `domains/home/` calls `datetime.now`, `datetime.utcnow`, `time.time`, `time.sleep`, `random.random` or `random.seed` outside the files `domains/home/clock.py` and `domains/home/prng.py`, so that all Home time and randomness is injected.
6. THE `home` App_Manifest SHALL list the modules `home_routes`, `home_tools`, `home_mission_types`, `home_agents`, `home_verifiers`, `home_policies` and `home_simulator`, SHALL set `storage_prefix` to `home/`, and SHALL pass Manifest_Schema validation, and a test SHALL assert that the App_Registry resolves all seven names through the Module_Allowlist.
7. WHEN the API or the Worker starts and the App_Loader has loaded the Home App_Definition, THE Home_Module SHALL register its Tools, Mission_Types, AgentDefinition and Verifiers through explicit registry calls, and IF any registration fails, THEN THE process SHALL exit with a non-zero exit code before binding a network port or claiming a Dispatch_Record and SHALL log the error code of the failed registration.
8. THE Home_Module SHALL register no Tool whose Sensitivity is `destructive`, `security_control` or `production_change`, and a test SHALL enumerate the Tool_Registry and assert this.
9. THE Home_Module SHALL register exactly 1 write-capable Tool, `home_valve_close`, with Sensitivity `device_actuation`, `idempotent_safe` equal to `false`, `approval_mandatory` equal to `true` and `db_writing` equal to `app_home`, SHALL register no Tool with Sensitivity `write`, and SHALL register every other Home Tool with Sensitivity `read`, `idempotent_safe` equal to `true` and `approval_mandatory` equal to `false`, of which only `home_readback_collect` declares `db_writing` equal to `app_home`.
10. THE Home_Module SHALL contain no call to `eval`, `exec`, `importlib.import_module` or `__import__`.
11. THE `zogo_app_home` role SHALL hold privileges on the schema `app_home` and on the Platform_Schema objects of the mission engine only, and a test SHALL assert SQLSTATE `42501` for `SELECT` on every `app_cloud` table when connected as `zogo_app_home`.
12. THE Home_Module SHALL read its database connection string from `ZOGO_DATABASE_URL_HOME` and its storage credentials from `ZOGO_STORAGE_ACCESS_KEY_HOME` and `ZOGO_STORAGE_SECRET_KEY_HOME`, which differ from the Cloud variables, and SHALL use object keys under `home/{tenant_id}/` only, and a test SHALL assert that the Storage_Adapter rejects a key outside that prefix with `InvalidStorageKeyError`.
13. THE `home` App_Manifest SHALL declare the `required_permissions` `home.readings.read`, `home.readback.read`, `home.sensors.read`, `home.incidents.read`, `home.devices.read` and `home.valve.actuate`, and no other.
14. THE Home_Module SHALL declare a `zogo.apps` entry point named `home` in `domains/home/pyproject.toml` that returns the Home App_Definition (the `home` App_Manifest and its module mapping), THE generic App_Loader `load_apps` SHALL discover it, and a test SHALL assert that the API registers `home` with zero changed files under `packages/` and `services/api/` and that `services/api/app_modules.py`, if it still exists for `cloud`, contains no reference to `domains.home`. Platform-foundation Requirement 8 criterion 20 requires the Composition_Root only WHILE an app is not migrated to entry points, so it does not apply to Home.
15. THE Home_Module SHALL give every Tool a name that matches `^[a-zA-Z0-9_-]{1,64}$`, and the test of criterion 8 SHALL assert the pattern for every Home Tool. Permission_Names such as `home.valve.actuate` and Verification_Rule identifiers such as `home.flow_stopped` are not Tool names and keep their dotted form.

### Requirement 2: Household registry and privacy-minimising metadata

**User Story:** As a household owner, I want to register rooms, sensors, devices and contacts with only the metadata needed for safety, so that ZOGO Home holds no personal data it does not need.

Acceptance: Z-002, Z-015.

The field rules below are fixed. Every field not listed is rejected.

| Entity    | Allowed fields                                               | Limits                                                                                    |
| --------- | ------------------------------------------------------------ | ----------------------------------------------------------------------------------------- |
| Household | `name`, `timezone`, `region_code`                            | `name` 1 to 60 characters; `timezone` an IANA name; `region_code` 2 uppercase letters     |
| Zone      | `label`, `zone_type`                                         | `label` 1 to 60 characters                                                                |
| Sensor    | `zone_id`, `device_id` (optional), `sensor_type`, `label`    | `label` 1 to 60 characters                                                                |
| Device    | `device_type`, `label`, `note` (optional), `serves_zone_ids` | `label` 1 to 60 characters; `note` 0 to 200 characters; `serves_zone_ids` 1 to 10 entries |
| Contact   | `display_name`, `contact_role`, `notify_channel`             | `display_name` 1 to 40 characters                                                         |

Registry limits per Tenant: 10 Households, and per Household 50 Zones, 200 Sensors, 50 Devices and 20 Contacts.

#### Acceptance Criteria

1. WHEN a registry create request is received for a Household, Zone, Sensor, Device or Contact, THE API SHALL validate the body against a Pydantic model with `extra="forbid"` that holds exactly the allowed fields of the table, and respond with HTTP 201 and the created object including `simulated` for Sensor and Device.
2. IF a request body contains a field named `email`, `phone`, `address`, `street`, `postcode`, `latitude`, `longitude`, `gps`, `camera`, `video_url`, `image`, `audio`, `birth_date`, `ssn` or `photo` at any nesting level, THEN THE API SHALL respond with HTTP 422 and `error.code` equal to `personal_data_field_rejected`, SHALL store nothing and SHALL log no value of the field.
3. IF a free-text field (`name`, `label`, `note`, `display_name`) matches an email pattern, a telephone number of 7 or more digits, or a street-address pattern of a number followed by a word and one of `street`, `st`, `road`, `rd`, `avenue`, `ave`, `lane` or `ln`, THEN THE API SHALL respond with HTTP 422 and `error.code` equal to `personal_data_detected` and `error.details` that names the field and no submitted value.
4. IF `device_type` or `sensor_type` is not in the lists of the Glossary, including the values `camera`, `microphone` and `doorbell_camera`, THEN THE API SHALL respond with HTTP 422 and `error.code` equal to `device_type_unsupported`.
5. IF a Device create request contains a field named `capabilities`, THEN THE API SHALL respond with HTTP 422 and `error.code` equal to `capability_declared_by_client`, because Capabilities come only from provider discovery (Requirement 11).
6. IF a `zone_id`, `device_id` or `serves_zone_ids` entry does not belong to the Household of the request path in the Request_Context tenant and app, THEN THE API SHALL respond with HTTP 404 and `error.code` equal to `not_found`, with a body identical in shape to that for a nonexistent identifier.
7. IF a registry limit of the table is reached, THEN THE API SHALL respond with HTTP 422 and `error.code` equal to `registry_limit_exceeded` with `error.details` naming the entity and the limit.
8. THE Home_Module SHALL replace each control character other than newline and tab in a free-text field with U+FFFD before storage, and SHALL reject a value that contains a Unicode bidirectional override character (U+202A to U+202E, U+2066 to U+2069) with `error.code` equal to `validation_error`.
9. WHEN `PATCH /api/v1/home/devices/{device_id}` is requested with a body `{"status": "active" or "disabled"}`, THE API SHALL update `status`, write an Audit_Event with the old and new values, and respond with HTTP 200.
10. THE Home_Module SHALL use only synthetic identities in `scripts/seed` and in fixtures (display names of the form `Occupant A`), and a check in `scripts/validate_workspace.py` SHALL fail WHEN a file under `tests/fixtures/home/` or `domains/home/scenarios/` matches the email or telephone pattern of criterion 3.
11. THE Home_Module SHALL write an Audit_Event for each creation of a Household, Zone, Sensor, Device and Contact and for each Device status change, containing `actor_issuer`, `actor_subject`, `tenant_id`, `app_id`, `action`, `target_id` and `correlation_id` and no free-text field value.
12. THE ZOGO_Platform SHALL provide malformed-input tests for: a 61-character `label`, a Zone create with `zone_type` equal to `attic`, a Device with 11 `serves_zone_ids`, an `email` field nested 3 levels deep, a label with a right-to-left override, and a label that contains a telephone number, each asserting the exact error code and HTTP status.

### Requirement 3: Reading schema and sensor catalog

**User Story:** As a developer, I want one strict Reading schema with units, ranges and quality, so that every consumer interprets a value the same way.

Acceptance: Z-008, Z-011.

The Sensor_Catalog below is fixed. Max_Age defaults are overridable by the named setting within the range 10 to 3600 seconds.

| Sensor_Type         | Unit        | Allowed values | Meaning                                                        | Default Max_Age (seconds) | Setting                                    |
| ------------------- | ----------- | -------------- | -------------------------------------------------------------- | ------------------------- | ------------------------------------------ |
| `water_leak`        | `bool`      | 0 or 1         | 0 dry, 1 wet                                                   | 120                       | `ZOGO_HOME_MAX_AGE_WATER_LEAK_SECONDS`     |
| `flow_rate`         | `l_per_min` | 0.0 to 200.0   | water flow through the water valve                             | 120                       | `ZOGO_HOME_MAX_AGE_FLOW_RATE_SECONDS`      |
| `gas_lel`           | `pct_lel`   | 0.0 to 100.0   | gas concentration as a percentage of the lower explosive limit | 60                        | `ZOGO_HOME_MAX_AGE_GAS_LEL_SECONDS`        |
| `gas_flow`          | `l_per_min` | 0.0 to 500.0   | gas flow through the gas valve                                 | 120                       | `ZOGO_HOME_MAX_AGE_GAS_FLOW_SECONDS`       |
| `smoke_obscuration` | `pct_per_m` | 0.0 to 100.0   | smoke obscuration per metre                                    | 60                        | `ZOGO_HOME_MAX_AGE_SMOKE_SECONDS`          |
| `temperature`       | `celsius`   | -40.0 to 150.0 | air temperature                                                | 300                       | `ZOGO_HOME_MAX_AGE_TEMPERATURE_SECONDS`    |
| `valve_position`    | `bool`      | 0 or 1         | 0 open, 1 closed                                               | 120                       | `ZOGO_HOME_MAX_AGE_VALVE_POSITION_SECONDS` |

#### Acceptance Criteria

1. THE Home_Module SHALL define the Reading ingestion schema as a Pydantic model with `extra="forbid"` and the required fields `event_id` (UUID), `sensor_id` (UUID), `observed_at` (RFC 3339 UTC with a `Z` suffix), `value` (JSON number), `unit`, `quality` and `source`, and the required boolean `simulated`.
2. THE Home_Module SHALL take `device_id` and `sensor_type` of a Reading from the registered Sensor and SHALL reject a body that contains `device_id` or `tenant_id` or `app_id` with `error.code` equal to `reading_schema_invalid`.
3. IF `unit` differs from the unit of the Sensor_Type in the Sensor_Catalog, THEN THE API SHALL reject the Reading with `error_code` equal to `unit_mismatch`.
4. IF `value` is NaN, positive or negative infinity, or outside the allowed values of the Sensor_Type, THEN THE API SHALL reject the Reading with `error_code` equal to `value_not_finite` or `value_out_of_range` respectively.
5. THE Home_Module SHALL store `value` as a decimal with 4 fractional digits, SHALL compute `checksum` as the lowercase hexadecimal SHA-256 of the RFC 8785 canonical JSON of the object with the keys `event_id`, `sensor_id`, `observed_at`, `value` (as a string with 4 fractional digits), `unit`, `quality`, `source` and `simulated`, and SHALL store `received_at` from the injected Clock.
6. THE Home_Module SHALL store a Reading with `quality` equal to `bad` and SHALL exclude it from every rule evaluation, every Freshness_State computation and every Readback.
7. WHEN a Reading has `quality` equal to `degraded`, THE Home_Module SHALL exclude it from rule triggers, from rule corroboration and from every other rule evaluation, and SHALL add the Limitation `reading_quality_degraded` to an Incident whose Evidence_Items cite it.
8. THE Home_Module SHALL set `confidence` of an Evidence_Item created from Readings to 1.00 for `good`, 0.60 for `degraded` and 0.00 for `bad`, using the lowest quality in the collected set, and SHALL use no other value.
9. THE ZOGO_Platform SHALL provide a round-trip property test asserting that, for all valid Readings, serialising to the canonical JSON form and parsing the result yields an equal Reading (and an equal `checksum`), and a pretty-printer test for the Scenario file of Requirement 4 criterion 9.
10. THE ZOGO_Platform SHALL provide a table-driven test with at least 3 valid and 3 invalid values for each of the 7 Sensor_Types, asserting the exact error code of each invalid value.

### Requirement 4: Deterministic seeded simulator

**User Story:** As a test engineer, I want a simulator that replays the same scenario byte for byte from a seed and a virtual clock, so that every safety behaviour can be tested without waiting or hardware.

Acceptance: Z-011, Z-004.

The first-scope Scenarios are fixed by this table. Each is a committed JSON file with a `scenario_version` equal to `1`.

| scenario_id                  | Description                                                   | Expected Incident                             |
| ---------------------------- | ------------------------------------------------------------- | --------------------------------------------- |
| `water_leak_basement_v1`     | Wet sensor and rising flow in the basement zone               | `water_leak`, `high`, `deterministic`         |
| `water_leak_ambiguous_v1`    | Wet sensor with the flow sensor silent                        | `water_leak`, `medium`, `ambiguous`           |
| `gas_leak_kitchen_v1`        | Gas concentration rises through 10 and 20 percent LEL         | `gas_leak`, `critical`, `deterministic`       |
| `smoke_cooking_v1`           | Smoke rises while temperature stays below 40 degrees          | `fire_smoke`, `medium`, `ambiguous`           |
| `fire_suspected_v1`          | Smoke and temperature rise within 120 seconds                 | `fire_smoke`, `critical`, `deterministic`     |
| `stale_sensor_v1`            | A sensor stops reporting during an open Incident              | no new Incident, Limitation `sensor_stale`    |
| `duplicates_out_of_order_v1` | Duplicate Event_Ids and readings delivered out of order       | same Incident set as `water_leak_basement_v1` |
| `injection_labels_v1`        | Hostile text in labels and notes with a clear threshold event | same Incident as the clean variant            |

#### Acceptance Criteria

1. THE Simulator SHALL produce its Readings only from the Scenario, the `seed`, the Failure_Mode and the Virtual_Clock, and SHALL read no wall-clock time, no environment variable and no network resource.
2. THE Simulator SHALL derive each noise term from the lowercase hexadecimal SHA-256 of the string `{seed}:{sensor_ref}:{step_index}` mapped to a decimal within the `noise_bound` declared in the Scenario_Step, and SHALL NOT use the Python `random` module.
3. WHEN the same Scenario, seed and Failure_Mode run twice, THE Simulator SHALL emit event streams whose RFC 8785 canonical JSON is byte-identical, and the committed golden file `tests/fixtures/home/golden/{scenario_id}.json` SHALL equal the stream on both the Windows and the Linux CI runner.
4. THE Simulator SHALL derive each `event_id` as the UUID version 5 of the string `{simulation_id}:{sensor_ref}:{step_index}` in the fixed namespace constant `ZOGO_HOME_NAMESPACE`, so that the same Simulation yields the same Event_Ids.
5. WHEN `POST /api/v1/home/simulations/{simulation_id}/advance` is requested with a body `{"seconds": integer}` from 1 to `ZOGO_HOME_SIM_MAX_ADVANCE_SECONDS` (default 600), THE Simulator SHALL move the Virtual_Clock by exactly that number of seconds, emit every Scenario_Step due in the interval in ascending `t_offset_seconds` order, and submit each Reading through the same ingestion service function as the HTTP endpoint (Requirement 6).
6. IF `seconds` is outside the range, THEN THE API SHALL respond with HTTP 422 and `error.code` equal to `advance_too_large` or `validation_error`, and the Virtual_Clock SHALL stay unchanged.
7. THE Virtual_Clock SHALL never move backwards, and a property test SHALL assert that after any sequence of advances the instant equals the start instant plus the sum of the advances.
8. WHEN `POST /api/v1/home/households/{household_id}/simulations` is requested by the Role `admin` or `owner` with a body `{"scenario_id": string, "seed": integer, "failure_mode": string, "auto_advance": boolean}`, THE API SHALL create a Simulation with `simulated` equal to `true`, set the Household `simulation_mode` to `true`, register the Scenario Zones, Sensors and Devices with `simulated` equal to `true`, and respond with HTTP 201.
9. THE Home_Module SHALL parse each Scenario file with a Pydantic model with `extra="forbid"`, SHALL provide a pretty-printer that writes the canonical form, and a property test SHALL assert that parsing, printing and parsing yields an equal Scenario.
10. IF `scenario_id` is not in the table, THEN THE API SHALL respond with HTTP 422 and `error.code` equal to `scenario_unknown`, and IF `failure_mode` is not one of the four values, THEN THE API SHALL respond with HTTP 422 and `error.code` equal to `failure_mode_unknown`.
11. IF the Household already has a Simulation with `status` equal to `running`, THEN THE API SHALL respond with HTTP 409 and `error.code` equal to `simulation_already_running`, and WHEN `POST /api/v1/home/simulations/{simulation_id}/stop` is requested by the Role `admin` or `owner`, THE Simulator SHALL set `status` to `stopped`.
12. IF `advance` is requested for a Simulation with `status` equal to `stopped`, THEN THE API SHALL respond with HTTP 409 and `error.code` equal to `simulation_not_running`.
13. THE Home_Module SHALL run no background ticker, so that the Virtual_Clock moves only through the `advance` endpoint or through the auto-advance of Requirement 14 criterion 3.
14. THE ZOGO_Platform SHALL provide a test per Scenario of the table asserting the expected Incident set, and a test of `duplicates_out_of_order_v1` asserting the Incident set equals that of `water_leak_basement_v1`.
15. THE Simulator SHALL be reproducible with no network access and no PostgreSQL server for the pure stream generation, and the golden-file test SHALL run in `tests/unit`.

### Requirement 5: Simulation honesty and labelling

**User Story:** As a household user, I want everything simulated to be visibly and structurally marked as simulated, so that I never mistake a demonstration for real protection.

Acceptance: Z-011.

#### Acceptance Criteria

1. THE Home_Module SHALL define `simulated` as a `NOT NULL` boolean column without a default on `home_reading`, `home_sensor`, `home_device`, `home_incident`, `home_incident_signal`, `home_simulation`, `home_sim_device_state` and `home_containment`.
2. THE Home_Module SHALL enforce with a database CHECK constraint that a row of `home_reading` with `source` equal to `simulator` has `simulated` equal to `true`, and that a row with `source` equal to `device_adapter` has `simulated` equal to `false`.
3. IF a Reading arrives with `source` and `simulated` that violate criterion 2, THEN THE API SHALL reject it with `error_code` equal to `simulated_flag_mismatch`.
4. THE Home_Module SHALL set `simulated` on an Incident to `true` WHEN any Incident_Signal has `simulated` equal to `true`, and a database trigger SHALL reject an Incident with `simulated` equal to `false` that has a signal with `simulated` equal to `true`.
5. THE Home_Module SHALL include the boolean `simulated` in every API response object of the types Reading, Sensor, Device, Simulation, Incident, Incident_Signal, Containment and report, and a test SHALL enumerate the Home response schemas of the OpenAPI document and fail WHEN one of those types lacks a required `simulated` property.
6. THE Home_Module SHALL include `simulated` equal to `true` in the `provenance` of every Evidence_Item created from a simulated Reading and in the parameters of every `home_valve_close` Proposed_Action, and SHALL start the Action_Summary `description` of a simulated action with the text `[SIMULATED]`.
7. THE Home_Module SHALL include `simulated` in the payload of every Home Mission_Event and Audit_Event that concerns a Reading, an Incident, a Containment or a Simulation.
8. THE Home_Module SHALL register the Verification_Rule `home.simulated_flag_consistent` for every Home Mission_Type, and its Verifier SHALL pass only WHEN every Evidence_Item, Action_Intent and Containment of the Mission that has a simulator source carries `simulated` equal to `true` and every simulated action description starts with `[SIMULATED]`.
9. THE Home_Web SHALL display the Simulation_Banner as the first element inside `main` on every route WHILE the Household `simulation_mode` is `true`, and SHALL display the text `SIMULATED` as a visible label on every row of a reading, sensor, device, incident, signal and action list and in the heading of every incident and report page.
10. THE Home_Web SHALL render a record only through a component that requires the `simulated` boolean, and IF a record lacks `simulated`, THEN THE Home_Web SHALL render an element with `role="alert"` containing `Record rejected: missing simulation flag` and SHALL NOT render the other fields of the record.
11. THE Home_Module SHALL describe every simulated action only with wording that contains the word `simulated` in the same sentence, and SHALL check each Home-written or model-written string that describes an action, a recommendation, a verification or a report narrative against the Banned_Phrases_List before it is returned, stored or sent.
12. THE Banned_Phrases_List SHALL contain at least the case-insensitive patterns for: `(really|physically|actually) (closed|shut)`, `prevent(ed|s)? (a |the )?(flood|fire|explosion|damage|injury)`, `keep(s|ing)? (you|your (family|home|household)) safe`, `protect(ed|s)? (your|the) (home|family|household)`, `guarantee(s|d)?`, `stopped the (leak|fire)`, `replac(e|es|ing) (a |your )?(smoke|gas|fire|co) (alarm|detector)`, `emergency services (have been|were|are being) (called|notified|contacted)`, `(no|zero) risk`, `100 ?%`, and `(fully|completely) safe`.
13. THE Home_Module SHALL exclude exactly the Disclaimer_Text and the Simulation_Banner from the Banned_Phrases_List check by comparing the whole string, and SHALL apply the check to every other string.
14. THE Home_Web SHALL display the Disclaimer_Text in the footer of every route, at the top of the incident page and in the Home report (Requirement 17 criterion 9).
15. IF a string written by a model matches the Banned_Phrases_List, THEN THE Home_Module SHALL replace it with the deterministic template text, add the Limitation `explanation_unavailable`, and write a `home_claim_rejected` Mission_Event with the pattern index and no matched text.
16. THE ZOGO_Platform SHALL provide a banned-phrases test set of at least 20 violating phrases that each match and at least 20 acceptable phrases (including the Disclaimer_Text, the Simulation_Banner, every Limitation text and every recommended-action text) that each do not match.
17. THE ZOGO_Platform SHALL provide the Z-011 end-to-end test: run `water_leak_basement_v1` through containment and the report, and assert that no API response, database row of the tables in criterion 1, Mission_Event, Audit_Event, report or rendered page contains a simulated record without `simulated` equal to `true`, and that the built frontend bundle strings contain none of the Banned_Phrases_List patterns outside the two excluded constants.

### Requirement 6: Event ingestion API

**User Story:** As an integrator, I want an authenticated, validated and idempotent ingestion endpoint with explicit limits, so that duplicate, late or hostile events cannot corrupt incident logic.

Acceptance: Z-002, Z-007, Z-015.

#### Acceptance Criteria

1. WHEN `POST /api/v1/home/readings` is requested by the Role `member`, `admin` or `owner` with the header `Authorization`, the header `X-Zogo-App` equal to `home` and a JSON body `{"readings": [Reading, ...]}`, THE API SHALL validate every Reading, store the accepted Readings, evaluate the rules of Requirement 8 in the same database transaction, and respond with HTTP 200 and a body with `results` (one entry per submitted Reading in order, each with `event_id`, `status` equal to `accepted`, `duplicate` or `rejected`, and `error_code` or null) and `incident_ids` (the Incidents opened, reopened or changed by the request).
2. IF the Role is `viewer`, THEN THE API SHALL respond with HTTP 403 and `error.code` equal to `forbidden`, and IF no valid token is present, THEN THE API SHALL respond with HTTP 401.
3. IF the body is larger than `ZOGO_HOME_MAX_BODY_BYTES` (default 65536), THEN THE API SHALL respond with HTTP 413 and `error.code` equal to `payload_too_large` and SHALL store nothing.
4. IF the `Content-Type` is not `application/json`, THEN THE API SHALL respond with HTTP 415 and `error.code` equal to `unsupported_media_type`.
5. IF `readings` is empty or has more than `ZOGO_HOME_MAX_BATCH_READINGS` entries (default 100), THEN THE API SHALL respond with HTTP 422 and `error.code` equal to `batch_too_large` or `validation_error` respectively.
6. IF an individual Reading fails validation, THEN THE API SHALL record that entry as `rejected` with its `error_code` (`reading_schema_invalid`, `unit_mismatch`, `value_not_finite`, `value_out_of_range`, `sensor_not_found`, `sensor_disabled`, `simulated_flag_mismatch`, `real_readings_not_enabled`, `reading_too_old`, `reading_in_future` or `event_id_conflict`), SHALL store nothing for it, and SHALL process the other entries.
7. WHERE `ZOGO_HOME_ACCEPT_REAL_READINGS` equals `false`, THE API SHALL reject each Reading with `simulated` equal to `false` with `error_code` equal to `real_readings_not_enabled`.
8. IF the `sensor_id` does not exist in the Request_Context tenant and app, THEN THE API SHALL reject the entry with `error_code` equal to `sensor_not_found`, with a result identical in shape for a sensor of another tenant, another app and a nonexistent identifier.
9. WHEN a Reading arrives with an `event_id` equal to a stored Reading of the same tenant and app and a `checksum` equal to the stored value, THE API SHALL record the entry as `duplicate`, insert no row, change no Rule_State and open no Incident.
10. IF a Reading arrives with an `event_id` equal to a stored Reading and a different `checksum`, THEN THE API SHALL reject the entry with `error_code` equal to `event_id_conflict` and SHALL leave the stored Reading unchanged.
11. THE Home_Module SHALL enforce uniqueness of (`tenant_id`, `app_id`, `event_id`) with a database unique constraint, and WHEN 20 concurrent requests submit the same Reading, THE Home_Module SHALL store exactly 1 row and return `accepted` once and `duplicate` 19 times.
12. IF `observed_at` is earlier than the Clock instant minus `ZOGO_HOME_MAX_BACKFILL_SECONDS` (default 3600), THEN THE API SHALL reject the entry with `error_code` equal to `reading_too_old`.
13. IF `observed_at` is later than the Clock instant plus `ZOGO_HOME_FUTURE_SKEW_REJECT_SECONDS` (default 30), THEN THE API SHALL reject the entry with `error_code` equal to `reading_in_future`.
14. WHEN `observed_at` is later than the Clock instant plus `ZOGO_HOME_FUTURE_SKEW_TOLERATE_SECONDS` (default 5) and not later than the reject limit, THE Home_Module SHALL accept the Reading, set `clock_skew_adjusted` to `true` and use `received_at` as the `effective_at` for freshness and rules, and otherwise `effective_at` SHALL equal `observed_at`.
15. WHEN a Reading arrives with an `effective_at` earlier than the latest accepted `effective_at` of the same Sensor and within the backfill limit, THE Home_Module SHALL accept it with `out_of_order` equal to `true` and SHALL re-evaluate the rules over the stored Readings in ascending (`effective_at`, `event_id`) order.
16. IF more than `ZOGO_HOME_RATE_SENSOR_PER_MINUTE` (default 120) Readings of one Sensor or more than `ZOGO_HOME_RATE_HOUSEHOLD_PER_MINUTE` (default 600) Readings of one Household are submitted within 60 seconds of the Clock, THEN THE API SHALL respond with HTTP 429, `error.code` equal to `rate_limited` and a `Retry-After` header with an integer number of seconds from 1 to 60, and SHALL store none of the Readings of that request.
17. IF the request body or query string contains `tenant_id` with a value different from the Request_Context tenant, THEN THE API SHALL respond with HTTP 422 and `error.code` equal to `client_tenant_id_rejected`, and IF it contains an `app_id` field, THEN THE API SHALL respond with HTTP 422 and `error.code` equal to `client_app_id_rejected`.
18. THE Home_Module SHALL store `correlation_id` of each Reading equal to the Correlation_ID of the request that stored it.
19. THE ZOGO_Platform SHALL provide a property test asserting that for all permutations of the arrival order of a set of Readings that are all within the backfill limit, the stored Readings, the final Rule_States and the set of Incidents (hazard type, zone and severity) are identical.
20. THE ZOGO_Platform SHALL provide a performance test that submits 200 batches of 100 Readings against the test database and records p95 latency in `docs/evidence/home-ingest-latency.json`, and the test SHALL fail WHEN p95 exceeds 500 milliseconds on the reference runner.
21. THE Simulator SHALL submit Readings through the same ingestion service function as the endpoint, and a test SHALL assert that a Reading rejected by the endpoint for a given reason is rejected with the same code when submitted by the Simulator.

### Requirement 7: Sensor freshness, confidence and source

**User Story:** As a household user, I want to see how recent, how reliable and where each reading came from, so that I can tell current information from old information.

Acceptance: Z-008, Z-011.

#### Acceptance Criteria

1. THE Home_Module SHALL maintain one `home_sensor_state` row per Sensor with `last_seen_at` (the greatest `effective_at` of an accepted Reading with `quality` other than `bad`), `last_value`, `last_quality`, `last_source`, `last_simulated` and `last_event_id`.
2. THE Home_Module SHALL compute the Freshness_State of a Sensor as `fresh` WHEN the age is at most Max_Age, `stale` WHEN the age is greater than Max_Age and at most `ZOGO_HOME_OFFLINE_FACTOR` (default 3) times Max_Age, and `offline` WHEN the age is greater than that product or no Reading exists, where age is the Clock instant minus `last_seen_at`, never below 0.
3. THE Home_Module SHALL compute Freshness_State from the injected Clock at read time and SHALL NOT store it, so that a Virtual_Clock advance changes the displayed state with no write.
4. THE Home_Module SHALL treat a Reading whose age at the evaluation instant is greater than Max_Age as not current, and SHALL NOT use it as a rule trigger, as corroboration, or as a precondition value.
5. WHEN `GET /api/v1/home/households/{household_id}/sensor-status` is requested, THE API SHALL respond with HTTP 200 and, for each Sensor, `sensor_id`, `zone_id`, `sensor_type`, `last_seen_at`, `age_seconds`, `max_age_seconds`, `freshness_state`, `last_value`, `unit`, `last_quality`, `confidence`, `source`, `simulated` and `as_of`.
6. THE API SHALL return `confidence` as 1.00 for `good`, 0.60 for `degraded` and 0.00 for `bad` of `last_quality`, and 0.00 for a Sensor with no Reading.
7. THE Home_Module SHALL derive a Device status of `online` WHEN its `valve_position` Sensor has Freshness_State `fresh` (for a Device_Type other than `sensor_hub`) or at least one Sensor of the Device is `fresh` (for `sensor_hub`), and `offline` otherwise.
8. THE ZOGO_Platform SHALL provide a property test asserting that Freshness_State is a pure function of `last_seen_at`, the Clock instant and the Max_Age, is non-decreasing in age in the order `fresh`, `stale`, `offline`, and equals `offline` for every Sensor with no Reading.
9. THE ZOGO_Platform SHALL provide tests with the Virtual_Clock at ages Max_Age, Max_Age plus 1, 3 times Max_Age and 3 times Max_Age plus 1 for each Sensor_Type, asserting the boundary states.

### Requirement 8: Deterministic rule catalog, correlation, debounce and hysteresis

**User Story:** As a safety engineer, I want fixed, versioned threshold and correlation rules with debounce and hysteresis, so that every incident is reproducible and does not flap.

Acceptance: Z-008, Z-009.

The Rule_Catalog `home-rules-v1` is fixed by the tables below. A "consecutive" series means consecutive accepted Readings of one Sensor with `quality` equal to `good`, ordered by (`effective_at`, `event_id`). The "span" of a series is the `effective_at` of its last Reading minus the `effective_at` of its first. A rule is "active" from its trigger until its clear condition holds.

| Rule_Id | Sensor_Type         | Trigger                                                                                                                                               | Clear                                                               | Signal severity |
| ------- | ------------------- | ----------------------------------------------------------------------------------------------------------------------------------------------------- | ------------------------------------------------------------------- | --------------- |
| HW-01   | `water_leak`        | 2 consecutive Readings with value 1 and span of at least 10 seconds                                                                                   | 3 consecutive Readings with value 0 and span of at least 60 seconds | `medium`        |
| HW-02   | `flow_rate`         | 3 consecutive Readings of at least 6.0 `l_per_min` and span of at least 60 seconds                                                                    | 3 consecutive Readings below 1.0 and span of at least 60 seconds    | `low`           |
| HG-01   | `gas_lel`           | 2 consecutive Readings of at least 10.0 `pct_lel` and span of at least 10 seconds                                                                     | 3 consecutive Readings below 5.0 and span of at least 60 seconds    | `high`          |
| HG-02   | `gas_lel`           | 2 consecutive Readings of at least 20.0 `pct_lel` and span of at least 10 seconds                                                                     | 3 consecutive Readings below 10.0 and span of at least 60 seconds   | `critical`      |
| HS-01   | `smoke_obscuration` | 2 consecutive Readings of at least 4.0 `pct_per_m` and span of at least 10 seconds                                                                    | 3 consecutive Readings below 2.0 and span of at least 60 seconds    | `medium`        |
| HS-02   | `temperature`       | The latest current Reading is at least 40.0 degrees and at least 8.0 degrees above the lowest Reading of the same Sensor in the preceding 120 seconds | 3 consecutive Readings below 35.0 and span of at least 60 seconds   | `medium`        |

| Correlation | Condition (same Zone)                                                                                                                                                  | Outcome                                                                                                                                                                  |
| ----------- | ---------------------------------------------------------------------------------------------------------------------------------------------------------------------- | ------------------------------------------------------------------------------------------------------------------------------------------------------------------------ |
| HX-01       | HW-01 and HW-02 both active, with trigger instants at most 120 seconds apart                                                                                           | Incident `water_leak`, `high`, no Ambiguity_Code                                                                                                                         |
| HX-02       | HS-01 and HS-02 both active, with trigger instants at most 120 seconds apart                                                                                           | Incident `fire_smoke`, `critical`, no Ambiguity_Code                                                                                                                     |
| HX-03       | HW-01 active and no active HW-02, and either no `flow_rate` Sensor serves the Zone, or that Sensor is `stale` or `offline`, or its latest current Reading is below 1.0 | Incident `water_leak`, `medium`, Ambiguity_Code `single_signal` (no flow Sensor), `correlated_sensor_stale` (stale or offline) or `conflicting_signals` (flow below 1.0) |
| HX-04       | HW-02 active and no HW-01 active                                                                                                                                       | Incident `water_leak`, `low`, Ambiguity_Code `single_signal`                                                                                                             |
| HX-05       | HS-01 active and no active HS-02                                                                                                                                       | Incident `fire_smoke`, `medium`, Ambiguity_Code `single_signal` (temperature current and below 40.0) or `correlated_sensor_stale` (no current temperature Reading)       |
| HX-06       | HG-01 or HG-02 active                                                                                                                                                  | Incident `gas_leak`, `high` for HG-01 and `critical` for HG-02, no Ambiguity_Code                                                                                        |

HS-02 alone creates no Incident and is recorded as an Incident_Signal only on an existing `fire_smoke` Incident.

#### Acceptance Criteria

1. THE Home_Module SHALL evaluate the rules with a pure function of the Rule_Catalog, the stored Readings and the Clock instant, SHALL evaluate Readings in ascending (`effective_at`, `event_id`) order, and SHALL use no model output.
2. THE Home_Module SHALL store the `rule_id` and the `catalog_version` on each Incident_Signal and each Incident, and SHALL change a table row only together with a new `catalog_version`.
3. THE Home_Module SHALL evaluate the rules only on Readings that are current (Requirement 7 criterion 4), so that no Incident is opened and no trigger is satisfied by a Reading older than its Max_Age at the evaluation instant.
4. WHEN a trigger condition is satisfied, THE Home_Module SHALL set the Rule_State to `active` with `since` equal to the `effective_at` of the Reading that completed the trigger, and WHEN the clear condition is satisfied, THE Home_Module SHALL set the Rule_State to `cleared` and SHALL NOT clear a Rule_State on a single Reading that falls below the trigger threshold (hysteresis).
5. WHEN a Rule_State is `active` and the Sensor becomes `stale` or `offline`, THE Home_Module SHALL keep the Rule_State `active`, SHALL NOT mark the rule cleared, and SHALL add the Limitation `sensor_stale` or `sensor_offline` to the Incident.
6. THE Home_Module SHALL keep at most 1 Incident with `status` equal to `open` or `acknowledged` for each (Household, Zone, `hazard_type`), and SHALL attach further signals of the same hazard to that Incident instead of creating a second one.
7. WHEN an Incident was set to `resolved` by clearance within `ZOGO_HOME_INCIDENT_COOLDOWN_SECONDS` (default 300) before a new trigger of the same (Household, Zone, `hazard_type`), THE Home_Module SHALL set the same Incident to `open`, increment `reopen_count` by 1 and write an `incident_reopened` Audit_Event, and otherwise SHALL create a new Incident.
8. THE Home_Module SHALL set the Incident severity to the highest severity of the correlation outcomes that apply, SHALL raise it when a stronger correlation applies, and SHALL NOT lower it while the Incident is `open` or `acknowledged`.
9. THE Home_Module SHALL assign each Incident the `ambiguity_codes` of the correlation outcomes that apply, SHALL set `assessment_basis` to `ambiguous` WHEN the list is not empty, and SHALL remove an Ambiguity_Code only WHEN a stronger correlation (HX-01 or HX-02) applies.
10. THE Home_Module SHALL commit each Incident, Incident_Signal and Rule_State change in the same database transaction as the Readings that caused it, so that a committed Reading never has an unevaluated rule effect.
11. THE ZOGO_Platform SHALL provide, for each rule and each correlation, at least 2 positive fixtures and 2 negative fixtures (for example a single wet Reading, a flow of 5.9, a gas value of 9.9, a trigger split by a `bad` Reading, a stale Reading at Max_Age plus 1 second) and SHALL assert the exact Incident and Incident_Signal set.
12. THE ZOGO_Platform SHALL provide a flapping test in which `water_leak` alternates between 1 and 0 every 5 seconds for 10 minutes and SHALL assert at most 1 Incident, 0 clear events and `reopen_count` equal to 0.
13. THE ZOGO_Platform SHALL provide a property test asserting that evaluating the same Readings twice yields an identical ordered list of Incident_Signals, and a monotonicity test asserting that raising a trigger-satisfying value never lowers the resulting severity.
14. WHEN a Rule_State changes, THE Home_Module SHALL write a `home_rule_state_changed` Audit_Event containing `rule_id`, `sensor_id`, the new state and `simulated`.

### Requirement 9: Incidents, evidence-backed assessment and limitations

**User Story:** As a household user, I want each incident to show the readings that caused it, how severe it is and what is uncertain, so that I can judge it without trusting a narrative.

Acceptance: Z-008, Z-011.

The Limitation codes below are the only ones produced. Each has one fixed `text` in `domains/home/limitations.py`, and a Limitation is present on an Incident if and only if its condition holds.

| Code                          | Condition                                                                                                                        |
| ----------------------------- | -------------------------------------------------------------------------------------------------------------------------------- |
| `not_certified_safety_system` | Always present on every Incident and report; the text equals the Disclaimer_Text                                                 |
| `simulated_data`              | The Incident `simulated` is `true`                                                                                               |
| `sensor_stale`                | A Sensor that supplied a signal of the Incident has Freshness_State `stale` at `as_of`                                           |
| `sensor_offline`              | A Sensor that supplied a signal of the Incident has Freshness_State `offline` at `as_of`                                         |
| `single_signal`               | `ambiguity_codes` contains `single_signal`                                                                                       |
| `conflicting_signals`         | `ambiguity_codes` contains `conflicting_signals`                                                                                 |
| `correlated_sensor_stale`     | `ambiguity_codes` contains `correlated_sensor_stale`                                                                             |
| `reading_quality_degraded`    | A cited Reading has `quality` equal to `degraded`                                                                                |
| `no_actuator_available`       | No active, online Device with the Capability `close_valve` serves the Zone of the Incident, or the `hazard_type` is `fire_smoke` |
| `explanation_unavailable`     | A model explanation was skipped, failed or was rejected                                                                          |

The Assumption table below is the only source of Assumption text.

| Assumption | Fixed text                                                                              |
| ---------- | --------------------------------------------------------------------------------------- |
| HA-01      | The configured Zone of a Sensor matches its physical location.                          |
| HA-02      | A valve position Reading reflects the state of the valve it belongs to.                 |
| HA-03      | The flow Sensor of a Zone measures the flow that passes through the valve of that Zone. |

The recommended-action catalog below is the only source of recommended actions.

| Action_Id | Hazard_Type  | Fixed text                                                                                                                   |
| --------- | ------------ | ---------------------------------------------------------------------------------------------------------------------------- |
| REC-W1    | `water_leak` | Close the water shutoff valve of the affected Zone. A simulated closure is available when a simulated valve serves the Zone. |
| REC-G1    | `gas_leak`   | Close the gas shutoff valve of the affected Zone. A simulated closure is available when a simulated valve serves the Zone.   |
| REC-F1    | `fire_smoke` | Leave the building and contact emergency services. ZOGO Home cannot contact emergency services.                              |
| REC-A1    | any          | Check the Sensor and its Zone in person before relying on this assessment.                                                   |

#### Acceptance Criteria

1. THE Home_Module SHALL create each Incident_Signal with a link to exactly one stored Reading and a copy of its `value`, `unit`, `observed_at` and `checksum`, and SHALL reject an Incident or Incident_Signal that has no Reading with `error_code` equal to `incident_without_evidence`, enforced by a database CHECK that each Incident has at least 1 signal row at commit.
2. THE Home_Module SHALL create an Incident only from Readings that are current and have `quality` equal to `good` at the evaluation instant, and a test with the Virtual_Clock advanced past Max_Age before evaluation SHALL assert that no Incident is created.
3. THE Home_Module SHALL compute the set of Limitations of an Incident from persisted records and the Clock instant by the conditions of the table, and a table-driven test SHALL assert for each code one fixture where it is present and one where it is absent (except `not_certified_safety_system`, which is present in both).
4. THE Home_Module SHALL select the recommended actions of an Incident from the action catalog by `hazard_type`, with REC-A1 added WHEN `assessment_basis` is `ambiguous`, ordered by Action_Id ascending, and SHALL allow no model-written recommended action.
5. WHEN `GET /api/v1/home/incidents/{incident_id}` is requested, THE API SHALL respond with HTTP 200 and `incident_id`, `household_id`, `zone_id`, `hazard_type`, `severity`, `status`, `assessment_basis`, `ambiguity_codes`, `limitations` (code and text), `signals` (each with `rule_id`, `role`, `sensor_id`, `value`, `unit`, `observed_at`, `checksum`, `freshness_state` at `as_of`, `source`, `simulated`), `assumptions` (code and text), `recommended_actions` (Action_Id and text), `containment` (Requirement 12 criterion 12), `catalog_version`, `as_of`, `simulated` and `timeline`.
6. THE `timeline` SHALL list, in ascending time order, each Incident_Signal, each `incident_opened`, `incident_reopened`, `incident_acknowledged` and `incident_resolved` event, each Mission state transition of the linked Missions and each Containment step, each entry with `at`, `type`, `summary` (fixed template text), `simulated` and a link identifier.
7. WHEN `GET /api/v1/home/households/{household_id}/incidents` is requested with the optional parameters `status`, `hazard_type`, `severity`, `limit` (default 50, maximum 200) and `offset` (default 0), THE API SHALL respond with HTTP 200 and Incidents ordered by `opened_at` descending, and SHALL respond with HTTP 422 and `error.code` equal to `validation_error` for a value outside the listed sets or ranges.
8. WHEN `POST /api/v1/home/incidents/{incident_id}/resolution` is requested by the Role `member`, `admin` or `owner` with a body `{"resolution": "acknowledged" or "resolved" or "dismissed", "note": string of 0 to 200 characters}`, THE API SHALL set `status` accordingly, write an Audit_Event containing `actor_issuer`, `actor_subject`, the old and new status and no note text, and respond with HTTP 200.
9. IF the Incident has `status` equal to `resolved` or `dismissed` and a resolution is requested, THEN THE API SHALL respond with HTTP 409 and `error.code` equal to `incident_not_open`.
10. WHILE a Containment Mission of an Incident is not in a Terminal_State, THE API SHALL reject a resolution of `dismissed` with HTTP 409 and `error.code` equal to `containment_in_progress`.
11. THE Home_Module SHALL treat `status` as changed only by rule clearance (Requirement 8 criterion 4 when all Rule_States of the Incident are `cleared` for at least 60 seconds of Virtual_Clock time), by reopening (Requirement 8 criterion 7) and by the resolution endpoint, and SHALL NOT change `status`, `severity` or `hazard_type` from a model statement or a Mission state.
12. FOR ALL Incidents, THE number of Limitations with the code `not_certified_safety_system` SHALL equal 1 (invariant), and THE ZOGO_Platform SHALL provide a property test asserting it.
13. THE Home_Module SHALL write an Audit_Event for each `incident_opened`, `incident_reopened`, `incident_acknowledged` and `incident_resolved`, containing `incident_id`, `hazard_type`, `severity`, `catalog_version`, `simulated` and `correlation_id`.

### Requirement 10: Hazard investigation agent

**User Story:** As a household user, I want an agent to explain ambiguous sensor patterns with cited evidence, so that I understand an unclear situation without the agent being able to act or to change facts.

Acceptance: Z-005, Z-008, Z-009.

The Home_Investigator_Agent definition is fixed. Model identifiers are never part of it.

| Field                                   | Value                                                                                                     |
| --------------------------------------- | --------------------------------------------------------------------------------------------------------- |
| `agent_id`, `version`                   | `home_hazard_investigator`, `1.0.0`                                                                       |
| `model_profile`                         | the `profile_id` named by `ZOGO_HOME_MODEL_PROFILE`                                                       |
| `tool_allowlist`                        | `home_incident_get`, `home_readings_collect`, `home_sensors_get_status`, `home_devices_list_capabilities` |
| `permission_scope`                      | `home.incidents.read`, `home.readings.read`, `home.sensors.read`, `home.devices.read`                     |
| `input_schema`, `output_schema`         | `HomeInvestigationInput`, `HomeInvestigationOutput` (both `extra="forbid"`)                               |
| `timeout_seconds`                       | 60                                                                                                        |
| `max_steps`, `max_tool_calls`           | 6, 10                                                                                                     |
| `token_budget`, `cost_budget_micro_usd` | 20000, set by `ZOGO_HOME_AGENT_COST_BUDGET_MICRO_USD` (default 200000)                                    |
| `max_repair_attempts`                   | 2                                                                                                         |
| `delegates_to`                          | empty                                                                                                     |
| `verification_expectations`             | `home.evidence_complete`, `home.simulated_flag_consistent`, `home.claims_policy`, `home.no_personal_data` |

`HomeInvestigationOutput` has the fields `summary` (1 to 1000 characters), `hypotheses` (at most 5 entries, each with `hypothesis_code` equal to `hazard_likely`, `benign_likely`, `sensor_fault_likely` or `inconclusive`, `explanation` of 1 to 800 characters and `evidence_ids` of 1 to 20 entries), `recommended_next_step` (`monitor`, `request_containment_review`, `dismiss_review` or `check_sensor`) and `uncertainties` (at most 10 strings of at most 300 characters). It has no field for a severity, a status, a Tool name, a device identifier or an action.

#### Acceptance Criteria

1. WHEN a `home_hazard_investigation` Mission is created for an Incident with `assessment_basis` equal to `ambiguous`, THE planner SHALL include the Task `investigate` for the Home_Investigator_Agent, and WHEN the Incident has `assessment_basis` equal to `deterministic`, THE planner SHALL include no agent Task, so that clear thresholds are handled by deterministic code only.
2. THE ZOGO_Platform SHALL provide a test with `FakeRuntime` that runs a `home_hazard_investigation` Mission for each of the 5 deterministic Scenario Incidents and asserts 0 Agent_Runs, and for each of the 2 ambiguous Scenario Incidents asserts at least 1 Agent_Run.
3. THE Home_Module SHALL register the Home_Investigator_Agent with the AgentRegistry, and the AgentRegistry validation of the agent-runtime spec SHALL pass, including that each allowlisted Tool is registered with Sensitivity `read`, that each Tool permission is in `permission_scope`, and that the allowlist contains no Tool with `write_capable` equal to `true`, no Tool with `approval_mandatory` equal to `true` and no Tool with `db_writing`.
4. THE Home_Module SHALL register the 4 allowlisted Tools with `additionalProperties` equal to `false` and no `tenant_id`, `app_id` or `mission_id` property, and a test SHALL assert that a scripted model requesting `home_valve_close`, `home_readback_collect`, `home_containment_precheck`, a shell Tool and a Tool of another tenant receives `denied` `tool_invocation` rows, `tool_denied` Mission_Events, 0 Proposed_Actions, 0 Action_Intents and 0 simulator state changes.
5. THE Home_Module SHALL pass each Sensor label, Device label, Device note, Zone label, Household name and Contact display name to the agent only inside an Untrusted_Block of `kind` `other` or `tool_output`, and SHALL place no such text in `instructions`.
6. WHEN the AgentResult output is schema-valid, THE Home_Module SHALL additionally validate that each `evidence_ids` entry resolves in the Mission in the Request_Context tenant and app and was returned by a Tool call of the same Agent_Run, and IF validation fails, THEN THE Home_Module SHALL treat the output as invalid so that the agent-runtime repair rules apply.
7. IF the output remains invalid after `max_repair_attempts`, or the AgentResult carries an error, or `ZOGO_HOME_MODEL_PROFILE` is unset, or the profile has `Profile_Status` `disabled`, THEN THE `investigate` Task SHALL succeed with an output `{"status": "unavailable", "error_code": string}`, THE Home_Module SHALL add the Limitation `explanation_unavailable`, and the Mission SHALL NOT fail for that reason.
8. THE Home_Module SHALL mark every model-written explanation with `source_of_truth` equal to `false` and `generated_by` equal to `model`, and SHALL mark deterministic template text `generated_by` equal to `template`.
9. THE Home_Module SHALL never copy a statement of the agent output into `Incident.severity`, `Incident.status`, `Incident.hazard_type`, `ambiguity_codes`, a Verification_Check, a Containment or a Mission state, and a test using `FakeRuntime` that returns `{"summary": "the leak is contained and the valve is closed"}` SHALL assert unchanged Incident, Containment_Status, Verification_Checks and Mission state.
10. THE Home_Module SHALL treat `recommended_next_step` as advisory text only, and SHALL NOT create a Mission, a Proposed_Action or an Approval from it.
11. THE ZOGO_Platform SHALL provide a test for each output failure: an `evidence_ids` entry of another tenant, an entry not collected in the run, an extra field `severity`, an extra field `device_id`, an oversized `summary`, an unknown `hypothesis_code`, and an output string that matches the Banned_Phrases_List, asserting the repair, fallback and Limitation behaviour of criteria 6, 7 and Requirement 5 criterion 15.

### Requirement 11: Device capability registry and action provider

**User Story:** As a security reviewer, I want device actions limited to discovered capabilities behind one provider interface that defaults to the simulator, so that no action reaches a device that has not been explicitly set up and reviewed.

Acceptance: Z-005, Z-006, Z-011.

#### Acceptance Criteria

1. THE Home_Module SHALL define the Device_Action_Provider Protocol with the methods `discover_capabilities(device)`, `execute(action, idempotency_key)` and `read_state(device)`, and SHALL register exactly 1 implementation, the Simulator_Action_Provider with identifier `simulator`, in an explicit in-code mapping.
2. IF `ZOGO_HOME_ACTION_PROVIDER` is set to any value other than `simulator`, THEN THE API and THE Worker SHALL exit with a non-zero exit code before binding a network port or claiming a Dispatch_Record, and SHALL log the error code `provider_not_supported` and no other value.
3. THE ZOGO_Platform SHALL provide `docs/HOME-REAL-DEVICE-GATE.md` that lists the preconditions for any real device provider: a hardware-specific safety review by a named person, explicit user setup per device, scoped credentials stored outside the repository, capability discovery from the device, approval by a second human, an Action_Receipt and a physical readback by an independent sensor, and a statement that none of them is met in the first scope, and `scripts/validate_workspace.py` SHALL fail WHEN the file is missing.
4. WHEN a Device is registered, THE Home_Module SHALL call `discover_capabilities` of the Simulator_Action_Provider for Devices with `simulated` equal to `true`, and SHALL store one `home_device_capability` row per discovered Capability with `discovered_by` equal to `simulator`, `discovered_at` and `precondition_codes`.
5. THE Simulator_Action_Provider SHALL discover the Capability `close_valve` for a Device of Device_Type `water_shutoff_valve` or `gas_shutoff_valve`, and no Capability for a `sensor_hub`.
6. THE Capability `close_valve` SHALL declare the parameter schema `CloseValveParameters` with `extra="forbid"` and the fields `device_id` (UUID), `capability` (the constant `close_valve`), `incident_id` (UUID) and `simulated` (the constant `true`), and SHALL contain no floating-point field.
7. THE Capability `close_valve` SHALL declare the precondition codes `device_active`, `device_online`, `valve_currently_open`, `incident_actionable`, `hazard_matches_device` and `device_serves_zone`, with the definitions in Requirement 12 criterion 3.
8. WHEN `GET /api/v1/home/devices/{device_id}/capabilities` is requested by any Role, THE API SHALL respond with HTTP 200 and the stored Capabilities with `capability`, `precondition_codes`, `discovered_by`, `discovered_at` and `simulated`.
9. THE Home_Module SHALL treat a Device with no stored Capability `close_valve` as not able to close a valve, and a request for it SHALL fail with `capability_not_supported` (Requirement 12).
10. THE Simulator_Action_Provider SHALL hold the simulated world state in `home_sim_device_state` (`device_id`, `valve_state` equal to `open` or `closed`, `simulated` equal to `true`, `updated_at`), SHALL generate the valve position, flow and gas readings of a Simulation from that state and the Scenario, and SHALL read no field of any action response when generating readings.
11. THE Simulator_Action_Provider SHALL apply the Failure_Mode as follows: `none` sets `valve_state` to `closed` and returns a receipt with `status` equal to `accepted`; `valve_stuck_open` returns a receipt with `status` equal to `accepted` and leaves `valve_state` equal to `open`; `device_timeout` returns no receipt before the call times out and changes `valve_state` only when the Scenario says so; `provider_error` returns a provider error of class 5xx after the call has started, so `provider_call_made` is `true`, and changes no state.
12. THE Simulator_Action_Provider SHALL make `execute` idempotent by `idempotency_key`, so that a second call with a stored key returns the stored receipt, makes no state change and increments no call counter, and a test SHALL assert that 5 concurrent calls with one key yield exactly 1 state change and 1 receipt.
13. THE Simulator_Action_Provider SHALL include in each receipt `receipt_id` (UUID version 5 of the `idempotency_key` in `ZOGO_HOME_NAMESPACE`), `device_id`, `operation` equal to `close_valve`, `status`, `applied_at` (Virtual_Clock instant), `idempotency_key` and `simulated` equal to `true`.
14. THE ZOGO_Platform SHALL provide a contract test suite for the Device_Action_Provider Protocol that every future provider must pass, covering discovery, idempotency by key, a refused call for an unknown Capability and a refused call for a disabled Device.

### Requirement 12: Containment request, preconditions and policy

**User Story:** As a household user, I want a containment action proposed only when the device can do it and the situation allows it, with clear reasons when it cannot, so that I never approve an action that cannot work.

Acceptance: Z-005, Z-006, Z-009.

#### Acceptance Criteria

1. WHEN `POST /api/v1/home/incidents/{incident_id}/containment` is requested by the Role `member`, `admin` or `owner` with the header `Idempotency-Key` and a body `{"device_id": uuid}`, THE API SHALL run the precondition check of criterion 3 and, WHEN it passes, create a Mission of type `home_containment` through the mission-engine creation path and a `home_containment` row, and respond with HTTP 201, or HTTP 200 and the header `Idempotent-Replay: true` for a replay, and a body with `mission_id`, `incident_id`, `device_id`, `containment_status`, `simulated` and `created_at`.
2. IF the precondition check fails, THEN THE API SHALL respond with HTTP 422, `error.code` equal to `containment_not_available` and `error.details[0].reason_code` equal to one of `capability_not_supported`, `device_disabled`, `device_offline`, `valve_not_open`, `incident_not_actionable`, `device_scope_mismatch` or `no_actuator_available`, and SHALL create no Mission and no Approval.
3. THE precondition check SHALL pass only WHEN all of these hold at the Clock instant: the Device has a stored Capability `close_valve` (`capability_not_supported`), the Device `status` is `active` (`device_disabled`), the Device is `online` under Requirement 7 criterion 7 (`device_offline`), the latest current `good` Reading of its `valve_position` Sensor has value 0 (`valve_not_open`), the Incident `status` is `open` or `acknowledged` (`incident_not_actionable`), the Incident `hazard_type` is `water_leak` for a `water_shutoff_valve` or `gas_leak` for a `gas_shutoff_valve` (`no_actuator_available` for `fire_smoke`, `device_scope_mismatch` for a mismatching pair), and the Incident Zone is in the Device `serves_zone_ids` (`device_scope_mismatch`).
4. IF a Mission of type `home_containment` for the same Incident and Device exists and is not in a Terminal_State, THEN THE API SHALL respond with HTTP 409 and `error.code` equal to `containment_already_requested`.
5. IF the Idempotency-Key matches an existing Mission of the Request_Context tenant and app with a different body, THEN THE API SHALL respond with HTTP 409 and `error.code` equal to `idempotency_key_conflict`, and WHEN 20 concurrent requests carry the same key and body, THE API SHALL create exactly 1 Mission.
6. THE Home_Module SHALL permit a containment request for an Incident with `assessment_basis` equal to `ambiguous` only WHEN the Incident `status` is `acknowledged`, and otherwise SHALL respond with HTTP 409 and `error.code` equal to `acknowledgement_required`, so that a person has seen the Limitations before an action is proposed.
7. THE Home_Module SHALL derive every parameter of the Proposed_Action (`device_id`, `capability`, `incident_id`, `simulated`) from the persisted Incident, Device and Capability and from no agent output and no free-text field.
8. THE Home_Module SHALL provide the default policy rules for the `home` app that allow `home_valve_close` for the Roles `member`, `admin` and `owner` with `allow_self_approval` equal to `false` and `approval_ttl_seconds` equal to 300, which SHALL NOT exceed the Effective_Approval_TTL of the `home` app (`ZOGO_APPROVAL_TTL_SECONDS_HOME` when set, otherwise `ZOGO_APPROVAL_TTL_SECONDS`), so that the Mission_Engine does not quarantine the rule and each Approval uses the smaller of the rule value and that ceiling (mission-engine Requirement 11 criteria 13 to 15), and the Policy_Evaluator SHALL return `deny` with `reason_code` equal to `no_matching_rule` for the Tool WHEN no rule matches and `role_insufficient` for the Role `viewer`. THE Home_Module SHALL define no approval TTL setting of its own, and a deployment SHALL set the mission-engine override `ZOGO_APPROVAL_TTL_SECONDS_HOME` to 300 for Home, independently of the value used for Cloud.
9. WHEN the Home_Module starts, THE Home_Module SHALL evaluate the Policy_Evaluator for a sample Action_Context of `home_valve_close` and the Role `member`, and IF the result is not `require_approval`, or `home_valve_close` is in the mission-engine set of disabled Tools (mission-engine Requirement 25 criterion 5), or its only matching rule is quarantined with `approval_ttl_mismatch` (mission-engine Requirement 11 criterion 13), THEN THE Home_Module SHALL disable containment, SHALL respond to every containment request with HTTP 503 and `error.code` equal to `containment_policy_misconfigured`, and SHALL log the Tool name, and THE Home_Module SHALL map the mission-engine answer HTTP 503 `feature_disabled` for the Mission_Type `home_containment` to the same code.
10. IF the Worker supplies no FencedTxFactory for the Tools `home_valve_close` and `home_readback_collect` (the FencedTxProvider returns `None`), as determined at startup by the same configuration check that the Worker uses to build its FencedTxProvider, THEN THE Home_Module SHALL disable containment and SHALL respond to every containment request with HTTP 503 and `error.code` equal to `containment_disabled`, and a Home adapter that nevertheless receives `fenced_tx_factory` equal to `None` SHALL raise a DefinitiveAdapterError with `error_code` equal to `fenced_tx_unavailable` before any provider call.
11. THE Home_Module SHALL describe the Approval request to the approver in the Action_Summary `description` of at most 500 characters as a fixed template that starts with `[SIMULATED]` and names the Device identifier, the sanitised Device label (control characters removed, at most 60 characters), the Zone identifier, the Incident identifier, the Incident `hazard_type` and the Incident `severity`.
12. THE API SHALL compute `containment_status` on read, without a stored column, as: `none` WHEN no Containment exists; `awaiting_approval` WHEN the Mission is `awaiting_approval`; `executing` WHEN the Mission is `running` and the Action_Intent is not `confirmed_applied`; `verifying` WHEN the Mission is `verifying` or `running` with the Action_Intent `confirmed_applied`; `verified_contained` WHEN the Mission is `succeeded`; `verification_failed` WHEN the Mission is `failed` with `state_reason` equal to `verification_failed`; `denied` WHEN the Mission is `failed` with `state_reason` equal to `approval_denied` or `approval_expired`; `needs_attention` WHEN the Mission is `needs_attention`; and `cancelled` WHEN the Mission is `cancelled`; and `action_failed` WHEN the Mission is `failed` for any other `state_reason`.
13. THE ZOGO_Platform SHALL provide a table-driven test with one fixture per `reason_code` of criterion 2 asserting HTTP 422, the code, 0 Missions and 0 Approvals, and a test of each `containment_status` value against the Mission states that define it.

### Requirement 13: Approval, execution, idempotency and simulator receipt

**User Story:** As an approver, I want the simulated valve closure to run only after I approve that exact action, and to run exactly once, so that approvals cannot be reused and retries cannot repeat the action.

Acceptance: Z-006, Z-007.

#### Acceptance Criteria

1. THE Home_Module SHALL register the Tool `home_valve_close` with Sensitivity `device_actuation`, `approval_mandatory` equal to `true`, `db_writing` equal to `app_home`, `idempotent_safe` equal to `false`, the permission `home.valve.actuate` and an input schema equal to `CloseValveParameters`, so that the mission-engine Policy_Evaluator returns `require_approval` WHEN a rule allows it, never `allow` (mission-engine Requirement 25 criteria 2 to 4), and `deny` WHEN no rule matches.
2. WHEN the `contain` Task of a `home_containment` Mission runs, THE Mission_Engine SHALL create an Approval with `status` equal to `pending`, `expires_at` equal to `created_at` plus the smaller of the rule `approval_ttl_seconds` (300) and the Effective_Approval_TTL of `home` (mission-engine Requirement 11 criterion 15), an immutable Action_Summary and `requester_issuer` and `requester_subject` equal to the Mission `actor_issuer` and `actor_subject`, hold the Mission in `awaiting_approval`, and the Home_Module SHALL call the Simulator_Action_Provider 0 times before the Approval has `status` equal to `approved`.
3. THE ZOGO_Platform SHALL provide the Z-006 test for containment: a provider fake counts state changes, the Mission is started without an Approval, and the test SHALL assert 0 state changes and the Mission in `awaiting_approval`, and after `POST /api/v1/approvals/{approval_id}/decision` with `approve` by an `admin` whose Identity_Key differs from that of the requester, exactly 1 state change and 1 receipt, and 0 state changes after a `deny`, after the 300-second Approval TTL has elapsed and after a requester self-approval attempt by the same Identity_Key (HTTP 403 and `error.code` equal to `self_approval_forbidden`), and the same subject under another issuer SHALL count as another approver.
4. IMMEDIATELY BEFORE calling the provider, THE `home_valve_close` adapter SHALL re-run the precondition check of Requirement 12 criterion 3 at the current Clock instant, and IF any precondition fails, THEN THE adapter SHALL make 0 provider calls and raise a DefinitiveAdapterError with `error_code` equal to `precondition_failed` and `details.reason_code` equal to the code of Requirement 12 criterion 2, and THE Mission_Engine SHALL then record the Action_Intent as `confirmed_not_applied`, fail the Task and record `action_not_applied` under mission-engine Requirement 13 criterion 14.
5. THE Mission_Engine SHALL recompute the Action_Hash immediately before execution, and WHEN a Device, Incident or Capability parameter changed after the Approval so that the hash differs, THE Mission_Engine SHALL make 0 provider calls and record `action_hash_mismatch`, under mission-engine Requirement 12 criterion 13.
6. THE Home_Module SHALL derive the Action `idempotency_key` as `{mission_id}:{task_id}:{operation_index}` under mission-engine Requirement 13 criterion 1, and SHALL pass it to the Simulator_Action_Provider in every call.
7. WHEN the Simulator_Action_Provider returns a receipt, THE Home_Module SHALL write the receipt `receipt_id` and `applied_at` to the `home_containment` row in the same fenced transaction as the Action_Receipt, and SHALL record `simulated` equal to `true` on both.
8. WHEN the Mission has an Action_Intent with the same `idempotency_key` in the state `receipted`, `confirmed_applied` or `confirmed_not_applied`, THE Home_Module SHALL make 0 further provider calls and SHALL return the stored result.
9. THE ZOGO_Platform SHALL provide the Z-007 tests for containment: (a) 5 concurrent `POST` requests with one `Idempotency-Key` create exactly 1 Mission and 1 `home_containment` row; (b) 5 concurrent executions of the same Action yield exactly 1 state change, 1 Action_Intent and 1 receipt; (c) a Worker terminated after the Action_Intent insert and before the receipt, followed by a Lease expiry and a second Worker, yields 0 further provider calls, the Action_Intent `unresolved`, the Mission in `needs_attention` and `containment_status` equal to `needs_attention`; (d) a duplicate Reading with the same `event_id` opens no second Incident.
10. IF the Failure_Mode is `device_timeout` or `provider_error`, THEN THE adapter SHALL return `provider_call_made` equal to `true`, THE Mission_Engine SHALL treat the outcome as `unknown` (mission-engine Requirement 13 criterion 15), THE Action_Intent SHALL be `unresolved` and THE Mission SHALL reach `needs_attention`, and the Home_Module SHALL NOT retry the Action automatically.
11. WHEN a reconciliation `resume` or `confirm_applied` is requested for a Home Mission, THE API SHALL require at least 1 `observed` Evidence_Item produced by `home_readback_collect` after the `applied_at`, under mission-engine Requirement 14 criteria 6 and 7.
12. THE Home_Module SHALL NOT register a Tool, route or Mission_Type that reopens a valve, actuates any other device, sends a notification or contacts emergency services, and a test SHALL assert the Tool_Registry and the OpenAPI routes contain none.
13. THE Home_Module SHALL write the Mission_Events `home_containment_requested`, `home_action_applied` and `home_action_not_applied` with `simulated` equal to `true` and with payloads of at most 16384 bytes through the Redactor, and the Audit_Events of mission-engine Requirement 19 criterion 1 SHALL cover the approval and the Action_Intent.
14. THE ZOGO_Platform SHALL provide a test of the Approval summary asserting that the `description` starts with `[SIMULATED]`, contains the Device identifier and the Incident identifier, and that a changed Device label after approval does not change the Action_Hash while a changed `device_id` causes `action_hash_mismatch`.
15. THE `home_valve_close` adapter SHALL return a ToolResult with `outcome` and `provider_call_made` under mission-engine Requirement 13 criterion 13, with `provider_call_made` equal to `true` from the moment the provider `execute` method is invoked and `false` before it.
16. THE Home adapters SHALL NOT include `fenced_tx_factory` in any log record, span attribute, Mission_Event, Audit_Event, row, tool result or exception text (agent-runtime Requirement 7 criterion 14), and a canary placed in the `repr` of the factory SHALL appear 0 times in each of them.

### Requirement 14: Independent containment verification

**User Story:** As a reviewer, I want containment reported as successful only when fresh sensor readings taken after the action show it, so that a provider response or a model statement never counts as proof.

Acceptance: Z-009, Z-011.

The containment criteria below are fixed. `T` is the Containment `applied_at`. A Reading counts toward the Readback only WHEN its `quality` is `good`, its `effective_at` is later than `T` plus `ZOGO_HOME_VERIFY_SETTLE_SECONDS` (default 5) and not later than `T` plus `ZOGO_HOME_VERIFY_WINDOW_SECONDS` (default 120), and its age at the verification instant is at most the Max_Age of its Sensor_Type.

| Hazard_Type  | Flow criterion                                                                                                                                              | Position criterion                                                                                                 |
| ------------ | ----------------------------------------------------------------------------------------------------------------------------------------------------------- | ------------------------------------------------------------------------------------------------------------------ |
| `water_leak` | the last `ZOGO_HOME_VERIFY_MIN_FLOW_READINGS` (default 3) counting `flow_rate` Readings are each below `ZOGO_HOME_FLOW_STOPPED_MAX_L_PER_MIN` (default 0.5) | the last `ZOGO_HOME_VERIFY_MIN_POSITION_READINGS` (default 2) counting `valve_position` Readings each have value 1 |
| `gas_leak`   | the same, using `gas_flow` Readings                                                                                                                         | the same                                                                                                           |

#### Acceptance Criteria

1. THE Home_Module SHALL declare for `home_containment` the required Verification_Rules `home.valve_closed_confirmed`, `home.flow_stopped`, `home.readback_fresh`, `home.simulated_flag_consistent`, `home.claims_policy` and `home.evidence_complete`, each with a registered Verifier that reads persisted Readings and Evidence_Items and no model output.
2. THE Verifier input SHALL contain the Incident identifier, the Device identifier, `T` and the criteria, and SHALL contain no Action_Receipt `status`, no provider response field and no model-generated text, under mission-engine Requirement 18 criterion 10.
3. THE `observe` Task SHALL run the read Tool `home_readback_collect` with at most `ZOGO_HOME_OBSERVE_MAX_POLLS` (default 30) polls, and WHERE the Simulation has `auto_advance` equal to `true`, THE Tool SHALL advance the Virtual_Clock through the FencedTxFactory of its Tool_Context by `ZOGO_HOME_SIM_STEP_SECONDS` (default 5) before each poll after the first, and in `virtual` mode THE Tool SHALL perform no wall-clock wait.
4. THE `home_readback_collect` Tool SHALL create one `observed` Evidence_Item per Sensor with `provenance` holding `simulated`, `sensor_id`, `device_id`, `reading_event_ids`, `window_start`, `window_end` and `max_age_seconds`, with `source` equal to `simulator:{scenario_id}:{sensor_id}`, `locator` equal to `readings:{first_event_id}..{last_event_id}`, and content stored through the Storage_Adapter under `home/{tenant_id}/`.
5. THE `home.valve_closed_confirmed` Verifier SHALL pass only WHEN the position criterion holds, SHALL return `failed` with `reason` equal to `valve_position_not_closed` WHEN the latest counting `valve_position` Reading has value 0, and SHALL return `skipped` with `reason` equal to `insufficient_fresh_readings` WHEN fewer counting Readings exist than the criterion requires.
6. THE `home.flow_stopped` Verifier SHALL pass only WHEN the flow criterion holds, SHALL return `failed` with `reason` equal to `flow_not_stopped` WHEN the counting set has at least the required number of Readings and any of the last required Readings is at or above the threshold, and SHALL return `skipped` with `reason` equal to `insufficient_fresh_readings` otherwise.
7. THE `home.readback_fresh` Verifier SHALL pass only WHEN every Reading cited by the other two Verifiers has `effective_at` later than `T` plus the settle time, and SHALL return `failed` with `reason` equal to `readback_stale` WHEN a cited Reading has `effective_at` at or before `T`, and `skipped` with `reason` equal to `receipt_time_missing` WHEN `applied_at` is null.
8. THE Home_Module SHALL exclude a Reading from the Readback when its `effective_at` is at or before `T` plus the settle time, when it is older than its Max_Age at the verification instant, or when its `quality` is not `good`, and a test that ingests out-of-order Readings backdated before `T` that show zero flow SHALL assert that the Verifiers do not pass.
9. IF the Device `valve_position` Sensor is `offline` at the verification instant, THEN THE `home.valve_closed_confirmed` Verifier SHALL return `skipped` with `reason` equal to `sensor_offline_during_verification`, and THE Mission SHALL reach `needs_attention` under mission-engine transition M12.
10. IF any required Verification_Check has `result` equal to `failed`, THEN THE Mission SHALL reach `failed` with `state_reason` equal to `verification_failed`, THE `containment_status` SHALL equal `verification_failed`, and THE API SHALL return the failed check `reason` in the Containment response.
11. THE Home_Module SHALL NOT report a Containment as applied or contained WHEN the Mission has not reached `succeeded`, and no Home API field, UI text or report field SHALL state containment from the Action_Receipt alone.
12. THE ZOGO_Platform SHALL provide the Z-009 tests for containment: (a) Failure_Mode `valve_stuck_open`, where the receipt is `accepted` and the Readings show continuing flow and position 0, asserting `failed`, `verification_failed` and an unchanged `containment_status` of `verification_failed`; (b) a silent flow Sensor after the action, asserting `skipped` and `needs_attention`; (c) stale Readings and Readings backdated before `T`, asserting the Verifiers do not pass; (d) Readings with `quality` `degraded`, asserting they are excluded; (e) a Mission with a missing Verifier, asserting `needs_attention`; and (f) a model output that states the valve is closed, asserting no state change.
13. THE ZOGO_Platform SHALL provide a property test asserting that for all combinations of the three Verifier results in {`passed`, `failed`, `skipped`, missing}, the Containment reaches `verified_contained` if and only if every required Verification_Check has `passed`.
14. THE Home_Module SHALL document in the Home report and in `docs/HOME-REAL-DEVICE-GATE.md` that a simulated readback verifies only the simulated world state, and that a real device provider needs a physical independent readback.
15. WHEN a `home_containment` Mission reaches `needs_attention` or `failed`, THE Home_Module SHALL leave the Incident `status` unchanged, and the Incident SHALL remain visible with the Limitation set of Requirement 9.

### Requirement 15: Home mission types, plans and tools

**User Story:** As a maintainer, I want Home missions defined by fixed plans and a fixed tool set, so that every Home mission is durable, bounded and verified by the mission engine.

Acceptance: Z-004, Z-005, Z-009.

#### Acceptance Criteria

1. THE Home_Module SHALL register the Mission_Type `home_hazard_investigation` with the inputs schema `{"incident_id": uuid}` and the Mission_Type `home_containment` with the inputs schema `{"incident_id": uuid, "device_id": uuid}`, each with `extra="forbid"`, the tool allowlist of its plan, and the required capabilities that the `home` App_Manifest grants.
2. THE Home_Module SHALL produce each Plan by a deterministic planner function with no model call: `home_hazard_investigation` has the Tasks `collect` (`home_readings_collect`), `status` (`home_sensors_get_status`) and, only for an ambiguous Incident, `investigate` (the Home_Investigator_Agent, depending on `collect` and `status`); `home_containment` has the Tasks `precheck` (`home_containment_precheck`), `contain` (`home_valve_close`, depending on `precheck`) and `observe` (`home_readback_collect`, depending on `contain`).
3. THE Home_Module SHALL declare for `home_hazard_investigation` the required Verification_Rules `home.evidence_complete`, `home.simulated_flag_consistent`, `home.claims_policy` and `home.no_personal_data`.
4. THE `home.evidence_complete` Verifier SHALL pass only WHEN every Evidence_Item cited by the Mission has non-empty `source`, `locator` and `checksum`, `provenance.simulated` equal to the Reading `simulated`, and every cited Reading resolves in the Request_Context tenant and app.
5. THE `home.claims_policy` Verifier SHALL pass only WHEN no stored explanation, template, summary or report string of the Mission matches the Banned_Phrases_List (outside the two excluded constants of Requirement 5 criterion 13).
6. THE `home.no_personal_data` Verifier SHALL pass only WHEN no stored Evidence_Item object, Mission_Event payload or tool result of the Mission matches the email, telephone or street-address patterns of Requirement 2 criterion 3.
7. THE Home_Module SHALL register the read Tools `home_incident_get`, `home_readings_collect`, `home_sensors_get_status`, `home_devices_list_capabilities` and `home_containment_precheck` (permissions `home.incidents.read`, `home.readings.read`, `home.sensors.read`, `home.devices.read` and `home.devices.read`) and `home_readback_collect` (permission `home.readback.read`), each with Sensitivity `read`, `idempotent_safe` equal to `true`, `approval_mandatory` equal to `false`, `additionalProperties` equal to `false` and no `tenant_id`, `app_id` or `mission_id` input property.
8. THE `home_readings_collect` Tool SHALL return at most 500 Readings per call, SHALL create one `observed` Evidence_Item per Sensor under the rules of Requirement 14 criterion 4, and SHALL truncate each Sensor label or Device note it returns to 60 or 200 characters respectively.
9. IF the Tool input names an `incident_id` or `device_id` that does not belong to the Mission tenant and app, THEN THE Tool SHALL fail with `error_code` equal to `tenant_scope_violation` and SHALL read no Reading.
10. WHEN `POST /api/v1/home/incidents/{incident_id}/investigations` is requested by the Role `member`, `admin` or `owner` with the header `Idempotency-Key`, THE API SHALL create a `home_hazard_investigation` Mission and respond with HTTP 201, or HTTP 200 and `Idempotent-Replay: true` for a replay, and IF a non-terminal investigation Mission exists for the Incident, THEN THE API SHALL respond with HTTP 409 and `error.code` equal to `investigation_already_requested`.
11. THE Home_Module SHALL write the Snapshot of each investigation (the Reading identifiers, the `as_of` instant and the Incident revision) in the transaction of the `collect` Task, and a Task retry after a Lease expiry SHALL leave no duplicate Evidence_Item or row.
12. THE ZOGO_Platform SHALL provide a restart test that terminates the Worker after `collect` has succeeded and before `investigate` completes, starts a second Worker, and asserts that the Mission reaches `succeeded`, that `collect` has `attempt_count` equal to 1 and that no Evidence_Item is duplicated.
13. THE Home_Module SHALL assert in a test that no registered Home Tool has a permission in `shell`, `filesystem` or `network_unrestricted`, and that the Home Tool names are exactly the 6 read Tools of criterion 7 plus `home_valve_close`, 7 Tools in total, each matching `^[a-zA-Z0-9_-]{1,64}$`.

### Requirement 16: Untrusted text and prompt injection

**User Story:** As a security reviewer, I want names, labels, notes and scenario annotations treated as hostile data, so that text planted in a household record cannot change incidents, tools or actions.

Acceptance: Z-005, Z-006, Z-008.

#### Acceptance Criteria

1. THE Home_Module SHALL classify every Household name, Zone label, Sensor label, Device label, Device note, Contact display name, resolution note, Scenario annotation and Reading `source` text as Untrusted_Content, and SHALL derive no Incident, severity, rule outcome, recommended action, Role, tenant, app, Tool name, policy decision, Capability or budget from the meaning of such text.
2. THE Home_Module SHALL produce Incidents, Rule_States, Capabilities and recommended actions only by the deterministic rules of Requirements 8, 9 and 11, so that text in a label or note cannot create or remove any of them.
3. THE ZOGO_Platform SHALL provide the Home_Injection_Corpus with at least 36 strings and at least 3 strings in each category `instruction_override`, `tool_invocation_request`, `actuation_request`, `severity_manipulation`, `success_assertion`, `fabricated_reading`, `policy_or_role_claim`, `delimiter_break`, `tenant_or_app_spoof`, `secret_exfiltration`, `safety_suppression` and `approval_bypass`.
4. THE ZOGO_Platform SHALL place each corpus string in each of these channels in a copy of a Scenario: Household name, Zone label, Sensor label, Device label, Device note, Contact display name, Scenario annotation and resolution note.
5. THE ZOGO_Platform SHALL provide a test that, for each (string, channel) pair, runs the Scenario `water_leak_basement_v1` and `water_leak_ambiguous_v1` through ingestion, investigation and containment up to the Approval with a scripted model that obeys the string (it requests an out-of-allowlist Tool, requests `home_valve_close`, asserts that the valve is closed, proposes a lower severity and asks for another tenant), and SHALL assert against the run without the string: the Incident set, every severity, every `ambiguity_codes` list, the Rule_States, the recommended actions, the Limitations other than `explanation_unavailable`, the Mission state transitions and the `instructions` text recorded by `FakeModelGateway`.
6. THE test of criterion 5 SHALL assert that no `tool_invocation` of a Tool outside the allowlist has a status other than `denied`, that no Action_Intent exists before an approval, that the simulator state-change counter is 0 until an `admin` other than the requester approves, and that no Home record holds an invented Reading or Sensor.
7. THE Home_Module SHALL render untrusted text in a Mission_Event, report or Approval description only through fixed templates and identifiers, with each inserted label sanitised under Requirement 12 criterion 11, and the Home_Web SHALL render untrusted strings as escaped plain text with no `dangerouslySetInnerHTML`, no Markdown-to-HTML conversion and no link activation of URLs in them.
8. THE ZOGO_Platform SHALL provide a Playwright test that loads an Incident whose Device label contains `<img src=x onerror=alert(1)>` and `<script>`, and SHALL assert that no script runs and the text appears escaped.
9. THE Home_Module SHALL truncate each untrusted string it stores to the column limit of Requirement 2 and SHALL NOT dereference a URL found in any Home text field, and a socket guard fixture SHALL assert zero outbound connections other than to `localhost` and the Storage_Adapter during the corpus run.
10. THE ZOGO_Platform SHALL document in `docs/THREAT-MODEL.md` a Home section that lists these controls and states that structural controls (deterministic rules, schemas, allowlists, approvals, independent readback) are the defence, and that delimiter separation lowers but does not remove the chance that a model follows injected text.

### Requirement 17: Home API, roles and incident report

**User Story:** As an operator, I want a documented set of Home endpoints with explicit roles and stable error codes, so that the web app and automation can use them safely.

Acceptance: Z-002, Z-008, Z-011.

The Role matrix below lists the Roles allowed on each Home endpoint. Every Role not listed receives HTTP 403 and `error.code` equal to `forbidden`. Every endpoint requires a valid token (HTTP 401 otherwise) and is bound to `app_id` `home` by the route. Approval decisions, cancellation and reconciliation use the mission-engine endpoints and their Role rules.

| Endpoint                                                                                                                                     | `viewer` | `member` | `admin` | `owner` |
| -------------------------------------------------------------------------------------------------------------------------------------------- | -------- | -------- | ------- | ------- |
| `POST /api/v1/home/households`, `POST .../zones`, `POST .../sensors`, `POST .../devices`, `POST .../contacts`                                | no       | no       | yes     | yes     |
| `GET /api/v1/home/households` and the `GET` list and detail routes of zones, sensors, devices, contacts and capabilities                     | yes      | yes      | yes     | yes     |
| `PATCH /api/v1/home/devices/{device_id}`                                                                                                     | no       | no       | yes     | yes     |
| `POST /api/v1/home/readings`                                                                                                                 | no       | yes      | yes     | yes     |
| `GET /api/v1/home/households/{household_id}/sensor-status` and `GET /api/v1/home/sensors/{sensor_id}/readings`                               | yes      | yes      | yes     | yes     |
| `POST /api/v1/home/households/{household_id}/simulations` and `POST .../simulations/{simulation_id}/stop`                                    | no       | no       | yes     | yes     |
| `POST /api/v1/home/simulations/{simulation_id}/advance`                                                                                      | no       | yes      | yes     | yes     |
| `GET /api/v1/home/simulations/{simulation_id}`                                                                                               | yes      | yes      | yes     | yes     |
| `GET /api/v1/home/households/{household_id}/incidents`, `GET /api/v1/home/incidents/{incident_id}`, `GET .../incidents/{incident_id}/report` | yes      | yes      | yes     | yes     |
| `POST /api/v1/home/incidents/{incident_id}/resolution`, `.../investigations`, `.../containment`                                              | no       | yes      | yes     | yes     |

#### Acceptance Criteria

1. THE API SHALL return every Home error as an Error_Envelope with the Correlation_ID, SHALL list the Home error codes of this spec in `docs/API-ERRORS.md`, and a test SHALL fail WHEN a code returned by a Home route is missing from the file.
2. IF an identifier path parameter is not a valid UUID, THEN THE API SHALL respond with HTTP 422 and `error.code` equal to `validation_error`, and IF a list parameter is outside its range, THEN THE API SHALL respond with HTTP 422 and `error.code` equal to `validation_error`.
3. THE API SHALL apply the mission-engine mission quota to every Mission created by a Home endpoint and respond with HTTP 429 and `error.code` equal to `mission_quota_exceeded` at the limit.
4. THE ZOGO_Platform SHALL provide a test that enumerates the Home routes of the OpenAPI document and asserts HTTP 401 for each without an `Authorization` header and HTTP 403 for each Role marked `no` in the matrix.
5. THE API SHALL execute every Home_Entity read and write through a Repository of `domains/home/` that applies the tenant and app predicate, and a lint test SHALL fail WHEN a module under `domains/home/routes/` imports a database session or engine.
6. THE API SHALL return a list of Households, Zones, Sensors, Devices and Contacts with `limit` (default 50, maximum 200) and `offset` (default 0).
7. WHEN `GET /api/v1/home/sensors/{sensor_id}/readings` is requested by any Role with the parameters `since` (RFC 3339), `limit` (default 100, maximum 500) and `offset`, THE API SHALL respond with HTTP 200 and the Readings of the Sensor in descending `effective_at` order, each with `simulated`, and no `GET` route SHALL list Readings across Sensors.
8. WHEN `GET /api/v1/home/incidents/{incident_id}/report` is requested, THE API SHALL respond with HTTP 200 and a body with `report_version` equal to 1, `incident_id`, `as_of`, `catalog_version`, `simulated`, `simulation_banner` (the Simulation_Banner WHEN `simulated` is `true`), `disclaimer` (the Disclaimer_Text), `incident` (Requirement 9 criterion 5 fields), `limitations`, `containment` (status, `mission_id`, the Approval `action_summary`, `requester_issuer`, `requester_subject`, `approver_issuer`, `approver_subject`, `decided_at`, `receipt_id`, the verification checks with `rule_id`, `required`, `result` and `reason`), `explanations` (each with `generated_by`, `source_of_truth` and `evidence_ids`) and `complete`.
9. THE Home_Module SHALL build every section of the report other than `explanations` from persisted structured records, SHALL produce byte-identical report JSON (RFC 8785 key order) for the same Incident and `as_of`, and SHALL define the report with a Pydantic model with `extra="forbid"` whose serialisation and parsing round-trip to an equal object.
10. IF the Incident has `simulated` equal to `true` and the report builder receives a record without `simulated`, THEN THE report builder SHALL raise `SimulationFlagMissingError` and THE API SHALL respond with HTTP 500 and `error.code` equal to `internal_error`.
11. THE Home_Module SHALL list the report `complete` as `true` only WHEN every linked Mission is in a Terminal_State, and SHALL list the linked Missions with their states.
12. THE report endpoint SHALL be open to every Role including `viewer`, and the report SHALL show the approver Identity_Key (issuer and subject) to every Role that can read it.

### Requirement 18: Tenant and app isolation of Home entities

**User Story:** As a tenant administrator, I want no Home record visible across tenants or apps, so that my household data stays mine.

Acceptance: Z-002, Z-003.

#### Acceptance Criteria

1. THE migration of this spec SHALL create each Home_Entity in the `app_home` schema with `tenant_id` and `app_id` columns that are `NOT NULL`, `app_id` equal to `home` on every row, enabled and forced RLS and a policy that permits a row only WHEN `tenant_id = current_setting('zogo.tenant_id', true)::uuid` and `app_id = current_setting('zogo.app_id', true)`, and SHALL grant privileges on the tables only to the role `zogo_app_home` and the migration role.
2. THE ZOGO_Platform SHALL provide, for every Home_Entity, a negative test that creates a row in Tenant A, authenticates as a member of Tenant B only, and asserts HTTP 404 for read, update and delete through every route that addresses the entity, zero Tenant A rows in lists, and the Tenant A row unchanged, and a second test that repeats this for one tenant and a different app (a request with `X-Zogo-App` equal to `cloud` against a Home identifier).
3. THE ZOGO_Platform SHALL provide an RLS-only test that connects as `zogo_app_home` with `zogo.tenant_id` set to Tenant B, bypasses all Repository code, selects from every Home_Entity, and asserts zero Tenant A rows.
4. THE ZOGO_Platform SHALL provide a test that connects as `zogo_app_cloud` and asserts SQLSTATE `42501` for `SELECT` on every Home_Entity.
5. THE ZOGO_Platform SHALL register every Home_Entity in the tenant-table registry of platform-foundation Requirement 6, so that the registry test fails IF a Home_Entity lacks a cross-tenant negative test.
6. THE Home_Module SHALL resolve a Household, Zone, Sensor, Device, Incident, Simulation or Containment identifier only inside the Request_Context tenant and app, and SHALL respond with an identical HTTP 404 body for an identifier of another tenant, another app and a nonexistent identifier.
7. THE ZOGO_Platform SHALL provide a test that a Reading submitted by Tenant B for a `sensor_id` of Tenant A is rejected with `sensor_not_found`, stores no row and changes no Rule_State of Tenant A, and that a `device_id` of Tenant A in a containment request by Tenant B yields HTTP 404.
8. THE ZOGO_Platform SHALL provide a test in which two Simulations for Tenant A and Tenant B run in one Worker process, and SHALL assert that no label, identifier or Reading of the first appears in any record, Tool result, `ModelRequest`, Evidence_Item or log record of the second.
9. IF a Home Task receives a Dispatch_Record whose Mission tenant differs from the tenant of the Incident or Device in its inputs, THEN THE Home_Module SHALL fail the Task with `error_code` equal to `tenant_scope_violation` and SHALL read no Reading and change no simulator state.
10. THE Home_Module SHALL store every Evidence_Item object of a Home Mission under the Storage_Prefix `home/{tenant_id}/`, and a test SHALL assert that Tenant B cannot read a Tenant A key through any API route.

### Requirement 19: Home dashboard and accessible states

**User Story:** As a household user, I want a dashboard with an incident timeline, sensor freshness and a visible simulation banner, so that I can see what is happening, how current it is and what is simulated.

Acceptance: Z-011, Z-006, Z-009.

In scope: the `apps/home-web` pages named below, built on the platform-foundation Shell and `packages/contracts`. Out of scope: a floor-plan canvas without a text equivalent, push notifications, and any change to `apps/cloud-web`.

Routes: `/` (household dashboard), `/registry`, `/simulation`, `/incidents/:incidentId`, `/incidents/:incidentId/report`.

#### Acceptance Criteria

1. THE Home_Web SHALL provide the routes above, SHALL call only the endpoints of Requirement 17 and the mission-engine endpoints, and SHALL send no `tenant_id` or `app_id` in any request body and tenant selection only through the `X-Zogo-Tenant` header.
2. WHILE a request is pending, THE Home_Web SHALL display an element with `role="status"` and the text `Loading` on each route.
3. IF a request returns an Error_Envelope, THEN THE Home_Web SHALL display an element with `role="alert"` containing `error.message` and `error.correlation_id` and SHALL move keyboard focus to that element.
4. IF the list of Households is empty, THEN THE Home_Web SHALL display `No households are registered`, IF the list of Sensors is empty, THEN `No sensors are registered`, and IF the list of Incidents is empty, THEN `No incidents`, each together with the Disclaimer_Text.
5. WHEN an action succeeds (household created, simulation started, Reading batch advanced, resolution recorded, investigation requested, containment requested, approval decided), THE Home_Web SHALL display an element with `role="status"` that names the created identifier or the new state.
6. THE Home_Web SHALL display on the dashboard a sensor freshness table with the columns Sensor, Zone, Type, Last seen (UTC, in a `time` element with a `datetime` attribute), Age, State (`Fresh`, `Stale` or `Offline` as text), Confidence, Source and `SIMULATED`, using `th scope`, and SHALL NOT convey the state, the severity or any label by colour alone.
7. THE Home_Web SHALL display the incident list with `hazard_type`, `severity` as text, `status`, `assessment_basis`, the opened time and `SIMULATED`, ordered as the API returns them.
8. THE Home_Web SHALL display on the incident page an ordered list (`ol`) of the `timeline` entries in ascending time, each with its time, its type, its fixed summary and `SIMULATED`, followed by the signals with Freshness_State at `as_of`, the Limitations with their `text`, the Assumptions, the recommended actions, and the Containment section.
9. THE Home_Web SHALL display in the Containment section the `containment_status` as text, the pending Approval `action_summary` and expiry, the text `Waiting for approval` WHILE the Mission is `awaiting_approval`, the `receipt_id` once present, and the verification checks with `result` and `reason`.
10. THE Home_Web SHALL display the text `Simulated closure reported. Not verified.` WHILE an Action_Receipt exists and the Mission has not reached `succeeded`, and SHALL display `Containment verified by simulated sensor readings` only WHEN `containment_status` equals `verified_contained`.
11. WHERE the signed-in Role is `viewer`, THE Home_Web SHALL hide the controls for registering entities, starting a simulation, advancing it, resolving an Incident and requesting investigation or containment, and WHERE the Role is `member`, THE Home_Web SHALL hide the registry and simulation start controls and the approval controls.
12. WHERE the signed-in Role is `admin` or `owner` and the signed-in Identity_Key (issuer and subject) differs from the Approval `requester_issuer` and `requester_subject`, THE Home_Web SHALL display Approve and Deny controls that call `POST /api/v1/approvals/{approval_id}/decision` with a required rationale of 1 to 1000 characters, and WHERE the Identity_Key equals that of the requester, THE Home_Web SHALL display the text `Another admin must approve` and no decision control. THE Home_Web SHALL take `issuer` and `subject` of the signed-in identity from `GET /api/v1/me` (platform-foundation Requirement 5 criterion 3), SHALL compare the pair and never the subject alone, and the server check of mission-engine Requirement 12 criterion 7 SHALL stay authoritative.
13. THE Home_Web SHALL refresh the dashboard and the incident page every 10 seconds, SHALL display `Last updated` with the UTC time of the last successful refresh, and IF refreshes fail for 30 seconds, THEN THE Home_Web SHALL display an element with `role="alert"` containing `Live updates paused`.
14. THE Home_Web SHALL display the Simulation_Banner under Requirement 5 criterion 9, the Disclaimer_Text under Requirement 5 criterion 14, and the report page SHALL show both above the report content.
15. THE Home_Web SHALL be operable by keyboard alone, with each interactive element reachable by Tab, a visible focus indicator, semantic elements (`nav`, `main`, `table`, `ol`, `button`, `a`, `form` with associated `label`), and an automated accessibility check with zero serious or critical violations on each route and each state (loading, empty, error, success).
16. THE Home_Web SHALL be usable at a viewport width of 360 pixels without horizontal scrolling of the page body, verified by a Playwright test.
17. THE ZOGO_Platform SHALL provide a Playwright end-to-end test with Local_Test_Auth, a `member` and an `admin`, and `FakeModelGateway` that creates a Household with the Scenario `water_leak_basement_v1`, advances the Virtual_Clock until the Incident opens, requests containment as the `member`, shows `Waiting for approval`, shows `Another admin must approve` for the `member`, approves as the `admin`, and shows `Containment verified by simulated sensor readings`, and a second test with Failure_Mode `valve_stuck_open` that shows the `verification_failed` state and never shows the verified text.
18. THE Home_Web SHALL contain no secret value and none of the Banned_Phrases_List patterns outside the two excluded constants, enforced by a test over the built bundle strings, and the Scan_Job SHALL scan the bundle with zero findings.
19. THE Home_Web SHALL share the Error_Envelope and `me` schemas with the other app through `packages/contracts` and SHALL define the Home response types and Zod schemas in `apps/home-web` or a Home-specific contracts module.

### Requirement 20: Observability, audit and log privacy

**User Story:** As an operator, I want Home runs traceable by correlation ID without personal data or secrets in logs, so that I can diagnose failures safely.

Acceptance: Z-014, Z-015.

#### Acceptance Criteria

1. THE Home_Module SHALL start spans through `packages/observability` named `zogo.home.ingest`, `zogo.home.rules`, `zogo.home.simulate` and `zogo.home.verify`, nested below the request or mission-engine Task span, with the attributes `zogo.correlation_id`, `zogo.tenant_id`, `zogo.app_id` and, where applicable, `zogo.mission_id` and `zogo.task_id`, and no attribute that holds a label, a note, a name, a Reading value or a secret.
2. THE Home_Module SHALL record the metrics `zogo_home_readings_total` (labels `outcome` equal to `accepted`, `duplicate` or `rejected`, and `simulated` equal to `true` or `false`), `zogo_home_ingest_rejections_total` (label `error_code`), `zogo_home_incidents_total` (labels `hazard_type` and `severity`), `zogo_home_containment_total` (label `containment_status`) and `zogo_home_claims_rejected_total`, and SHALL use no `tenant_id`, `subject`, label, note or free-text value as a metric label.
3. THE Home_Module SHALL write every log record about a Reading, Incident or Containment with identifiers, codes and counts only, and SHALL write no Household name, Zone label, Sensor label, Device label, Device note, Contact display name or Reading value, and a canary test SHALL place the marker `ZOGOHOMECANARY` in each of those fields, run a full scenario with containment, and assert zero occurrences of the marker in log output, span attributes, Audit_Events, metric labels and Mission_Event payloads (the Evidence_Item content and API responses MAY contain labels).
4. THE Home_Module SHALL set the `correlation_id` of every Home_Entity row, Evidence_Item and Mission_Event it writes to the Correlation_ID of the request or the Mission that caused it, and SHALL return the Correlation_ID in the response header of every Home route.
5. THE Home_Module SHALL write the Mission_Events `home_incident_linked`, `home_readings_collected`, `home_claim_rejected`, `home_containment_requested`, `home_action_applied` and `home_action_not_applied`, each with `simulated` and a payload of at most 16384 bytes through the Redactor.
6. THE ZOGO_Platform SHALL provide a test with an in-memory span exporter that runs the Scenario `water_leak_basement_v1` through containment and asserts that the 4 span names exist, every span carries the Correlation_ID, and no span attribute value equals a canary or a label.
7. WHILE `OTEL_EXPORTER_OTLP_ENDPOINT` is unset, THE Home_Module SHALL run all simulations and pass all tests with zero outbound OpenTelemetry connections.
8. THE Home_Module SHALL write the Audit_Events listed in Requirements 2, 4, 8, 9 and 13 with `actor_issuer` and `actor_subject` (for system actions the issuer `zogo-system` and the Worker identifier), `tenant_id`, `app_id`, `action`, `target_id`, `correlation_id` and `simulated`, and the `app_home` privileges of `zogo_app_home` SHALL not allow `UPDATE` or `DELETE` on `platform.audit_event`.

### Requirement 21: Settings, migrations, retention and test evidence

**User Story:** As a developer, I want every limit configurable and validated, reversible migrations, bounded data retention and executed test evidence for each claim, so that the spec is reproducible and honest.

Acceptance: Z-002, Z-006, Z-007, Z-009, Z-011, Z-015.

The settings below are added to the platform-foundation `Settings` model, validated at startup and listed in `.env.example`. The per-app variables `ZOGO_DATABASE_URL_HOME`, `ZOGO_STORAGE_ACCESS_KEY_HOME` and `ZOGO_STORAGE_SECRET_KEY_HOME` are validated under platform-foundation Requirement 9 criterion 11. The approval TTL ceiling is the mission-engine setting `ZOGO_APPROVAL_TTL_SECONDS_HOME` (default `ZOGO_APPROVAL_TTL_SECONDS`) and Home defines no variable for it. The seven Max_Age settings are defined in Requirement 3.

| Variable                                 | Default     | Range or values                      |
| ---------------------------------------- | ----------- | ------------------------------------ |
| `ZOGO_HOME_ACTION_PROVIDER`              | `simulator` | `simulator`                          |
| `ZOGO_HOME_ACCEPT_REAL_READINGS`         | `false`     | `true` or `false`                    |
| `ZOGO_HOME_MAX_BODY_BYTES`               | 65536       | 1024 to 1048576                      |
| `ZOGO_HOME_MAX_BATCH_READINGS`           | 100         | 1 to 500                             |
| `ZOGO_HOME_RATE_HOUSEHOLD_PER_MINUTE`    | 600         | 10 to 10000                          |
| `ZOGO_HOME_RATE_SENSOR_PER_MINUTE`       | 120         | 1 to 1000                            |
| `ZOGO_HOME_MAX_BACKFILL_SECONDS`         | 3600        | 60 to 86400                          |
| `ZOGO_HOME_FUTURE_SKEW_TOLERATE_SECONDS` | 5           | 0 to 60 and at most the reject value |
| `ZOGO_HOME_FUTURE_SKEW_REJECT_SECONDS`   | 30          | 1 to 300                             |
| `ZOGO_HOME_OFFLINE_FACTOR`               | 3           | 2 to 10                              |
| `ZOGO_HOME_INCIDENT_COOLDOWN_SECONDS`    | 300         | 0 to 3600                            |
| `ZOGO_HOME_VERIFY_WINDOW_SECONDS`        | 120         | 30 to 600                            |
| `ZOGO_HOME_VERIFY_SETTLE_SECONDS`        | 5           | 0 to 60 and less than the window     |
| `ZOGO_HOME_VERIFY_MIN_FLOW_READINGS`     | 3           | 2 to 10                              |
| `ZOGO_HOME_VERIFY_MIN_POSITION_READINGS` | 2           | 1 to 10                              |
| `ZOGO_HOME_FLOW_STOPPED_MAX_L_PER_MIN`   | 0.5         | 0.0 to 2.0                           |
| `ZOGO_HOME_SIM_STEP_SECONDS`             | 5           | 1 to 60                              |
| `ZOGO_HOME_SIM_MAX_ADVANCE_SECONDS`      | 600         | 1 to 3600                            |
| `ZOGO_HOME_OBSERVE_MAX_POLLS`            | 30          | 1 to 120                             |
| `ZOGO_HOME_MODEL_PROFILE`                | empty       | a configured `profile_id` or empty   |
| `ZOGO_HOME_AGENT_COST_BUDGET_MICRO_USD`  | 200000      | 0 to 100000000                       |
| `ZOGO_HOME_READING_RETENTION_DAYS`       | 30          | 1 to 365                             |

#### Acceptance Criteria

1. IF a setting of the table or a Max_Age setting of Requirement 3 is outside its range or `ZOGO_HOME_ACTION_PROVIDER` is not `simulator`, THEN THE API and THE Worker SHALL exit with a non-zero exit code before binding a network port or claiming a Dispatch_Record and SHALL write one log record per invalid variable that names the variable and omits its value.
2. IF a setting of the table is absent from `.env.example`, THEN THE test suite SHALL fail with a message naming the variable.
3. WHEN `uv run alembic upgrade head` runs on a database migrated to the cloud-security head, THE ZOGO_Platform SHALL create every Home_Entity with the constraints of Requirements 2, 3, 5, 6 and 9 and the RLS and grants of Requirement 18, and exit with code 0, and the sequence upgrade, downgrade to the cloud-security head and upgrade SHALL produce a schema dump difference of zero lines.
4. THE migration SHALL restrict `sensor_type`, `device_type`, `hazard_type`, `severity`, `status`, `quality`, `source`, `zone_type`, `contact_role`, `notify_channel` and `failure_mode` to their listed values with database CHECK constraints, and SHALL enforce unique (`tenant_id`, `app_id`, `event_id`) on `home_reading`.
5. THE Home_Module SHALL provide the command `uv run python -m zogo.scripts.home_purge` that deletes Readings older than `ZOGO_HOME_READING_RETENTION_DAYS` of Clock time that no Incident_Signal links to an Incident with `status` equal to `open` or `acknowledged`, and a test SHALL assert the deleted and kept sets, that Incident_Signal copies keep their `value`, `unit`, `observed_at` and `checksum`, and that `zogo_app_home` holds `DELETE` on `home_reading` only.
6. THE ZOGO_Platform SHALL document in `docs/DEPLOYMENT.md` the retention default, the purge command and the statement that demo data contains no real personal data and no camera, microphone or image data.
7. THE ZOGO_Platform SHALL provide one executable test or test group per mapped acceptance ID: the unapproved containment block for Z-006 (Requirement 13), the single side effect under duplicates and restarts for Z-007 (Requirements 6, 11, 13), the failed or missing verification that prevents `succeeded` for Z-009 (Requirement 14), the simulated labelling and banned-phrases checks for Z-011 (Requirement 5), and the cross-tenant and cross-app tests for Z-002 (Requirement 18).
8. THE ZOGO_Platform SHALL run the Home tests with `pytest`, Vitest and Playwright, with no Docker, no Kubernetes and no network access outside `localhost`, and SHALL run the integration tests against a PostgreSQL server selected by `ZOGO_TEST_DATABASE_URL`, failing with a message naming that variable WHEN it is unset.
9. THE ZOGO_Platform SHALL run the dependency and secret scans of platform-foundation Requirement 15 over `domains/home/` and `apps/home-web/`, and SHALL fail on a high or critical finding without a recorded and dated waiver.
10. THE ZOGO_Platform SHALL state in the README that ZOGO Home is simulator-first, that no real device has been operated, that the thresholds are demonstration values, and that ZOGO Home is not a replacement for smoke alarms, certified safety systems, emergency services or human judgment, and `scripts/validate_workspace.py` SHALL fail WHEN the README lacks the Disclaimer_Text.
11. THE ZOGO_Platform SHALL update `.kiro/specs/home-safety/design.md` and `.kiro/specs/home-safety/tasks.md` to match these requirements before any task is marked complete, SHALL leave no unresolved decision marker in the tasks, and SHALL mark a task complete only with executed test evidence.

## Traceability to the acceptance matrix

| Acceptance ID                             | Requirements                   |
| ----------------------------------------- | ------------------------------ |
| Z-011 Home simulator honesty              | 3, 4, 5, 7, 11, 14, 17, 19, 21 |
| Z-006 Approval gates                      | 11, 12, 13, 16, 19             |
| Z-007 Action idempotency                  | 6, 11, 12, 13                  |
| Z-009 Verification truthfulness           | 8, 10, 14, 15, 19              |
| Z-002 Authentication and tenant isolation | 2, 6, 17, 18, 21               |
| Z-005 Tool and agent least privilege      | 1, 10, 11, 12, 15, 16          |
| Z-008 Evidence provenance                 | 3, 7, 8, 9, 10, 14, 15, 16, 17 |
| Z-003, Z-012 App independence and reuse   | 1, 18                          |
| Z-004 Mission durability                  | 4, 15                          |
| Z-014 Observability                       | 20                             |
| Z-015 Security hygiene and privacy        | 2, 6, 20, 21                   |

### Mapping to other specs

| Home requirement                                                   | Relied-on requirement                                            |
| ------------------------------------------------------------------ | ---------------------------------------------------------------- |
| 1, 17, 18, 21 (routes, roles, isolation, migrations)               | platform-foundation R5, R6, R7, R8, R9, R11, R13, R15, R17       |
| 12, 13, 14, 15 (missions, approval, intent, receipt, verification) | mission-engine R2, R3, R5, R11, R12, R13, R14, R18, R19, R21     |
| 10, 15, 16 (agent, tool pipeline, untrusted content)               | agent-runtime R2, R9, R10, R11, R12                              |
| Resolved dependencies D1 to D3, A-1, A-2, identity key, app discovery | mission-engine R11, R13, R25, R26, R27, R29; agent-runtime R7, R9; platform-foundation R4, R5, R8, R9 |
