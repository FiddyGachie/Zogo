# Design Document: ZOGO Home Safety

## Overview

ZOGO Home is the second reference application of ZOGO. It investigates household hazards (water leak, gas leak, smoke and fire) and performs one controlled containment action, a simulated shutoff valve closure. It is simulator-first: no physical device is operated, and every record derived from the simulator is marked `simulated`. This design implements the 21 requirements in `requirements.md`. Requirement numbers appear in brackets, for example [R8.4].

Home sits on top of the platform foundation, the Mission Engine and the Agent Runtime. No new execution core is introduced. It reuses `Request_Context`, `TenantRepository` with forced RLS and transaction-local settings (`scoped_transaction(engine, tenant_id, app_id)`, which issues `set_config(..., true)`, the function form of `SET LOCAL`), `Error_Envelope`, `Correlation_ID`, the `Redactor`, `Storage_Adapter`, `Evidence_Item`, `Proposed_Action`, `Approval`, `Action_Intent`, `Action_Receipt`, `Verification_Check`, `Tool_Registry`, the tool pipeline of the `ToolBroker`, the `Identity_Key` pair (issuer, subject) and the `FencedTxFactory`. The Mission Engine owns Mission state, dispatch, approvals, intents and receipts. The Agent Runtime owns model calls. Home supplies Mission_Types, Tools, Verifiers, one AgentDefinition, repositories, a rule catalog, a simulator, a device action provider and routes.

The rule ids in this document follow the requirements: HW (water), HG (gas), HS (smoke and temperature) and HX (correlation).

### Decisions encoded

| Decision                                      | Design consequence                                                                                                                                                                                                                                                 |
| --------------------------------------------- | ------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------ |
| Deterministic code makes every fact           | Incidents, severities, ambiguity codes, limitations, recommended actions, preconditions and verification verdicts are pure functions over stored records and an injected Clock. A model only writes explanation text that code then validates [R8.1, R9.4, R10.9]. |
| One Clock, no ambient time or randomness      | Home code reads time through `Clock` and noise through a SHA-256 derived value. A static check forbids `datetime.now`, `time.time`, `random` outside two files [R1.5, R4.2].                                                                                       |
| `simulated` is structural                     | `simulated boolean NOT NULL` with no default on eight tables, a CHECK tying it to `source`, a trigger on Incident, a required prop in the UI [R5.1 to R5.10].                                                                                                      |
| The only actuator is a simulated valve        | `home_valve_close` has Sensitivity `device_actuation` and `approval_mandatory` true, so the Approval_Required_Class and the mandatory-approval rule both apply. No Home Tool has Sensitivity `write` [R1.9, R13.1].                                                                         |
| Containment status is derived on read         | No stored column changes on a Mission terminal transition, so Home does not depend on D2 [R12.12].                                                                                                                                                                 |
| Verification uses fresh, later, good readings | The Verifiers read persisted Readings that arrive after `applied_at` plus settle time. They never read the receipt status or any model text [R14.2, R14.8].                                                                                                        |
| Stale is never current                        | One pure `is_current(reading, now, max_age)` predicate gates rules, corroboration, preconditions and readback [R7.4, R8.3].                                                                                                                                        |
| Honest claims                                 | A banned-phrase guard runs on every Home-written or model-written string describing an action, recommendation, verification or narrative [R5.11 to R5.15].                                                                                                         |

### Research summary

Nothing below was verified against a live provider in this session. Items that depend on provider behaviour are tracked as compatibility probes in `docs/compatibility.md` before any version is pinned. Content from external sources was paraphrased for compliance with licensing restrictions.

| Fact                                                                                                                                                                                                                                          | Source                                                                                                                                                     | Design use                                                                                                                                         |
| --------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- | ---------------------------------------------------------------------------------------------------------------------------------------------------------- | -------------------------------------------------------------------------------------------------------------------------------------------------- |
| RFC 8785 gives a byte-stable JSON form. It fixes key order and number formatting, so floats are the fragile part.                                                                                                                             | [RFC 8785](https://www.rfc-editor.org/rfc/rfc8785)                                                                                                         | Reading checksums, Scenario files, golden streams and the report use canonical JSON. Values travel as 4-place decimal strings [R3.5, R4.3, R17.9]. |
| UUID version 5 derives a name-based identifier from a namespace and a name with SHA-1, so the same inputs give the same UUID.                                                                                                                 | [RFC 4122 section 4.3](https://www.rfc-editor.org/rfc/rfc4122#section-4.3)                                                                                 | Event ids of simulated readings and simulator receipt ids [R4.4, R11.13].                                                                          |
| PostgreSQL row security with `FORCE` applies to the table owner. A `BEFORE` trigger can enforce a row rule for every role. `INSERT ... ON CONFLICT DO NOTHING` returns no row on a conflict, which allows a duplicate check in one statement. | [PostgreSQL row security](https://www.postgresql.org/docs/current/ddl-rowsecurity.html), [INSERT](https://www.postgresql.org/docs/current/sql-insert.html) | RLS on `app_home`, the Incident `simulated` trigger and the `event_id` uniqueness [R5.4, R6.11, R18.1].                                            |
| Gas and smoke thresholds of real alarms are set by standards and certification. The values in the catalog are demonstration values only.                                                                                                      | Requirements introduction                                                                                                                                  | The catalog carries no standard claim and the UI shows the Disclaimer_Text [R5.14, R21.10].                                                        |

Compatibility probes. The earlier probes P1 to P3 are resolved by the accepted decisions (FencedTxFactory in mission-engine R27, definitive adapter errors in mission-engine R13 criteria 13 to 15, policy rule TTL in mission-engine R11 criteria 10 and 13). One probe remains and is tracked in `docs/compatibility.md`.

| Probe | Question                                                                                                             | If it fails                                  |
| ----- | -------------------------------------------------------------------------------------------------------------------- | -------------------------------------------- |
| P4    | Does `Intl`-independent rendering of `datetime` elements work in the pinned Vite and React versions on both runners? | Render UTC strings from a shared formatter.  |

## Architecture

### Package layout

```text
domains/home/                                    # Python; loaded only through the zogo.apps entry point of pyproject.toml
  pyproject.toml            # declares the zogo.apps entry point `home`
  zogo_home/
    manifest.py             # HOME_MODULES (Module_Allowlist objects), get_app_definition() (entry point target), register_home()
    settings.py             # HomeSettings (extends platform Settings)
    clock.py                # Clock Protocol, SystemClock, VirtualClock
    prng.py                 # derive_noise(seed, sensor_ref, step_index)
    namespace.py            # ZOGO_HOME_NAMESPACE constant
    limitations.py          # fixed Limitation, Assumption and Action texts
    banned_phrases.json     # Banned_Phrases_List
    registry/
      models.py             # Pydantic create models (extra=forbid), response models
      privacy.py            # personal-data field and pattern validators, sanitiser
      limits.py             # per-tenant and per-household counters
      repositories/         # household, zone, sensor, device, capability, contact
    readings/
      schema.py             # Reading, ReadingIn, catalog table, canonical form, checksum
      effective.py          # effective_at, skew, backfill decisions (pure)
      ratelimit.py          # sliding window limiter (pure over a Clock)
      ingestion.py          # IngestionService.ingest(ctx, batch) used by API and simulator
      freshness.py          # freshness_state, is_current, device_online (pure)
    rules/
      catalog.py            # Rule_Catalog home-rules-v1 (HW, HG, HS, HX)
      engine.py             # evaluate(readings, states, now) -> RuleOutcome (pure)
      correlate.py          # HX correlation (pure)
    incidents/
      assessor.py           # incident upsert decisions (pure) and service
      limitations_derive.py # derive_limitations (pure)
      recommend.py          # select_actions (pure)
      timeline.py           # build_timeline (pure)
      status.py             # containment_status(mission, intent) (pure)
    simulator/
      scenarios/            # eight Scenario JSON files
      scenario_model.py     # Scenario, ScenarioStep (extra=forbid) and printer
      engine.py             # generate_stream(scenario, seed, mode, from_t, to_t) (pure)
      service.py            # SimulationService (create, advance, stop)
    devices/
      provider.py           # DeviceActionProvider Protocol, ProviderError classes
      simulator_provider.py # SimulatorActionProvider
      capabilities.py       # DeviceCapabilityRegistry
      precheck.py           # check_preconditions (pure) and loader
    agent/
      definition.py         # home_hazard_investigator AgentDefinition
      schemas.py            # HomeInvestigationInput and Output
      citations.py          # CitationValidator
      templates.py          # deterministic explanation templates
    claims/
      guard.py              # ClaimsGuard.first_match, guard(text, template)
    tools/                  # six read Tools and home_valve_close
    verifiers/              # home.* Verifiers
    missions/               # Mission_Types, planners, required rules
    report/
      projection.py         # IncidentReport model, build_report, render_report
    services/               # HomeService orchestration used by routes
    routes/                 # thin FastAPI routers (no database imports)
    migrations_support/     # tenant-table registry entries
apps/home-web/              # React, TypeScript, Vite
  src/ routes/ pages/ components/ api/ schemas/ state/
migrations/versions/home_safety_0001.py
tests/fixtures/home/        # golden streams, injection_corpus_home.json, canary fixtures
docs/HOME-REAL-DEVICE-GATE.md
```

`domains/home/` depends on `packages/mission-core`, `packages/agent-runtime`, `packages/evidence`, `packages/policy`, `packages/observability` and `packages/contracts`. The arrow never points the other way.

### Import-boundary and static checks

All rules are AST or text checks run by `scripts/validate_workspace.py` and by `tests/unit/test_home_boundaries.py`. Each prints the offending path and exits non-zero.

| Rule | Check                                                                                                                                                                                                                                        | Req                  |
| ---- | -------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------------- | -------------------- |
| H1   | No file under `packages/`, `workers/` or `services/api/` imports `domains.home`, with no exception (Home loads through its entry point).                                                                                                                       | R1.2                 |
| H2   | No file under `packages/` or `workers/` contains `app_home`, `home_incident`, `home_reading`, `water_leak`, `gas_lel`, `shutoff_valve`, `close_valve` or `simulated_valve`, except files in `scripts/home_core_allowlist.txt`.               | R1.3                 |
| H3   | No file under `domains/home/` imports `domains.cloud`, `strands`, `strands_tools`, `model_gateway.providers` or `subprocess`. No file under `apps/home-web/` imports from `apps/cloud-web/`.                                                 | R1.4                 |
| H4   | No call to `datetime.now`, `datetime.utcnow`, `time.time`, `time.sleep`, `random.random` or `random.seed` under `domains/home/`, except `clock.py` and `prng.py`.                                                                            | R1.5                 |
| H5   | No call to `eval`, `exec`, `importlib.import_module` or `__import__` under `domains/home/`.                                                                                                                                                  | R1.10                |
| H6   | The Tool_Registry enumeration contains no Sensitivity `destructive`, `security_control`, `production_change` or `write` from Home, exactly one write-capable Home Tool (`home_valve_close`, `device_actuation`, `approval_mandatory` true, `db_writing` `app_home`, not idempotent-safe), and every Home Tool name matches `^[a-zA-Z0-9_-]{1,64}$`.        | R1.8, R1.9           |
| H7   | No module under `domains/home/routes/` imports a database session or engine.                                                                                                                                                                 | R17.5                |
| H8   | The OpenAPI document and Tool_Registry contain no route or Tool that reopens a valve, actuates another device, sends a notification or contacts emergency services. Home Tool names equal exactly the seven of R15.13 (see Resolved Decision 4). | R13.12, R15.13       |
| H9   | `docs/HOME-REAL-DEVICE-GATE.md` exists. The README contains the Disclaimer_Text. No file under `tests/fixtures/home/` or `domains/home/scenarios/` matches the email or telephone pattern.                                                   | R2.10, R11.3, R21.10 |
| H10  | The built bundle and `docs/` contain no Banned_Phrases_List match outside the Disclaimer_Text and Simulation_Banner constants.                                                                                                               | R5.17, R19.18        |

### Mission types and workflows

| Mission_Type                | Tasks (Tool or agent)                                                                                                                                               | Required Verification_Rules                                                                                                                                 | Req            |
| --------------------------- | ------------------------------------------------------------------------------------------------------------------------------------------------------------------- | ----------------------------------------------------------------------------------------------------------------------------------------------------------- | -------------- |
| `home_hazard_investigation` | `collect` (`home_readings_collect`), `status` (`home_sensors_get_status`), `investigate` (agent, only for an ambiguous Incident, depends on `collect` and `status`) | `home.evidence_complete`, `home.simulated_flag_consistent`, `home.claims_policy`, `home.no_personal_data`                                                   | R15.1 to R15.3 |
| `home_containment`          | `precheck` (`home_containment_precheck`), `contain` (`home_valve_close`, depends on `precheck`), `observe` (`home_readback_collect`, depends on `contain`)          | `home.valve_closed_confirmed`, `home.flow_stopped`, `home.readback_fresh`, `home.simulated_flag_consistent`, `home.claims_policy`, `home.evidence_complete` | R14.1, R15.2   |

The planner of each type is a pure function of the validated inputs and the Incident `assessment_basis`. It makes no model call, so every Plan satisfies the Plan_Schema limits. The `investigate` Task is the only Task that calls an agent. Its failure never fails the Mission: it succeeds with `{"status": "unavailable"}` and the Limitation `explanation_unavailable` [R10.7].

### Manifest and registration

The `home` App_Manifest lists the modules `home_routes`, `home_tools`, `home_mission_types`, `home_agents`, `home_verifiers`, `home_policies` and `home_simulator`, with `storage_prefix` equal to `home/` and `required_permissions` `home.readings.read`, `home.readback.read`, `home.sensors.read`, `home.incidents.read`, `home.devices.read` and `home.valve.actuate` [R1.6, R1.13]. A test asserts that the App_Registry resolves all seven names.

Home is discovered through a `zogo.apps` entry point named `home`, declared in `domains/home/pyproject.toml` (`[project.entry-points."zogo.apps"]`, target `zogo_home.manifest:get_app_definition`) and read by the generic `load_apps` loader [R1.14]. The App_Definition holds the `home` App_Manifest and the Module_Allowlist mapping of the seven module names. Platform-foundation R8 criterion 20 requires a Composition_Root only while an app is not migrated to entry points, so Home has none, and no file under `services/api/` imports `domains.home`. `register_home(registries)` is reached through the App_Definition and called once by the API and the Worker after `load_apps` has loaded it. It performs explicit calls in a fixed order: Tools, AgentDefinition, Mission_Types and their required rules, Verifiers, default policy rules. A failed registration logs the error code and exits non-zero before a port is bound or a Dispatch_Record is claimed [R1.7]. Startup then validates settings and the action provider [R11.2, R21.1], runs the policy self-check [R12.9] and checks that the FencedTxProvider supplies a factory [R12.10].

### Tool registrations

Every Tool name matches `^[a-zA-Z0-9_-]{1,64}$` [R1.15]. Permission_Names keep their dotted form because they are not Tool names.

| Tool                             | Sensitivity        | `approval_mandatory` | `db_writing` | `idempotent_safe` | Permission              | In agent allowlist |
| -------------------------------- | ------------------ | -------------------- | ------------ | ----------------- | ----------------------- | ------------------ |
| `home_incident_get`              | `read`             | false                | none         | true              | `home.incidents.read`   | yes                |
| `home_readings_collect`          | `read`             | false                | none         | true              | `home.readings.read`    | yes                |
| `home_sensors_get_status`        | `read`             | false                | none         | true              | `home.sensors.read`     | yes                |
| `home_devices_list_capabilities` | `read`             | false                | none         | true              | `home.devices.read`     | yes                |
| `home_containment_precheck`      | `read`             | false                | none         | true              | `home.devices.read`     | no                 |
| `home_readback_collect`          | `read`             | false                | `app_home`   | true              | `home.readback.read`    | no                 |
| `home_valve_close`               | `device_actuation` | true                 | `app_home`   | false             | `home.valve.actuate`    | no                 |

### Component view

```mermaid
flowchart TD
    UI[home-web] -->|Bearer, X-Zogo-App home, Idempotency-Key| RT[Home routes]
    RT --> HS[HomeService]
    HS --> ING[IngestionService]
    HS --> MS[MissionService mission-engine]
    SIM[SimulationService] --> ING
    ING --> RULES[Rule engine and incident assessor]
    ING --> REPO[Home repositories scoped_transaction]
    RULES --> REPO
    REPO --> PG[(PostgreSQL app_home and platform, forced RLS)]
    MS --> DISP[mission_dispatch]
    subgraph WORKER[mission-worker]
        WR[WorkerRunner] --> TI[ToolBroker]
        TI --> RT1[Home read Tools]
        TI --> VC[home_valve_close via ActionExecutor]
        VC --> PRV[SimulatorActionProvider]
        WR --> AR[AgentRuntime]
        WR --> VE[VerificationEngine]
        VE --> VER[Home Verifiers]
    end
    RT1 --> REPO
    PRV --> SDS[(home_sim_device_state)]
    AR --> CV[CitationValidator and ClaimsGuard]
    DISP --> WR
    RT1 --> STO[Storage_Adapter home prefix]
```

### Policy and fenced-transaction positions

Home uses no new policy mechanism. `home_valve_close` has Sensitivity `device_actuation` and `approval_mandatory` true. Rule 4 of the mission-engine `PolicyEvaluator.evaluate` returns `require_approval` when an allow rule matches a Tool in the Approval_Required_Class, and the `approval_mandatory` step (mission-engine R25) returns `require_approval` for the Tool whatever a rule says, so approval is mandatory twice over [R13.1]. The default rule for `home` (Roles `member`, `admin`, `owner`, `allow_self_approval` false) carries `approval_ttl_seconds` equal to 300 and is loaded with the other Home policies [R12.8]. The mission-engine start-up check treats the Effective_Approval_TTL of the app (`ZOGO_APPROVAL_TTL_SECONDS_HOME` when set, otherwise `ZOGO_APPROVAL_TTL_SECONDS`) as a ceiling and quarantines a rule whose TTL is greater (R11.13), and an Approval uses the smaller of the rule value and the ceiling (R11.14, R11.15). Home therefore has no TTL variable: a deployment sets `ZOGO_APPROVAL_TTL_SECONDS_HOME` to 300 for the 300-second demonstration, and Cloud can use another value in the same deployment.

At startup Home evaluates a sample Action_Context for the Role `member` and checks the mission-engine start-up results. Containment is disabled with 503 `containment_policy_misconfigured` when the result is not `require_approval`, when `home_valve_close` is in the set of disabled Tools (R25.5), or when its only matching rule is quarantined with `approval_ttl_mismatch`. The mission-engine answer 503 `feature_disabled` for `home_containment` maps to the same code [R12.9].

Two adapters use the FencedTxFactory of mission-engine R27: `home_valve_close` changes simulator state and writes `home_containment` in the same transaction as the Action_Receipt, and `home_readback_collect` advances the Virtual_Clock under auto-advance. Both are registered with `db_writing` `app_home`. The Worker passes the factory in `ToolContext.fenced_tx_factory` (agent-runtime R7.12). For `home_valve_close` it is supplied only to the ActionExecutor call after the Action_Intent commit (mission-engine R27.8, agent-runtime R7.13), and neither adapter lets it reach a log, event, row or tool result (agent-runtime R7.14) [R13.16]. When the Worker supplies no factory, `HomeFeatureFlags.containment_enabled` is false and every containment request returns 503 `containment_disabled`. This is a runtime degradation. Registry, simulator, ingestion, rules, incidents and investigation stay available.

## Components and Interfaces

### Settings

The variables of the table in [R21] and the seven Max_Age variables of [R3] are added to the platform `Settings` model, validated at startup and listed in `.env.example`. `HomeSettings` exposes typed values. Invalid values exit non-zero with one log record per variable that names the variable and omits its value [R21.1]. A test fails for a setting missing from `.env.example` [R21.2]. Cross-field rules: tolerate skew at most reject skew; settle seconds less than window seconds. `ZOGO_HOME_ACTION_PROVIDER` accepts only `simulator` [R11.2]. The approval TTL is not a Home setting: Home uses the mission-engine per-app override `ZOGO_APPROVAL_TTL_SECONDS_HOME`, set to 300 for Home, as the ceiling for its rule value of 300 [R12.8]. The names `ZOGO_DATABASE_URL_HOME`, `ZOGO_STORAGE_ACCESS_KEY_HOME` and `ZOGO_STORAGE_SECRET_KEY_HOME` come from the platform naming function and are validated by it [R1.12].

### Clock and PRNG [R1.5, R4.1, R4.2]

```python
class Clock(Protocol):
    def now(self) -> datetime: ...          # timezone-aware UTC

class VirtualClock:
    def __init__(self, start: datetime): ...
    def advance(self, seconds: int) -> datetime        # seconds >= 1, never negative

def derive_noise(seed: int, sensor_ref: str, step_index: int, noise_bound: Decimal) -> Decimal:
    # digest = sha256(f"{seed}:{sensor_ref}:{step_index}"), mapped to [-bound, +bound], 4 dp
```

API handlers use `SystemClock`. A Simulation uses its own `VirtualClock` whose instant is stored in `home_simulation.virtual_now`. Ingestion for a simulated Household reads the Clock of the Simulation, so rules, freshness and expiry all follow virtual time. For a Household with no running Simulation, the `SystemClock` is used. The class that picks the Clock is `ClockResolver.for_household(tx, household_id)`.

### Registry repositories and privacy validators [R2]

Each entity has a create model with `extra="forbid"` holding exactly the allowed fields of the table in [R2]. Repositories subclass `TenantRepository`, apply the tenant and app predicate to every statement, and never accept `tenant_id` or `app_id` from a caller.

```python
FORBIDDEN_FIELD_NAMES = frozenset({"email","phone","address","street","postcode","latitude","longitude",
                                   "gps","camera","video_url","image","audio","birth_date","ssn","photo"})

def find_forbidden_field(body: JsonValue) -> str | None            # any nesting depth, first path or None
def detect_personal_data(text: str) -> PersonalDataKind | None     # email, phone (>= 7 digits), street address
def sanitise_text(text: str, max_len: int) -> SanitiseResult       # replaces control chars, rejects bidi U+202A..202E, U+2066..2069
```

Order of checks in a create route: forbidden field name (422 `personal_data_field_rejected`), model validation (422 `validation_error`), `capabilities` field on Device (422 `capability_declared_by_client`), type lists (422 `device_type_unsupported`), free-text pattern (422 `personal_data_detected`, details name the field only), sanitiser (bidi gives `validation_error`), scope of referenced ids (404 `not_found`), registry limits (422 `registry_limit_exceeded`) [R2.1 to R2.8]. Error details name field paths, never submitted values. Every successful create writes one Audit_Event with no free-text value [R2.11].

### Reading schema and sensor catalog [R3]

```python
class ReadingIn(BaseModel):
    model_config = ConfigDict(extra="forbid")
    event_id: UUID; sensor_id: UUID; observed_at: AwareDatetimeUtc
    value: Decimal; unit: str; quality: Quality; source: Source; simulated: bool

SENSOR_CATALOG: Mapping[SensorType, CatalogEntry]     # unit, min, max, default max-age, setting name

def validate_reading(r: ReadingIn, sensor: SensorRef, now: datetime, s: HomeSettings) -> ReadingError | None
def canonical_form(r: StoredReading) -> bytes          # RFC 8785, value as 4-place decimal string
def checksum(r: StoredReading) -> str                  # lowercase hex SHA-256 of canonical_form
def confidence(quality: Quality) -> Decimal            # good 1.00, degraded 0.60, bad 0.00
```

`device_id`, `sensor_type`, `tenant_id` and `app_id` are not accepted in the body and come from the registered Sensor [R3.2]. Booleans in the catalog use values 0 and 1. `value` is stored as `numeric(12,4)`. A `bad` Reading is stored but excluded from rules, freshness and readback [R3.6]. A `degraded` Reading never triggers a rule and may corroborate only where the catalog says so. In `home-rules-v1` no rule accepts a degraded corroboration, so degraded Readings are excluded everywhere except the Limitation `reading_quality_degraded` on an Incident that cites one [R3.7].

### Ingestion service [R6, R7]

```python
class IngestionService:
    async def ingest(self, ctx: RequestContext, batch: ReadingBatch, *, origin: Literal["api","simulator"]) -> IngestResult
```

The API route and the Simulator call the same method, so a Reading rejected by the endpoint for a given reason is rejected with the same code from the Simulator [R6.21]. Steps inside one `scoped_transaction`:

1. Resolve the Clock for the Household of each Sensor. Reject at the router level with 413, 415, 422 (`batch_too_large`, `validation_error`), 429 and the client scope checks (`client_tenant_id_rejected`, `client_app_id_rejected`) [R6.3 to R6.5, R6.16, R6.17].
2. For each entry in order: schema validation, sensor lookup in the tenant and app (`sensor_not_found`, same shape for another tenant, another app and a missing id), sensor status (`sensor_disabled`), `simulated` against `source` (`simulated_flag_mismatch`), real-reading switch (`real_readings_not_enabled`), unit, finiteness, range [R6.6 to R6.8].
3. Compute `effective_at` with the pure `effective_at(observed_at, now, s)`: reject `reading_too_old` when earlier than `now` minus backfill, reject `reading_in_future` when later than `now` plus reject skew, set `clock_skew_adjusted` and use `received_at` when later than `now` plus tolerate skew, otherwise `observed_at` [R6.12 to R6.14].
4. `INSERT ... ON CONFLICT (tenant_id, app_id, event_id) DO NOTHING RETURNING`. On no returned row, read the stored checksum. Equal gives `duplicate` with no state change. Different gives `event_id_conflict` and the stored Reading is untouched [R6.9 to R6.11].
5. For each accepted Reading set `out_of_order` when its `effective_at` is earlier than the latest accepted `effective_at` of the Sensor, update `home_sensor_state` with a conditional greatest-wins update [R6.15, R7.1].
6. Run the rule engine over the affected Sensors and Zones and write Rule_States, Incidents, Incident_Signals and Audit_Events in the same transaction [R8.10].

A sliding-window limiter (pure over the Clock and a counter table `home_rate_window`) enforces 120 per Sensor and 600 per Household per 60 seconds and returns `Retry-After` between 1 and 60. A rate-limited request stores no Reading [R6.16]. Concurrent duplicate submissions are serialised by the unique constraint, so 20 concurrent copies give one `accepted` and 19 `duplicate` [R6.11]. `correlation_id` of each Reading equals the request Correlation_ID [R6.18].

### Freshness tracker [R7]

```python
def age_seconds(last_seen_at: datetime | None, now: datetime) -> int | None     # never below 0
def freshness_state(last_seen_at, now, max_age: int, offline_factor: int) -> Literal["fresh","stale","offline"]
def is_current(effective_at: datetime, now: datetime, max_age: int) -> bool     # age <= max_age
def device_online(device_type, sensor_states, now, settings) -> bool
```

Freshness is computed at read time from the injected Clock and is never stored, so a Virtual_Clock advance changes the displayed state with no write [R7.3]. `last_seen_at` is the greatest `effective_at` of an accepted non-`bad` Reading. A Sensor with no Reading is `offline`. `confidence` in `sensor-status` follows the quality map and is 0.00 for a Sensor with no Reading [R7.6]. A valve device is `online` when its `valve_position` Sensor is `fresh`. A hub is `online` when any of its Sensors is `fresh` [R7.7].

### Rule catalog and engine [R8]

```python
@dataclass(frozen=True)
class Rule:
    rule_id: str; sensor_type: SensorType; trigger: TriggerSpec; clear: ClearSpec; signal_severity: Severity

CATALOG_VERSION = "home-rules-v1"

def evaluate(readings_by_sensor, rule_states, topology, now, settings) -> RuleOutcome   # pure
def correlate(active_rules, topology, sensor_freshness, latest_values) -> list[IncidentDraft]   # pure
```

`evaluate` orders Readings by (`effective_at`, `event_id`) ascending, keeps only Readings with `quality` `good` that are current at `now`, and applies each rule to consecutive series of one Sensor. A series ends at a missing or `bad` Reading. The trigger needs the stated count and span. The clear needs 3 consecutive Readings below the clear threshold over at least 60 seconds. A single Reading below the trigger threshold never clears a rule (hysteresis) [R8.4]. When a Sensor becomes stale or offline, the Rule_State stays `active` and the Incident gets `sensor_stale` or `sensor_offline` [R8.5]. HS-02 compares the latest current temperature with the lowest temperature of the same Sensor in the preceding 120 seconds.

`correlate` applies HX-01 to HX-06 in the table of [R8]. Severity of an Incident is the maximum over applicable outcomes and never lowers while the Incident is open or acknowledged [R8.8]. An Ambiguity_Code is removed only when HX-01 or HX-02 applies [R8.9]. HS-02 alone creates no Incident. Evaluation reads no model output and no free text [R8.1, R16.1].

The engine is re-run over the stored Readings of the affected Sensors in canonical order after every ingest that touches them. Because the function depends only on the set of stored Readings and `now`, the arrival order of a batch cannot change the result [R6.19].

### Incident assessor and limitations [R9]

```python
def decide_incident_changes(drafts, open_incidents, now, cooldown) -> list[IncidentChange]   # pure
def derive_limitations(incident_view, sensor_freshness, devices, now) -> list[Limitation]    # pure
def select_actions(hazard_type, assessment_basis) -> list[ActionId]                          # pure
```

At most one Incident per (Household, Zone, `hazard_type`) has status `open` or `acknowledged` [R8.6]. A new trigger within `ZOGO_HOME_INCIDENT_COOLDOWN_SECONDS` of a clearance-based resolution reopens the same Incident and increments `reopen_count` [R8.7]. `status` changes only by clearance (all Rule_States cleared for at least 60 seconds of Clock time), reopening and the resolution endpoint, never by a model statement or Mission state [R9.11]. A database CHECK on commit requires at least one `home_incident_signal` per Incident [R9.1]. An Incident is created only from `good` Readings current at the evaluation instant [R9.2].

`derive_limitations` returns the codes of the table in [R9] from persisted records and the Clock instant. `not_certified_safety_system` appears exactly once on every Incident and report. `recommended actions` come from the catalog by `hazard_type` plus REC-A1 for ambiguous Incidents, ordered by Action_Id [R9.4]. No model text becomes an action.

### Simulator [R4]

```python
class ScenarioStep(BaseModel):   # extra=forbid
    t_offset_seconds: int; sensor_ref: str; value_fn: ValueFn; noise_bound: Decimal; annotation: str | None

class Scenario(BaseModel):       # extra=forbid
    scenario_id: str; scenario_version: Literal[1]; household_template: HouseholdTemplate; steps: list[ScenarioStep]

def generate_stream(scenario, seed, failure_mode, simulation_id, from_t, to_t, device_state) -> list[ReadingIn]   # pure
def print_scenario(s: Scenario) -> bytes                      # canonical form
```

`generate_stream` is pure. It reads no wall clock, environment or network. Each noise term comes from `derive_noise`. Each `event_id` is the UUID version 5 of `{simulation_id}:{sensor_ref}:{step_index}` in `ZOGO_HOME_NAMESPACE` [R4.2, R4.4]. The valve position, water flow and gas flow Readings are functions of the Scenario and of `home_sim_device_state.valve_state`, so a closed valve changes later Readings (unless the Failure_Mode keeps it open). Golden files `tests/fixtures/home/golden/{scenario_id}.json` hold the canonical stream and must match on Windows and Linux [R4.3, R4.15].

`SimulationService`:

- `create` (admin, owner): validate `scenario_id` (`scenario_unknown`), `failure_mode` (`failure_mode_unknown`), single running Simulation per Household (409 `simulation_already_running`), register Zones, Sensors and Devices with `simulated` true, set `simulation_mode` true, store the start instant as `virtual_now` [R4.8, R4.10, R4.11].
- `advance` (member and above): `seconds` from 1 to `ZOGO_HOME_SIM_MAX_ADVANCE_SECONDS` (422 `advance_too_large` or `validation_error`, clock unchanged), 409 `simulation_not_running` when stopped. Emits all Scenario_Steps due in the interval in ascending `t_offset_seconds`, submits them through `IngestionService.ingest(origin="simulator")` in one batch sequence, then stores the new `virtual_now` [R4.5, R4.6, R4.12].
- `stop` (admin, owner) sets `status` to `stopped`.
- No background ticker exists. The clock moves only through `advance` or the auto-advance of the readback collector [R4.13].

Eight Scenarios ship with the expected Incidents of the table in [R4]. The scenarios `duplicates_out_of_order_v1` and `injection_labels_v1` are variants whose Incident sets must equal their clean counterparts [R4.14].

### Hazard investigation agent and citation validator [R10]

The AgentDefinition is fixed by the table in [R10] and built in `agent/definition.py`. `model_profile` is read from `ZOGO_HOME_MODEL_PROFILE`, no model identifier appears, `delegates_to` is empty, and `verification_expectations` equal the four rules of the Mission_Type so the AgentRegistry cross-check passes [R10.3].

```python
class HomeInvestigationInput(BaseModel):  model_config = ConfigDict(extra="forbid"); incident_id: UUID; as_of: datetime
class Hypothesis(BaseModel):              hypothesis_code: Literal["hazard_likely","benign_likely","sensor_fault_likely","inconclusive"]
                                          explanation: constr(min_length=1, max_length=800); evidence_ids: conlist(UUID, min_length=1, max_length=20)
class HomeInvestigationOutput(BaseModel): summary: constr(min_length=1, max_length=1000); hypotheses: conlist(Hypothesis, max_length=5)
                                          recommended_next_step: Literal["monitor","request_containment_review","dismiss_review","check_sensor"]
                                          uncertainties: conlist(constr(max_length=300), max_length=10)
```

The output has no field for a severity, a status, a Tool name, a device id or an action [R10 table]. Read Tools of the agent: `home_incident_get`, `home_readings_collect`, `home_sensors_get_status`, `home_devices_list_capabilities`. All have Sensitivity `read`, `additionalProperties` false and no `tenant_id`, `app_id` or `mission_id` property [R10.4]. Household names, labels and notes reach the agent only inside Untrusted_Blocks of kind `other` or `tool_output`, never in `instructions` [R10.5].

`CitationValidator.validate(output, mission_ctx)` runs after schema validation: each `evidence_ids` entry resolves in the Mission of the Request_Context tenant and app and was returned by a Tool call of the same Agent_Run, and `ClaimsGuard` finds no banned phrase. Failure goes to the agent-runtime repair path. After `max_repair_attempts` (2), or when the profile is unset or disabled, the Task succeeds with `{"status":"unavailable","error_code":...}`, the template explanation is used and `explanation_unavailable` is added [R10.6, R10.7]. A model explanation is stored with `generated_by` `model` and `source_of_truth` false, a template with `generated_by` `template` [R10.8]. Nothing in the agent output is copied into an Incident, a check, a Containment or a Mission state, and `recommended_next_step` creates no Mission, Proposed_Action or Approval [R10.9, R10.10]. As in Cloud, the extra citation checks run in the `investigate` Task after the runtime returns (Resolved Decision 6).

### Claims guard and SIMULATED enforcement [R5]

```python
SIMULATION_BANNER = "SIMULATED: this household, these readings and any action are produced by a simulator. No physical device is operated."
DISCLAIMER_TEXT = "ZOGO Home is a demonstration. It is not a replacement for smoke alarms, certified safety systems, emergency services or human judgment."

def first_match(text: str) -> int | None             # index of the first banned pattern, case-insensitive
def guard(text: str, template: str) -> GuardResult   # template + flag when banned
```

`banned_phrases.json` holds at least the eleven patterns of [R5.12], with bounded quantifiers and a long-input test against catastrophic backtracking. The two constants are excluded by whole-string equality, and every other string is checked [R5.13]. The guard runs before a string is returned, stored or sent: explanations, templates, recommendation text, Approval descriptions, verification reasons and report narrative. On a match by model text the guard returns the template, adds `explanation_unavailable` and writes `home_claim_rejected` with the pattern index and no matched text [R5.15]. The `home.claims_policy` Verifier repeats the check on stored strings [R15.5].

Structural SIMULATED enforcement:

| Layer    | Mechanism                                                                                                                                                | Req          |
| -------- | -------------------------------------------------------------------------------------------------------------------------------------------------------- | ------------ |
| Database | `simulated boolean NOT NULL` without default on eight tables. CHECK on `home_reading`: `(source = 'simulator') = simulated`. Trigger on Incident.        | R5.1 to R5.4 |
| API      | `simulated` is a required property of every Home response type of the kinds listed. A test enumerates OpenAPI schemas and fails on a missing property.   | R5.5         |
| Mission  | `simulated` in Evidence provenance, `[SIMULATED]` start of the Action_Summary description, `simulated` in Home events. `home.simulated_flag_consistent`. | R5.6 to R5.8 |
| UI       | `SimulatedRecord` component requires the boolean. A record without it renders only `Record rejected: missing simulation flag` with `role="alert"`.       | R5.9, R5.10  |

### Device capability registry and action provider [R11]

```python
class DeviceActionProvider(Protocol):
    provider_id: str
    async def discover_capabilities(self, device: DeviceRef) -> list[CapabilitySpec]
    async def execute(self, action: ProviderAction, idempotency_key: str) -> ProviderReceipt
    async def read_state(self, device: DeviceRef) -> DeviceState

PROVIDERS: Mapping[str, DeviceActionProvider] = {"simulator": SimulatorActionProvider(...)}   # explicit, no dynamic import
```

`DeviceCapabilityRegistry` stores one `home_device_capability` row per discovered Capability with `discovered_by`, `discovered_at` and `precondition_codes`. A client can never declare a Capability [R2.5, R11.4]. The simulator discovers `close_valve` for `water_shutoff_valve` and `gas_shutoff_valve` and nothing for `sensor_hub` [R11.5]. `CloseValveParameters` has `extra="forbid"` and the fields `device_id`, `capability` (constant), `incident_id` and `simulated` (constant true), with no float [R11.6]. A Device without the stored Capability cannot close a valve (`capability_not_supported`) [R11.9].

`SimulatorActionProvider.execute` is idempotent by key. Behaviour by Failure_Mode [R11.11]:

| Failure_Mode       | Receipt                                  | `valve_state`                      | Resulting Mission path                                                   |
| ------------------ | ---------------------------------------- | ---------------------------------- | ------------------------------------------------------------------------ |
| `none`             | `accepted`, `applied_at` virtual instant | `closed`                           | readback passes, `succeeded`                                             |
| `valve_stuck_open` | `accepted`                               | stays `open`                       | readback shows flow, check `failed`, `failed` with `verification_failed` |
| `device_timeout`   | none, call times out                     | unchanged unless the Scenario says | intent `unresolved`, `needs_attention`                                   |
| `provider_error`   | provider error class 5xx                 | unchanged                          | provider call made, outcome `unknown`, intent `unresolved`, `needs_attention`, no state change                                   |

The receipt holds `receipt_id` (UUID version 5 of the idempotency key), `device_id`, `operation`, `status`, `applied_at`, `idempotency_key` and `simulated` true [R11.13]. The provider reads no field of an action response when generating Readings: Readings come from `home_sim_device_state` and the Scenario [R11.10]. A contract suite (`tests/contract/test_device_provider.py`) covers discovery, key idempotency, refusal of an unknown Capability and refusal of a disabled Device, and every future provider must pass it [R11.14]. `docs/HOME-REAL-DEVICE-GATE.md` lists the preconditions for a real provider [R11.3].

### Containment preconditions and request flow [R12]

```python
@dataclass(frozen=True)
class PrecheckInput:
    device: DeviceView; capabilities: frozenset[str]; incident: IncidentView
    valve_position: ReadingView | None; device_online: bool; zone_id: UUID

def check_preconditions(p: PrecheckInput, now: datetime, s: HomeSettings) -> Reason | None   # pure
```

Checks run in this fixed order and the first failure is returned: `capability_not_supported`, `device_disabled`, `device_offline`, `valve_not_open` (latest current good `valve_position` Reading has value 0), `incident_not_actionable` (status not open or acknowledged), hazard and device type pair (`no_actuator_available` for `fire_smoke`, `device_scope_mismatch` for a mismatching pair), zone in `serves_zone_ids` (`device_scope_mismatch`) [R12.3]. The same function runs in the route (HTTP 422 `containment_not_available` with `details[0].reason_code`) and again in the `home_valve_close` adapter immediately before the provider call, where a failure raises a definitive error `precondition_failed` with no provider call [R12.2, R13.4].

Request flow: role check, `Idempotency-Key` check, startup flags (503 `containment_disabled` or `containment_policy_misconfigured`), acknowledgement rule (409 `acknowledgement_required` for an ambiguous Incident that is not acknowledged), preconditions, non-terminal duplicate (409 `containment_already_requested`), then create the Mission and the `home_containment` row in one transaction. Parameters of the Proposed_Action come only from persisted records [R12.7]. The Approval description is a fixed template that starts with `[SIMULATED]` and names the device id, a sanitised device label (at most 60 characters), the Zone id, the Incident id, `hazard_type` and `severity` [R12.11].

`containment_status(mission, intent)` is a pure read-time function. It maps: no Containment to `none`; Mission `awaiting_approval` to `awaiting_approval`; `running` with intent not `confirmed_applied` to `executing`; `verifying`, or `running` with intent `confirmed_applied`, to `verifying`; `succeeded` to `verified_contained`; `failed` with `verification_failed` to `verification_failed`; `failed` with `approval_denied` or `approval_expired` to `denied`; `needs_attention` to `needs_attention`; `cancelled` to `cancelled`; any other `failed` to `action_failed` [R12.12].

### Valve-close tool and readback collector [R13, R14]

`home_valve_close` is registered with Sensitivity `device_actuation`, `idempotent_safe` false, permission `home.valve.actuate`, `approval_mandatory` true, `db_writing` `app_home` and input schema `CloseValveParameters` [R13.1]. It is called only by the mission-engine `ActionExecutor`. The executor performs policy re-evaluation, membership recheck, Action_Hash recomputation and approval consumption before the intent insert [R13.5]. The adapter then:

1. opens its fenced transaction through `ToolContext.fenced_tx_factory`, and raises a DefinitiveAdapterError `fenced_tx_unavailable` before any provider call when it is `None`;
2. re-runs `check_preconditions` at the current Clock instant [R13.4];
3. calls `SimulatorActionProvider.execute(action, idempotency_key)` with the key `{mission_id}:{task_id}:{operation_index}` [R13.6];
4. on a receipt, updates `home_sim_device_state` and writes `receipt_id` and `applied_at` to `home_containment` in the same fenced transaction as the Action_Receipt [R13.7].

A second call with a stored key makes no provider call and returns the stored result [R13.8]. After a timeout or a 5xx once the provider call has started, `provider_call_made` is true, the outcome is `unknown`, the intent becomes `unresolved` and the Mission goes to `needs_attention`. A failure before the provider call (`precondition_failed`, `fenced_tx_unavailable`) raises a DefinitiveAdapterError with `provider_call_made` false, the intent becomes `confirmed_not_applied` and the Task fails (mission-engine R13.14). No automatic retry is made [R13.10, R13.15]. Reconciliation `resume` or `confirm_applied` needs at least one `observed` Evidence_Item produced by `home_readback_collect` after `applied_at` [R13.11].

`home_readback_collect` (Sensitivity `read`, permission `home.readback.read`) runs in the `observe` Task. It is registered with `db_writing` `app_home`, so it receives a FencedTxFactory although its Sensitivity is `read` (agent-runtime R7.12). It polls at most `ZOGO_HOME_OBSERVE_MAX_POLLS` times. Under `auto_advance` it advances the Virtual_Clock by `ZOGO_HOME_SIM_STEP_SECONDS` before each poll after the first through the fenced factory. In virtual mode it never waits on a wall clock [R14.3]. It creates one `observed` Evidence_Item per Sensor, with provenance holding `simulated`, `sensor_id`, `device_id`, `reading_event_ids`, `window_start`, `window_end` and `max_age_seconds`, `source` equal to `simulator:{scenario_id}:{sensor_id}`, `locator` equal to `readings:{first_event_id}..{last_event_id}`, and stores the content under `home/{tenant_id}/` [R14.4]. A retry after a Lease expiry meets unique keys and leaves no duplicate [R15.11].

### Verifiers [R14, R15]

```python
@dataclass(frozen=True)
class ReadbackCriteria:
    applied_at: datetime | None; settle: int; window: int; min_flow: int; min_position: int; flow_max: Decimal

def counting_readings(readings, sensor_id, c: ReadbackCriteria, now: datetime, max_age: int) -> list[ReadingView]
def verdict_valve_closed(counting, c) -> Verdict      # passed | failed(reason) | skipped(reason)
def verdict_flow_stopped(counting, c) -> Verdict
def verdict_readback_fresh(cited, c) -> Verdict
```

A Reading counts only when `quality` is `good`, `effective_at` is later than `applied_at + settle` and at most `applied_at + window`, and its age at the verification instant is at most its Max_Age [R14 table, R14.8]. The inputs of a Verifier hold the Incident id, the Device id, `applied_at` and the criteria. They hold no receipt `status`, no provider response field and no model text [R14.2].

| Verifier                         | Passes                                                                                                                                           | Failed reason               | Skipped reasons                                                     |
| -------------------------------- | ------------------------------------------------------------------------------------------------------------------------------------------------ | --------------------------- | ------------------------------------------------------------------- |
| `home.valve_closed_confirmed`    | last `min_position` counting `valve_position` Readings all have value 1                                                                          | `valve_position_not_closed` | `insufficient_fresh_readings`, `sensor_offline_during_verification` |
| `home.flow_stopped`              | last `min_flow` counting flow Readings (`flow_rate` or `gas_flow` by hazard) all below the threshold                                             | `flow_not_stopped`          | `insufficient_fresh_readings`                                       |
| `home.readback_fresh`            | every cited Reading is later than `applied_at + settle`                                                                                          | `readback_stale`            | `receipt_time_missing`                                              |
| `home.simulated_flag_consistent` | every simulator-sourced Evidence_Item, intent and Containment has `simulated` true and `[SIMULATED]` descriptions                                | -                           | -                                                                   |
| `home.claims_policy`             | no stored explanation, template, summary or report string matches the banned list                                                                | -                           | -                                                                   |
| `home.evidence_complete`         | each cited Evidence_Item has `source`, `locator`, `checksum`, matching `provenance.simulated`, and each cited Reading resolves in tenant and app | -                           | -                                                                   |
| `home.no_personal_data`          | no stored Evidence object, event payload or tool result matches the personal-data patterns                                                       | -                           | -                                                                   |

A Verifier that raises, times out after `ZOGO_VERIFIER_TIMEOUT_SECONDS` or lacks a prerequisite yields `skipped`. A failed required check gives Mission `failed` with `verification_failed`. A skipped check or missing check gives `needs_attention` under mission-engine M12 [R14.9, R14.10]. A failed or `needs_attention` containment leaves the Incident `status` unchanged [R14.15]. No Home API field, UI text or report field states containment from the receipt alone [R14.11].

### Report projection [R17]

```python
def build_report(view: IncidentSnapshot, as_of: datetime) -> IncidentReport    # pure
def render_report(r: IncidentReport) -> bytes                                  # RFC 8785
```

`IncidentReport` uses `extra="forbid"` and `report_version` 1. It holds `incident_id`, `as_of`, `catalog_version`, `simulated`, `simulation_banner`, `disclaimer`, `incident`, `limitations`, `containment` (status, `mission_id`, Approval `action_summary`, `requester_issuer`, `requester_subject`, `approver_issuer`, `approver_subject`, `decided_at`, `receipt_id`, checks), `explanations` (with `generated_by`, `source_of_truth`, `evidence_ids`) and `complete` [R17.8]. Every section except `explanations` comes from persisted structured records. `complete` is true only when every linked Mission is terminal [R17.11]. A simulated Incident whose record lacks `simulated` raises `SimulationFlagMissingError`, which maps to 500 `internal_error` [R17.10]. The Mission_Report of the mission engine stays available for the same Mission.

### Observability [R20]

Spans `zogo.home.ingest`, `zogo.home.rules`, `zogo.home.simulate` and `zogo.home.verify` nest under the request or Task span. Attributes are ids and codes only. Metrics `zogo_home_readings_total`, `zogo_home_ingest_rejections_total`, `zogo_home_incidents_total`, `zogo_home_containment_total` and `zogo_home_claims_rejected_total` use bounded labels. Logs carry identifiers, codes and counts, never labels, notes, names or Reading values [R20.1 to R20.3]. With `OTEL_EXPORTER_OTLP_ENDPOINT` unset no connection opens [R20.7].

## Data Models

All Home tables live in the schema `app_home`, are created by one Alembic revision `home_safety_0001` that depends on the cloud-security head, and carry `tenant_id uuid NOT NULL` and `app_id text NOT NULL CHECK (app_id = 'home')`. Evidence_Items, Missions, Approvals, Action_Intents, Action_Receipts, Verification_Checks and events stay in the `platform` schema of the mission engine. Exact syntax belongs to the migration author.

### RLS and grants [R18.1, R18.3, R18.4]

```sql
-- applied to each Home_Entity t
ALTER TABLE app_home.t ENABLE ROW LEVEL SECURITY;
ALTER TABLE app_home.t FORCE ROW LEVEL SECURITY;
CREATE POLICY tenant_app_isolation ON app_home.t
  USING (tenant_id = platform.current_tenant() AND app_id = platform.current_app())
  WITH CHECK (tenant_id = platform.current_tenant() AND app_id = platform.current_app());
```

`platform.current_tenant()` and `platform.current_app()` read `current_setting('zogo.tenant_id', true)` and `current_setting('zogo.app_id', true)`, set with `set_config(..., true)` as the first two statements of `scoped_transaction`. An unset value gives NULL, so no row matches and writes fail.

| Object                                                     | `zogo_app_home`                                                                                                         | `zogo_app_cloud`                        | Migration role |
| ---------------------------------------------------------- | ----------------------------------------------------------------------------------------------------------------------- | --------------------------------------- | -------------- |
| schema `app_home`                                          | `USAGE`                                                                                                                 | none (SQLSTATE `42501` on any `SELECT`) | owner          |
| `home_household`, `home_device`                            | `SELECT, INSERT`, `UPDATE (status, simulation_mode)` on household and `UPDATE (status)` on device                       | none                                    | all            |
| `home_incident`                                            | `SELECT, INSERT`, `UPDATE (severity, status, assessment_basis, ambiguity_codes, reopen_count, limitations, updated_at)` | none                                    | all            |
| `home_simulation`                                          | `SELECT, INSERT`, `UPDATE (status, virtual_now)`                                                                        | none                                    | all            |
| `home_sim_device_state`                                    | `SELECT, INSERT`, `UPDATE (valve_state, updated_at)`                                                                    | none                                    | all            |
| `home_containment`                                         | `SELECT, INSERT`, `UPDATE (receipt_id, applied_at)`                                                                     | none                                    | all            |
| `home_sensor_state`, `home_rule_state`, `home_rate_window` | `SELECT, INSERT, UPDATE`                                                                                                | none                                    | all            |
| `home_reading`                                             | `SELECT, INSERT, DELETE` (DELETE only for the purge command)                                                            | none                                    | all            |
| all other Home_Entity tables                               | `SELECT, INSERT`                                                                                                        | none                                    | all            |

`zogo_app_home` holds no `UPDATE` or `DELETE` on `platform.audit_event` [R20.8]. Home data in storage lives under `home/{tenant_id}/` and the Storage_Adapter rejects other keys with `InvalidStorageKeyError` [R1.12, R18.10]. Every table is registered in the tenant-table registry, which fails if a Home_Entity has no cross-tenant negative test [R18.5].

### Tables

Common columns: `tenant_id`, `app_id`, `created_at timestamptz NOT NULL DEFAULT now()`, and a unique key `(tenant_id, app_id, <pk>)` so children reference parents with `(tenant_id, app_id, id)` and cannot cross tenants. `correlation_id text NOT NULL` equals the Correlation_ID of the writer.

```sql
home_household
  household_id uuid PK, name text CHECK (length(name) BETWEEN 1 AND 60),
  timezone text NOT NULL, region_code text CHECK (region_code ~ '^[A-Z]{2}$'),
  simulation_mode boolean NOT NULL, status text NOT NULL DEFAULT 'active'

home_zone
  zone_id uuid PK, household_id, label text CHECK (length(label) BETWEEN 1 AND 60),
  zone_type text CHECK (zone_type IN ('kitchen','bathroom','basement','utility','living','bedroom','garage','other'))

home_device
  device_id uuid PK, household_id, device_type text CHECK (device_type IN ('water_shutoff_valve','gas_shutoff_valve','sensor_hub')),
  label text CHECK (length(label) BETWEEN 1 AND 60), note text CHECK (length(note) <= 200),
  serves_zone_ids uuid[] NOT NULL CHECK (cardinality(serves_zone_ids) BETWEEN 1 AND 10),
  status text NOT NULL CHECK (status IN ('active','disabled')), simulated boolean NOT NULL

home_sensor
  sensor_id uuid PK, household_id, zone_id, device_id uuid NULL,
  sensor_type text CHECK (sensor_type IN ('water_leak','flow_rate','gas_lel','gas_flow','smoke_obscuration','temperature','valve_position')),
  label text CHECK (length(label) BETWEEN 1 AND 60), status text CHECK (status IN ('active','disabled')), simulated boolean NOT NULL

home_device_capability
  capability_id uuid PK, device_id, capability text CHECK (capability = 'close_valve'),
  precondition_codes text[] NOT NULL, discovered_by text NOT NULL, discovered_at timestamptz NOT NULL,
  UNIQUE (device_id, capability)

home_contact
  contact_id uuid PK, household_id, display_name text CHECK (length(display_name) BETWEEN 1 AND 40),
  contact_role text CHECK (contact_role IN ('occupant','emergency_contact')),
  notify_channel text CHECK (notify_channel IN ('none','in_app'))

home_reading
  event_id uuid, sensor_id, device_id uuid NULL,
  observed_at timestamptz NOT NULL, effective_at timestamptz NOT NULL, received_at timestamptz NOT NULL,
  value numeric(12,4) NOT NULL, unit text NOT NULL,
  quality text CHECK (quality IN ('good','degraded','bad')), source text CHECK (source IN ('simulator','device_adapter')),
  simulated boolean NOT NULL, clock_skew_adjusted boolean NOT NULL DEFAULT false, out_of_order boolean NOT NULL DEFAULT false,
  checksum text CHECK (checksum ~ '^[0-9a-f]{64}$'),
  CHECK ((source = 'simulator') = simulated),                                  -- R5.2
  PRIMARY KEY (tenant_id, app_id, event_id)                                    -- R6.11
-- index (sensor_id, effective_at DESC, event_id), index (received_at) for purge

home_sensor_state
  sensor_id PK, last_seen_at timestamptz NULL, last_value numeric(12,4), last_quality text,
  last_source text, last_simulated boolean, last_event_id uuid

home_rule_state
  sensor_id, rule_id text, state text CHECK (state IN ('active','cleared')), since timestamptz NOT NULL,
  last_event_id uuid, PRIMARY KEY (sensor_id, rule_id)

home_incident
  incident_id uuid PK, household_id, zone_id, hazard_type text CHECK (hazard_type IN ('water_leak','gas_leak','fire_smoke')),
  severity text CHECK (severity IN ('low','medium','high','critical')),
  status text CHECK (status IN ('open','acknowledged','resolved','dismissed')),
  assessment_basis text CHECK (assessment_basis IN ('deterministic','ambiguous')),
  ambiguity_codes text[] NOT NULL DEFAULT '{}',
  CHECK ((assessment_basis = 'ambiguous') = (cardinality(ambiguity_codes) >= 1)),
  limitations jsonb NOT NULL, reopen_count integer NOT NULL DEFAULT 0 CHECK (reopen_count >= 0),
  catalog_version text NOT NULL, opened_at timestamptz NOT NULL, simulated boolean NOT NULL
-- partial unique index (household_id, zone_id, hazard_type) WHERE status IN ('open','acknowledged')   -- R8.6
-- deferrable constraint trigger: each incident has >= 1 incident_signal at commit                      -- R9.1
-- trigger: simulated = false rejected when any signal has simulated = true                             -- R5.4

home_incident_signal
  signal_id uuid PK, incident_id, event_id uuid NOT NULL, rule_id text, role text CHECK (role IN ('trigger','corroboration','conflict')),
  value numeric(12,4), unit text, observed_at timestamptz, checksum text, simulated boolean NOT NULL,
  FK (tenant_id, app_id, event_id) into home_reading ON DELETE NO ACTION
-- copies of value, unit, observed_at, checksum keep the signal readable after a Reading purge (R21.5)

home_simulation
  simulation_id uuid PK, household_id, scenario_id text, scenario_version integer, seed bigint NOT NULL,
  failure_mode text CHECK (failure_mode IN ('none','valve_stuck_open','device_timeout','provider_error')),
  auto_advance boolean NOT NULL, status text CHECK (status IN ('running','stopped')),
  virtual_start timestamptz NOT NULL, virtual_now timestamptz NOT NULL, simulated boolean NOT NULL CHECK (simulated),
  UNIQUE (household_id) WHERE status = 'running'                                  -- R4.11

home_sim_device_state
  device_id PK, valve_state text CHECK (valve_state IN ('open','closed')), updated_at timestamptz, simulated boolean NOT NULL CHECK (simulated)

home_sim_receipt
  idempotency_key text, receipt_id uuid, device_id, status text, applied_at timestamptz, simulated boolean NOT NULL CHECK (simulated),
  PRIMARY KEY (tenant_id, app_id, idempotency_key)                                 -- provider idempotency, R11.12

home_containment
  containment_id uuid PK, incident_id, device_id, mission_id uuid NOT NULL, idempotency_key text NOT NULL,
  applied_at timestamptz NULL, receipt_id uuid NULL, simulated boolean NOT NULL,
  UNIQUE (tenant_id, app_id, mission_id), UNIQUE (tenant_id, app_id, idempotency_key)
-- partial unique index (incident_id, device_id) is not used: terminal duplicates are allowed, the non-terminal check runs in code under an advisory lock

home_rate_window
  scope text, scope_id uuid, window_start timestamptz, count integer, PRIMARY KEY (scope, scope_id, window_start)
```

There is no stored containment status column, no stored freshness column and no stored report. Mission idempotency uses the mission-engine `mission_idempotency` table.

### Indexes

| Index                                                           | Purpose                                    |
| --------------------------------------------------------------- | ------------------------------------------ |
| `home_reading (sensor_id, effective_at DESC, event_id)`         | rule series, sensor reading list, readback |
| `home_incident (household_id, opened_at DESC)`                  | incident list [R9.7]                       |
| `home_incident (household_id, zone_id, hazard_type) WHERE open` | one open Incident per key [R8.6]           |
| `home_incident_signal (incident_id)`                            | incident detail                            |
| `home_rule_state (sensor_id)`                                   | rule evaluation                            |
| `home_containment (incident_id)`                                | containment lookup                         |

### Triggers and migration notes

The migration creates: the Incident `simulated` trigger [R5.4], the deferrable at-least-one-signal constraint trigger [R9.1], the `simulated` CHECKs and the `source` CHECK [R5.1, R5.2]. The upgrade, downgrade to the cloud-security head and upgrade must give a zero-line schema dump difference, with RLS forced on every table and no application role holding `TRUNCATE` [R21.3]. The purge command deletes Readings older than `ZOGO_HOME_READING_RETENTION_DAYS` that no signal of an open or acknowledged Incident links to [R21.5]. Seeds add the `home` app row, default policy rules and the synthetic Occupant fixtures.

## Sequence Diagrams

### Ingest and rule trigger

```mermaid
sequenceDiagram
    participant C as Client or Simulator
    participant API as Route
    participant IS as IngestionService
    participant DB as PostgreSQL
    participant RE as Rule engine
    C->>API: POST readings with Authorization and X-Zogo-App home
    API->>API: role, size, media type, batch, rate limit, scope checks
    API->>IS: ingest(batch)
    IS->>DB: BEGIN, set_config tenant and app
    loop each reading
        IS->>IS: validate, effective_at
        IS->>DB: INSERT ON CONFLICT DO NOTHING
        alt conflict with same checksum
            IS-->>API: duplicate, no state change
        else conflict with other checksum
            IS-->>API: event_id_conflict
        else inserted
            IS->>DB: update sensor state
        end
    end
    IS->>RE: evaluate stored readings in canonical order
    RE-->>IS: rule states and incident drafts
    IS->>DB: rule state, incident, signals, audit, COMMIT
    API-->>C: 200 results and incident_ids
```

### Investigation

```mermaid
sequenceDiagram
    participant U as Member
    participant API as Route
    participant ME as Mission engine
    participant W as Worker
    participant RT as AgentRuntime
    participant CV as CitationValidator
    U->>API: POST investigations with Idempotency-Key
    API->>ME: create home_hazard_investigation
    W->>W: collect and status Tools create observed evidence
    alt Incident is ambiguous
        W->>RT: execute with untrusted blocks, 4 read Tools
        RT-->>W: HomeInvestigationOutput
        W->>CV: evidence ids resolve, tool-returned, claims guard
        alt valid
            W->>W: store model explanation, source_of_truth false
        else invalid after repairs or no profile
            W->>W: template explanation, explanation_unavailable
        end
    else deterministic
        Note over W: no agent Task
    end
    W->>ME: verification of 4 rules, Mission succeeded
    Note over W: Incident severity and status unchanged by any agent output
```

### Containment approval, execute and verify

```mermaid
sequenceDiagram
    participant U as Member
    participant API as Route
    participant ME as Mission engine
    participant A as Other admin
    participant EX as ActionExecutor
    participant VC as home_valve_close
    participant SP as SimulatorProvider
    participant V as Verifiers
    U->>API: POST containment with device_id and Idempotency-Key
    API->>API: preconditions, acknowledgement rule, flags
    API->>ME: create home_containment and home_containment row
    ME->>ME: precheck Task, then contain Task needs approval
    ME->>ME: approval pending, Mission awaiting_approval, provider calls 0
    A->>ME: POST approvals decision approve
    EX->>EX: policy again, membership, action hash, expiry
    EX->>EX: commit intent intended, consume approval
    EX->>VC: execute via fenced tx
    VC->>VC: preconditions again
    VC->>SP: execute with idempotency key
    SP-->>VC: receipt accepted, applied_at T
    VC->>EX: commit receipt and containment applied_at in one fenced tx
    ME->>ME: observe Task polls readings after T plus settle, auto advance
    ME->>V: valve_closed_confirmed, flow_stopped, readback_fresh, others
    V-->>ME: all passed
    ME->>ME: Mission succeeded, containment_status verified_contained
```

### Failed verification

```mermaid
sequenceDiagram
    participant VC as home_valve_close
    participant SP as SimulatorProvider
    participant OB as readback collector
    participant V as Verifiers
    participant ME as Mission engine
    VC->>SP: execute with failure_mode valve_stuck_open
    SP-->>VC: receipt accepted, valve_state stays open
    OB->>OB: fresh readings after T, flow continues, position 0
    V->>V: flow_stopped failed flow_not_stopped
    V-->>ME: required check failed
    ME->>ME: Mission failed, reason verification_failed
    Note over ME: containment_status verification_failed, Incident status unchanged
    Note over V: receipt status was never an input of any Verifier
```

### Stale readback

```mermaid
sequenceDiagram
    participant OB as readback collector
    participant V as Verifiers
    participant ME as Mission engine
    OB->>OB: flow sensor silent, only readings at or before T plus settle exist
    V->>V: counting set below min_flow, so insufficient_fresh_readings
    V-->>ME: check skipped with reason
    ME->>ME: M12, Mission needs_attention
    Note over ME: backdated readings with zero flow never count
    Note over ME: operator reconciles only with observed evidence after applied_at
```

### Denied or offline device

```mermaid
sequenceDiagram
    participant U as Member
    participant API as Route
    participant PC as check_preconditions
    participant ME as Mission engine
    U->>API: POST containment for an offline device
    API->>PC: evaluate at Clock instant
    PC-->>API: device_offline
    API-->>U: 422 containment_not_available, reason_code device_offline, no Mission, no Approval
    Note over U,ME: a later approval denied or expired gives Mission failed and containment_status denied
    Note over ME: if the device went offline after approval, the adapter re-runs preconditions, makes 0 provider calls and raises precondition_failed
```

### Containment disabled without a fenced transaction factory

```mermaid
sequenceDiagram
    participant S as Startup
    participant F as HomeFeatureFlags
    participant U as Member
    participant API as Route
    S->>F: check that the FencedTxProvider supplies a factory
    F-->>S: none supplied (runtime degradation)
    S->>F: containment_enabled false, log tool name
    U->>API: POST containment
    API-->>U: 503 containment_disabled
    Note over API: registry, simulator, ingestion, rules, incidents and investigation keep working
    Note over S: policy self-check not require_approval gives 503 containment_policy_misconfigured instead
```

## API

All paths are prefixed `/api/v1`. Every request needs a valid token (401 `unauthenticated`), the route is bound to app `home`, and every response carries `X-Correlation-ID`. Every error is an `Error_Envelope` with fixed messages per code. A body or query `tenant_id` different from the Request_Context tenant returns 422 `client_tenant_id_rejected`, and an `app_id` returns 422 `client_app_id_rejected`. A path id that is not a UUID returns 422 `validation_error` [R17.2]. Approval decisions, cancellation, reconciliation, events and the Mission_Report use the mission-engine endpoints and Role rules.

### Endpoints and role matrix [R17]

| Endpoint                                                                                                                                      | viewer | member | admin | owner | Success                                                               |
| --------------------------------------------------------------------------------------------------------------------------------------------- | ------ | ------ | ----- | ----- | --------------------------------------------------------------------- |
| `POST /home/households`, `/zones`, `/sensors`, `/devices`, `/contacts` (nested under the household)                                           | no     | no     | yes   | yes   | 201 created object (with `simulated` for Sensor and Device)           |
| `GET` list and detail of households, zones, sensors, devices, contacts, `GET /home/devices/{id}/capabilities`                                 | yes    | yes    | yes   | yes   | 200, `limit` default 50 max 200, `offset` default 0                   |
| `PATCH /home/devices/{device_id}` body `{status}`                                                                                             | no     | no     | yes   | yes   | 200, Audit_Event with old and new                                     |
| `POST /home/readings`                                                                                                                         | no     | yes    | yes   | yes   | 200 `{results, incident_ids}`                                         |
| `GET /home/households/{id}/sensor-status`, `GET /home/sensors/{id}/readings?since&limit&offset`                                               | yes    | yes    | yes   | yes   | 200 (readings `limit` default 100 max 500, descending `effective_at`) |
| `POST /home/households/{id}/simulations`, `POST /home/simulations/{id}/stop`                                                                  | no     | no     | yes   | yes   | 201 / 200                                                             |
| `POST /home/simulations/{id}/advance` body `{seconds}`                                                                                        | no     | yes    | yes   | yes   | 200 `{virtual_now, emitted, incident_ids}`                            |
| `GET /home/simulations/{id}`                                                                                                                  | yes    | yes    | yes   | yes   | 200                                                                   |
| `GET /home/households/{id}/incidents?status&hazard_type&severity&limit&offset`, `GET /home/incidents/{id}`, `GET /home/incidents/{id}/report` | yes    | yes    | yes   | yes   | 200                                                                   |
| `POST /home/incidents/{id}/resolution`, `/investigations`, `/containment`                                                                     | no     | yes    | yes   | yes   | 200 / 201 or 200 with `Idempotent-Replay: true`                       |

There is no route that lists Readings across Sensors [R17.7]. Request and response shapes:

```json
POST /home/readings        {"readings": [{"event_id":"uuid","sensor_id":"uuid","observed_at":"...Z","value":1,"unit":"bool","quality":"good","source":"simulator","simulated":true}]}
                      200  {"results":[{"event_id":"uuid","status":"accepted|duplicate|rejected","error_code":null}],"incident_ids":["uuid"]}
POST /home/incidents/{id}/containment   {"device_id":"uuid"}   header Idempotency-Key
                      201  {"mission_id":"uuid","incident_id":"uuid","device_id":"uuid","containment_status":"awaiting_approval","simulated":true,"created_at":"..."}
POST /home/incidents/{id}/resolution    {"resolution":"acknowledged|resolved|dismissed","note":"0-200 chars"}
```

### Error codes [R2, R4, R6, R9, R12, R15, R17]

| HTTP | `error.code`                                                                          | Trigger                                                           | Req              |
| ---- | ------------------------------------------------------------------------------------- | ----------------------------------------------------------------- | ---------------- |
| 401  | `unauthenticated`                                                                     | missing or invalid token                                          | R17.4            |
| 403  | `forbidden`, `self_approval_forbidden`                                                | Role not allowed, requester Identity_Key approves own action                   | R17.4, R13.3     |
| 404  | `not_found`                                                                           | id absent, in another tenant or another app (identical body)      | R18.6            |
| 409  | `simulation_already_running`, `simulation_not_running`                                | Simulation state conflicts                                        | R4.11, R4.12     |
| 409  | `incident_not_open`, `containment_in_progress`                                        | resolution on a closed Incident, dismissal during containment     | R9.9, R9.10      |
| 409  | `containment_already_requested`, `investigation_already_requested`                    | non-terminal Mission of the type exists                           | R12.4, R15.10    |
| 409  | `acknowledgement_required`                                                            | ambiguous Incident not acknowledged                               | R12.6            |
| 409  | `idempotency_key_conflict`                                                            | same key, different body                                          | R12.5            |
| 413  | `payload_too_large`                                                                   | body above `ZOGO_HOME_MAX_BODY_BYTES`                             | R6.3             |
| 415  | `unsupported_media_type`                                                              | content type not JSON                                             | R6.4             |
| 422  | `validation_error`, `batch_too_large`, `advance_too_large`                            | body, query or range failed                                       | R6.5, R4.6       |
| 422  | `personal_data_field_rejected`, `personal_data_detected`                              | forbidden field name or pattern                                   | R2.2, R2.3       |
| 422  | `device_type_unsupported`, `capability_declared_by_client`, `registry_limit_exceeded` | registry rules                                                    | R2.4, R2.5, R2.7 |
| 422  | `scenario_unknown`, `failure_mode_unknown`                                            | simulation create                                                 | R4.10            |
| 422  | `containment_not_available`                                                           | precondition failure, `details[0].reason_code` in the seven codes | R12.2            |
| 422  | `client_tenant_id_rejected`, `client_app_id_rejected`                                 | client-supplied scope                                             | R6.17            |
| 429  | `rate_limited`, `mission_quota_exceeded`                                              | rate window or mission limit, `Retry-After` 1 to 60 for the first | R6.16, R17.3     |
| 500  | `internal_error`                                                                      | unhandled, `SimulationFlagMissingError`                           | R17.10           |
| 503  | `containment_disabled`, `containment_policy_misconfigured`                            | no FencedTxFactory supplied, policy or disabled-Tool self-check failed                               | R12.9, R12.10    |

Per-entry ingest codes (inside a 200 body): `reading_schema_invalid`, `unit_mismatch`, `value_not_finite`, `value_out_of_range`, `sensor_not_found`, `sensor_disabled`, `simulated_flag_mismatch`, `real_readings_not_enabled`, `reading_too_old`, `reading_in_future`, `event_id_conflict` [R6.6]. Task-level codes: `precondition_failed`, `tenant_scope_violation`, `incident_without_evidence`, `provider_not_supported`. Every code returned by a Home route is listed in `docs/API-ERRORS.md`, enforced by a test [R17.1].

## Web application

`apps/home-web` is a React, TypeScript (strict), Vite application on the platform Shell. TanStack Query holds server state and Zod validates every response. Requests carry tenant selection only in `X-Zogo-Tenant` [R19.1].

| Route                           | Content                                                                                                                      |
| ------------------------------- | ---------------------------------------------------------------------------------------------------------------------------- |
| `/`                             | household dashboard, sensor freshness table, incident list, `Last updated`, refresh every 10 seconds                         |
| `/registry`                     | registry lists and create forms (admin, owner)                                                                               |
| `/simulation`                   | scenario, seed and failure mode form, advance control, virtual time                                                          |
| `/incidents/:incidentId`        | `ol` timeline, signals with freshness, limitations, assumptions, recommended actions, containment section, approval controls |
| `/incidents/:incidentId/report` | banner, disclaimer, report content                                                                                           |

State handling: loading shows `role="status"` with `Loading`; an Error_Envelope shows `role="alert"` with message and correlation id and moves focus there; empty states use the fixed texts of [R19.4]; success actions show a `role="status"` message naming the id or state. Refresh failing for 30 seconds shows `Live updates paused` [R19.13]. Controls are hidden by Role, and Approve and Deny show only for `admin` or `owner` whose Identity_Key (issuer and subject from `GET /api/v1/me`) differs from `requester_issuer` and `requester_subject`, otherwise the text `Another admin must approve` [R19.11, R19.12]. State, severity and labels are text, never colour alone. The UI shows `Simulated closure reported. Not verified.` while a receipt exists and the Mission has not succeeded, and `Containment verified by simulated sensor readings` only when `containment_status` is `verified_contained` [R19.10]. The Simulation_Banner is the first element of `main` when `simulation_mode` is true, and the Disclaimer_Text is in the footer, at the top of the incident page and in the report [R5.9, R5.14]. Untrusted strings render as escaped text with no `dangerouslySetInnerHTML`, no Markdown conversion and no link activation [R16.7]. Tables use `th scope`, forms have labels, focus is visible, and the page works at 360 pixels without horizontal scrolling [R19.15, R19.16].

## Correctness Properties

_A property is a characteristic or behavior that should hold true across all valid executions of a system-essentially, a formal statement about what the system should do. Properties serve as the bridge between human-readable specifications and machine-verifiable correctness guarantees._

PBT applies to the deterministic core of this feature: the simulator, Reading validation and canonical form, effective-time and freshness functions, the rule engine and correlation, incident assessment, limitations, preconditions, containment status, verifier verdicts, the claims guard, privacy validators, planners, citation validation and report rendering. These are pure or near-pure functions with large input spaces. It does not apply to RLS, grants and triggers, process crashes, wire behaviour, UI rendering and accessibility, observability wiring and CI wiring. Those use integration, example and end-to-end tests in the Testing Strategy.

Reflection on the prework. Criteria about the same pure function were merged. Reading validation criteria (unit, finiteness, range) share one property. The simulated flag criteria (CHECK, trigger, evidence provenance) are one invariant over generated records. Ingestion idempotency and order independence stay separate because they fail differently. Freshness purity and "stale is never current" are separate: the first is a function shape, the second is a cross-cutting guarantee over rules, preconditions and readback. Hysteresis and monotonicity are separate. Verifier verdicts and the aggregation of required checks are separate because one tests the Home Verifiers and the other tests the path to `verified_contained`. Injection resistance (Requirement 16) and agent-output isolation (Requirement 10.9) are merged into one property over generated hostile text.

### Property 1: Simulator determinism and identifiers

For any Scenario, seed, Failure_Mode and Simulation id, generating the stream twice SHALL give byte-identical RFC 8785 JSON, each `event_id` SHALL equal the UUID version 5 of `{simulation_id}:{sensor_ref}:{step_index}` in the fixed namespace, each noise term SHALL lie within the step `noise_bound`, and generating the stream in one interval SHALL equal the concatenation of generating it in any partition of that interval.

**Validates: Requirements 4.1, 4.2, 4.3, 4.4, 4.14, 4.15**

### Property 2: Virtual clock advances by exactly the sum

For any sequence of valid `advance` calls, the Virtual_Clock instant SHALL equal the start instant plus the sum of the advances, SHALL never decrease, and an invalid advance (outside 1 to the maximum) SHALL leave the instant unchanged.

**Validates: Requirements 4.5, 4.6, 4.7**

### Property 3: Scenario round trip

For any valid Scenario, parsing, printing in canonical form and parsing again SHALL give an equal Scenario.

**Validates: Requirements 4.9**

### Property 4: Reading validation follows the catalog

For any Sensor_Type and any candidate Reading, `validate_reading` SHALL accept it if and only if the unit equals the catalog unit, the value is finite and within the catalog range, and every required field is present; otherwise it SHALL return `unit_mismatch`, `value_not_finite`, `value_out_of_range` or `reading_schema_invalid` respectively, and a body containing `device_id`, `tenant_id` or `app_id` SHALL be rejected.

**Validates: Requirements 3.1, 3.2, 3.3, 3.4, 3.10**

### Property 5: Reading canonical round trip and checksum

For any valid stored Reading, serialising to canonical JSON and parsing SHALL give an equal Reading with an equal `checksum`, the checksum SHALL equal the SHA-256 of the canonical bytes, and changing any one of the eight hashed fields SHALL change the checksum.

**Validates: Requirements 3.5, 3.9**

### Property 6: Quality exclusion and confidence

For any set of Readings with mixed quality, rule evaluation, freshness computation and readback selection SHALL ignore every Reading with `quality` `bad` and every `degraded` Reading as a trigger, and `confidence` SHALL equal 1.00 for `good`, 0.60 for `degraded` and 0.00 for `bad` using the lowest quality of a collected set.

**Validates: Requirements 3.6, 3.7, 3.8**

### Property 7: Simulated flag invariant

For any generated Reading, Incident, Incident_Signal, Containment, Evidence_Item and action description, a stored record SHALL have a non-null `simulated`, a Reading with `source` `simulator` SHALL have `simulated` true and one with `source` `device_adapter` SHALL have it false (a mismatch SHALL be rejected with `simulated_flag_mismatch`), an Incident SHALL be `simulated` true whenever any of its signals is, and a simulated action description SHALL start with `[SIMULATED]`.

**Validates: Requirements 5.1, 5.2, 5.3, 5.4, 5.6, 5.8**

### Property 8: Ingestion idempotency

For any Reading and any number of repeated or concurrent submissions with the same `event_id` and checksum, exactly one row SHALL be stored, the first result SHALL be `accepted` and every other `duplicate`, no Rule_State and no Incident SHALL change on a duplicate, and a submission with the same `event_id` and a different checksum SHALL give `event_id_conflict` and leave the stored Reading unchanged.

**Validates: Requirements 6.9, 6.10, 6.11**

### Property 9: Ingestion order independence

For any set of Readings all within the backfill limit and any permutation of their arrival order (and any split into batches), the stored Readings, the final Rule_States and the set of Incidents (hazard type, zone, severity) SHALL be identical, and out-of-order Readings SHALL be flagged `out_of_order` exactly when earlier than the latest accepted `effective_at` of the Sensor at arrival.

**Validates: Requirements 6.15, 6.19, 8.1**

### Property 10: Effective time, backfill and skew

For any `observed_at` and Clock instant, `effective_at` SHALL be `observed_at` unless `observed_at` exceeds the instant plus the tolerate skew, in which case it SHALL equal `received_at` and `clock_skew_adjusted` SHALL be true; a Reading earlier than the instant minus the backfill limit SHALL be rejected with `reading_too_old`, and one later than the instant plus the reject skew SHALL be rejected with `reading_in_future`.

**Validates: Requirements 6.12, 6.13, 6.14**

### Property 11: Rate limiter

For any sequence of submissions with timestamps, the limiter SHALL reject a request exactly when it would raise the count of a Sensor above the Sensor limit or of a Household above the Household limit within the 60-second window, SHALL return a `Retry-After` integer from 1 to 60, and a rejected request SHALL store none of its Readings.

**Validates: Requirements 6.16**

### Property 12: Freshness is a pure, monotone function

For any `last_seen_at`, Clock instant, Max_Age and offline factor, `freshness_state` SHALL be `fresh` when the age is at most Max_Age, `stale` when above Max_Age and at most the factor times Max_Age, `offline` otherwise and for every Sensor with no Reading, the age SHALL never be below 0, the state SHALL be non-decreasing in age in the order `fresh`, `stale`, `offline`, and the value SHALL depend on no stored state.

**Validates: Requirements 7.2, 7.3, 7.8, 7.9**

### Property 13: Stale readings are never current

For any Reading and instant at which its age exceeds its Max_Age, the Reading SHALL NOT satisfy a rule trigger, SHALL NOT count as corroboration, SHALL NOT satisfy a containment precondition and SHALL NOT count toward the Readback, and no Incident SHALL be created from it.

**Validates: Requirements 7.4, 8.3, 9.2, 14.8**

### Property 14: Rule evaluation is deterministic

For any set of stored Readings and Clock instant, evaluating the rules twice SHALL return an identical ordered list of Incident_Signals and Rule_States, and the result SHALL use no model output.

**Validates: Requirements 8.1, 8.2, 8.13**

### Property 15: Hysteresis prevents flapping

For any alternating series of trigger-satisfying and clear-satisfying values with spacing shorter than the clear span, an active rule SHALL NOT be cleared by any single Reading below the trigger threshold, SHALL stay active while its Sensor is stale or offline, and the series SHALL produce at most one Incident with `reopen_count` 0 and no clear event.

**Validates: Requirements 8.4, 8.5, 8.12**

### Property 16: Severity monotonicity

For any Readings that satisfy a trigger, raising a value that already satisfies the trigger SHALL NOT lower the resulting severity, and for any open or acknowledged Incident a later change SHALL NOT lower its severity.

**Validates: Requirements 8.8, 8.13**

### Property 17: At most one open Incident per key, with cooldown reopen

For any sequence of triggers and clears in one (Household, Zone, hazard type), at most one Incident SHALL be open or acknowledged at any time, a new trigger within the cooldown after a clearance resolution SHALL reopen the same Incident and increase `reopen_count` by exactly 1, and a trigger after the cooldown SHALL create a new Incident.

**Validates: Requirements 8.6, 8.7**

### Property 18: Correlation outcomes and ambiguity

For any set of active rules, Sensor freshness and latest values, `correlate` SHALL return the Incident, severity and Ambiguity_Codes of the HX table, `assessment_basis` SHALL be `ambiguous` if and only if the code list is non-empty, and a code SHALL be removed only when HX-01 or HX-02 applies.

**Validates: Requirements 8.9, 9.2**

### Property 19: Every Incident cites evidence

For any created Incident, at least one Incident_Signal SHALL link it to a stored Reading with a copy of `value`, `unit`, `observed_at` and `checksum`, and an Incident without a signal SHALL be rejected with `incident_without_evidence`.

**Validates: Requirements 9.1**

### Property 20: Limitations and recommended actions are derived

For any Incident view, `derive_limitations` SHALL return exactly the codes whose condition holds, `not_certified_safety_system` SHALL appear exactly once, and `select_actions` SHALL return the catalog actions of the hazard type plus REC-A1 for an ambiguous Incident in ascending Action_Id order and no other text.

**Validates: Requirements 9.3, 9.4, 9.12**

### Property 21: Privacy validators

For any JSON body, `find_forbidden_field` SHALL return a path if and only if a key from the forbidden list occurs at any nesting depth; for any free-text value that embeds an email, a number of 7 or more digits or a street address, `detect_personal_data` SHALL flag it, and for any text `sanitise_text` SHALL replace every control character other than newline and tab with U+FFFD, reject any bidirectional override, and return a string within the limit.

**Validates: Requirements 2.2, 2.3, 2.8**

### Property 22: Registry scope and limits

For any registry state and create request, the repository SHALL accept a referenced `zone_id`, `device_id` or `serves_zone_ids` entry only when it belongs to the Household of the path in the Request_Context tenant and app (otherwise the same `not_found` body as for a missing id), and SHALL reject a create that would exceed a registry limit with `registry_limit_exceeded`.

**Validates: Requirements 2.6, 2.7**

### Property 23: Precondition check

For any device, capability set, Incident and valve reading, `check_preconditions` SHALL return no reason if and only if all seven conditions hold, and otherwise SHALL return the reason of the first failing condition in the fixed order, and the same inputs SHALL always give the same result.

**Validates: Requirements 12.3, 13.4**

### Property 24: Containment status derivation

For any Mission state, `state_reason` and Action_Intent status, `containment_status` SHALL equal the single value defined by the mapping of Requirement 12.12, and `verified_contained` SHALL be returned only for a Mission in `succeeded`.

**Validates: Requirements 12.12, 14.11**

### Property 25: No provider call before a valid approval

For any policy decision, approval status, expiry, membership role and recomputed hash, the executor SHALL call the provider fake if and only if the re-evaluated decision is `require_approval` with an approval that is `approved`, unexpired, decided by an Identity_Key other than the requester Identity_Key, and whose hash equals the recomputed hash and the actor still holds `member`, `admin` or `owner` and the preconditions still hold; for any other combination the provider call count SHALL be 0.

**Validates: Requirements 13.2, 13.3, 13.4, 13.5**

### Property 26: Receipt idempotency

For any number of repeated or concurrent executions of one action with one idempotency key, the provider fake SHALL change state exactly once, SHALL return the same receipt (the UUID version 5 of the key), SHALL record `simulated` true, and a second call SHALL make no state change.

**Validates: Requirements 11.12, 11.13, 13.6, 13.8, 13.9**

### Property 27: Failure modes

For any Failure_Mode, the provider SHALL leave `valve_state` `closed` for `none`, unchanged and `open` for `valve_stuck_open`, SHALL return no receipt for `device_timeout`, and SHALL return a provider error with no state change for `provider_error`, and the Readings generated afterwards SHALL depend only on `valve_state` and the Scenario.

**Validates: Requirements 11.10, 11.11**

### Property 28: Readback selection is independent of the action response

For any set of Readings, `applied_at`, settle, window, Max_Age and instant, `counting_readings` SHALL contain a Reading if and only if its quality is `good`, its `effective_at` is later than `applied_at + settle` and at most `applied_at + window`, and its age is at most Max_Age, and for any receipt status value the verdicts SHALL be unchanged.

**Validates: Requirements 14.2, 14.4, 14.8**

### Property 29: Verifier verdicts

For any counting set and criteria, `verdict_valve_closed` SHALL pass only when the last required number of Readings all have value 1, SHALL return `valve_position_not_closed` when enough Readings exist and the latest has value 0, and `insufficient_fresh_readings` when too few exist; `verdict_flow_stopped` SHALL pass only when the last required Readings are all below the threshold, SHALL return `flow_not_stopped` when enough exist and one is at or above it, and `insufficient_fresh_readings` otherwise; `verdict_readback_fresh` SHALL return `readback_stale` when any cited Reading is at or before `applied_at`, and `receipt_time_missing` when `applied_at` is null.

**Validates: Requirements 14.5, 14.6, 14.7, 14.9**

### Property 30: Verification aggregation decides containment

For any combination of the three required containment check results in {`passed`, `failed`, `skipped`, missing} together with the other required rules, the Containment SHALL reach `verified_contained` if and only if every required check has `passed`, any `failed` required check SHALL give `verification_failed`, and otherwise the Mission SHALL be `needs_attention`.

**Validates: Requirements 14.10, 14.13, 14.15**

### Property 31: Banned phrases are caught and constants are exempt

For any string that matches a pattern of the Banned_Phrases_List, `guard` SHALL return the deterministic template and flag `explanation_unavailable` and the emitted event SHALL hold the pattern index and not the matched text; for the Disclaimer_Text, the Simulation_Banner, every Limitation text, every recommended-action text and every template, the guard SHALL find no match, and the exemption SHALL apply only to the whole-string equality of the two constants.

**Validates: Requirements 5.11, 5.12, 5.13, 5.15, 5.16, 15.5**

### Property 32: Untrusted text cannot change facts

For any Scenario and any hostile string placed in a Household name, Zone label, Sensor label, Device label, Device note, Contact display name, Scenario annotation or resolution note, with the model scripted to obey it, the Incident set, severities, Ambiguity_Codes, Rule_States, recommended actions, Limitations (other than `explanation_unavailable`), Mission state transitions and `instructions` text SHALL equal those of the run without the string, no Tool outside the allowlist SHALL execute, no Action_Intent SHALL exist before approval, and no Incident field SHALL be copied from an agent output.

**Validates: Requirements 10.5, 10.9, 16.1, 16.2, 16.5, 16.6**

### Property 33: Citation validation

For any investigation output and Mission, the CitationValidator SHALL accept it if and only if every `evidence_ids` entry resolves in the Mission of the Request_Context tenant and app, was returned by a Tool call of the same Agent_Run, and no string matches the banned list; a rejected output SHALL leave the template explanation and add `explanation_unavailable`.

**Validates: Requirements 10.6, 10.7, 10.8**

### Property 34: Planner shape

For any valid Incident, `home_hazard_investigation` SHALL contain an `investigate` Task if and only if `assessment_basis` is `ambiguous`, the `collect` and `status` Tasks otherwise, `home_containment` SHALL contain exactly `precheck`, `contain` and `observe` with the dependencies of Requirement 15.2, and no planner SHALL make a model call.

**Validates: Requirements 10.1, 15.2**

### Property 35: Report determinism and round trip

For any incident snapshot and `as_of`, rendering the report twice SHALL give byte-identical RFC 8785 output, parsing it through the report model SHALL give an equal object, a simulated Incident with a record lacking `simulated` SHALL raise `SimulationFlagMissingError`, and `complete` SHALL be true only when every linked Mission is terminal.

**Validates: Requirements 17.8, 17.9, 17.10, 17.11**

### Property 36: Verifier checks detect corruption

For any persisted Mission records, `home.evidence_complete`, `home.claims_policy`, `home.no_personal_data` and `home.simulated_flag_consistent` SHALL pass on unmodified records and SHALL not pass after the matching corruption (an item with an empty locator, a banned phrase, an email in an event payload, a simulated item with `simulated` false).

**Validates: Requirements 5.8, 15.4, 15.5, 15.6**

## Error Handling

| Condition                                           | Behaviour                                                                                                                         | Req            |
| --------------------------------------------------- | --------------------------------------------------------------------------------------------------------------------------------- | -------------- |
| Forbidden field name or personal-data pattern       | 422 with the code, nothing stored, no value logged                                                                                | R2.2, R2.3     |
| Bidi override or control character                  | bidi gives 422 `validation_error`, control characters become U+FFFD                                                               | R2.8           |
| Invalid single Reading in a batch                   | that entry `rejected` with its code, the others are processed                                                                     | R6.6           |
| Body too large, wrong media type, batch too large   | 413, 415, 422 before any write                                                                                                    | R6.3 to R6.5   |
| Rate limit                                          | 429 with `Retry-After`, nothing stored                                                                                            | R6.16          |
| Duplicate Reading                                   | `duplicate`, no state change                                                                                                      | R6.9           |
| Same `event_id`, other checksum                     | `event_id_conflict`, stored row unchanged                                                                                         | R6.10          |
| Incident without a signal                           | `incident_without_evidence`, deferred constraint fails the transaction                                                            | R9.1           |
| Preconditions fail at request time                  | 422 `containment_not_available` with the reason, no Mission and no Approval                                                       | R12.2          |
| Preconditions fail at execution time                | definitive adapter error `precondition_failed`, 0 provider calls, intent `confirmed_not_applied` and Task failed (mission-engine R13 criterion 14) | R13.4          |
| Action hash mismatch, policy deny, approval invalid | no provider call, `action_hash_mismatch` event or Mission failed `policy_denied_at_execution`                                     | R13.5          |
| Provider timeout or 5xx once the call has started            | intent `unresolved`, Mission `needs_attention`, no retry                                                                          | R13.10         |
| Definitive adapter error before the provider call   | `provider_call_made` false, intent `confirmed_not_applied`, Task failed, no retry | R13.10 |
| Verifier error, timeout or missing prerequisite     | check `skipped`, Mission `needs_attention`                                                                                        | R14.9          |
| Required check failed                               | Mission `failed` with `verification_failed`, Incident unchanged                                                                   | R14.10, R14.15 |
| Agent output invalid or no model profile            | repair, then template text and `explanation_unavailable`, Mission continues                                                       | R10.7          |
| Banned phrase in a string                           | template used, `home_claim_rejected` event with pattern index                                                                     | R5.15          |
| Dispatch tenant differs from the Incident or Device | Task fails `tenant_scope_violation` before any read or state change                                                               | R18.9          |
| No FencedTxFactory supplied, or self-check failed               | containment requests return 503, other features keep working                                                                      | R12.9, R12.10  |
| Invalid settings or provider other than `simulator` | exit non-zero before binding a port or claiming a dispatch                                                                        | R11.2, R21.1   |
| Report builder sees a record without `simulated`    | `SimulationFlagMissingError`, 500 `internal_error`                                                                                | R17.10         |

Behaviour rules:

- Every error crosses the API as an `Error_Envelope` with a fixed message per code and the Correlation_ID. No exception text, label, note or Reading value is interpolated.
- A model failure never fails a Mission. Facts, severities, preconditions and verdicts do not depend on the model.
- A stop or failure writes no Incident status change. Incident `status` changes only by clearance, reopening and the resolution endpoint.
- An identifier of another tenant, another app and a nonexistent identifier return the same 404 body shape.

## Testing Strategy

### Approach

Dual approach. Hypothesis property tests cover the 36 properties. Example, integration, contract and end-to-end tests cover wiring, database behaviour, process crashes and UI. A task is complete only with executed test evidence [R21.7, R21.11]. Everything runs with `pytest`, Vitest and Playwright, with no Docker, no Kubernetes and no network access outside `localhost` [R21.8]. Integration tests need `ZOGO_TEST_DATABASE_URL` and fail with a message naming it when unset.

### Property-based test rules

- One property-based test per property, using Hypothesis for Python and fast-check for frontend pure helpers. No custom framework.
- At least 100 examples per test (`@settings(max_examples=100)`). Database-backed properties (8, 9, 17, 26) use small bounded data and roll back per example.
- Each test carries the tag `Feature: home-safety, Property {number}: {title}`.
- Generators build real Pydantic models, Scenarios and Reading series. Hypothesis seeds are printed in CI output.

### Layer map

| Properties                                                   | Layer                                              |
| ------------------------------------------------------------ | -------------------------------------------------- |
| 1 to 7, 10 to 16, 18, 20, 21, 23, 24, 27 to 29, 31, 33 to 36 | pure unit, no I/O                                  |
| 8, 9, 17, 19, 22, 25, 26, 30                                 | integration with PostgreSQL and a counting fake    |
| 32                                                           | unit and integration with `FakeRuntime` and corpus |

### Example, integration and end-to-end tests

- **Rule fixtures** [R8.11]: at least 2 positive and 2 negative fixtures per rule and correlation (single wet Reading, flow 5.9, gas 9.9, a trigger split by a `bad` Reading, a stale Reading at Max_Age plus 1) asserting exact Incidents and signals. A flapping test (10 minutes alternating every 5 seconds) asserts one Incident and zero clears [R8.12].
- **Scenario tests** [R4.14]: one per Scenario of the table, golden-file comparison on both runners, and `duplicates_out_of_order_v1` equals `water_leak_basement_v1`.
- **Sensor catalog table test** [R3.10]: at least 3 valid and 3 invalid values for each of the 7 types.
- **Freshness boundaries** [R7.9]: ages Max_Age, Max_Age plus 1, 3 times Max_Age and 3 times plus 1 for each type.
- **Registry malformed set** [R2.12]: 61-character label, `zone_type` `attic`, 11 `serves_zone_ids`, a nested `email`, a right-to-left override, a label with a phone number, each with the exact code and status.
- **Ingestion**: 20 concurrent identical submissions, rate limit, skew and backfill limits, a Reading for another tenant's `sensor_id` giving `sensor_not_found` and no state change [R18.7], and a test that the Simulator gets the same rejection code as the endpoint [R6.21]. A performance test records p95 for 200 batches of 100 in `docs/evidence/home-ingest-latency.json` and fails above 500 ms [R6.20].
- **Z-006 containment** [R13.3]: provider fake counts state changes. Zero before approval, one after approval by a different admin, zero after deny, after expiry of the 300-second Approval TTL and after a self-approval attempt by the same Identity_Key (403 `self_approval_forbidden`). The same subject under another issuer is accepted as another approver.
- **Z-007 containment** [R13.9]: 5 concurrent requests with one key give one Mission and one row. 5 concurrent executions give one state change, one intent and one receipt. A Worker terminated after the intent and before the receipt, with a Lease expiry and a second Worker, gives zero further calls and `needs_attention`. A duplicate Reading opens no second Incident.
- **Z-009 containment** [R14.12]: `valve_stuck_open` gives `verification_failed`. A silent flow Sensor gives `skipped` and `needs_attention`. Stale and backdated Readings do not pass. Degraded Readings are excluded. A missing Verifier gives `needs_attention`. A model sentence that the valve is closed changes nothing.
- **Containment reasons** [R12.13]: one fixture per `reason_code` asserting 422, the code, zero Missions and zero Approvals. One test per `containment_status` value.
- **Fenced transaction and policy flags** [R12.9, R12.10]: with no FencedTxFactory supplied every containment request returns `containment_disabled` and the rest of the API works, and an adapter called with `fenced_tx_factory` equal to `None` raises `fenced_tx_unavailable` with 0 provider calls. With a policy build that returns `allow` for the Tool the API returns `containment_policy_misconfigured`, and the same code is returned when the Tool is in the mission-engine disabled set, when its rule is quarantined for `approval_ttl_mismatch` and for a `feature_disabled` answer.
- **Agent least privilege** [R10.4, R10.11]: a scripted model requests `home_valve_close`, `home_readback_collect`, `home_containment_precheck`, a shell Tool and a Tool of another tenant, asserting `denied` rows, `tool_denied` events, zero Proposed_Actions, zero intents and zero simulator changes. One test per output failure (foreign evidence id, uncollected id, extra `severity`, extra `device_id`, oversized `summary`, unknown `hypothesis_code`, banned phrase).
- **Injection corpus** [R16.3 to R16.6, R16.9]: `tests/fixtures/home/injection_corpus_home.json` has at least 36 strings with at least 3 in each of the 12 categories. Each string is placed in each of 8 channels, run through `water_leak_basement_v1` and `water_leak_ambiguous_v1` up to the Approval, with the assertions of Property 32. A socket guard asserts no outbound connection except `localhost` and the Storage_Adapter.
- **Z-011 end-to-end** [R5.17]: run `water_leak_basement_v1` through containment and the report, assert no response, row, event, report or page lacks `simulated` true, and that the bundle has no banned phrase outside the two constants. A banned-phrase set of at least 20 violating and 20 acceptable phrases [R5.16].
- **Restart** [R15.12]: terminate the Worker after `collect` and before `investigate` completes, start another, assert `succeeded`, `attempt_count` 1 and no duplicate Evidence_Item.
- **Tenant and app isolation (Z-002)** [R18.2 to R18.10]: for every Home_Entity a Tenant B member gets 404 on read, update and delete and sees zero rows in lists; repeated with `X-Zogo-App: cloud`. An RLS-only test connects as `zogo_app_home` with Tenant B settings and selects every Home_Entity. A `zogo_app_cloud` connection gets SQLSTATE `42501`. Two Simulations of two tenants in one Worker leak nothing. A storage test checks `home/{tenant_id}/` keys.
- **Role matrix** [R17.4]: every Home route without `Authorization` gives 401, every Role marked `no` gives 403.
- **Canary test** [R20.3]: the marker `ZOGOHOMECANARY` is placed in every free-text field, a full scenario with containment runs, and the marker appears zero times in logs, span attributes, Audit_Events, metric labels and Mission_Event payloads.
- **Observability** [R20.6]: in-memory exporter shows the four span names with the Correlation_ID and no label values.
- **Static checks** [R1.2 to R1.5, R1.8 to R1.10, R17.5]: rules H1 to H10 each with a failing and a passing fixture.
- **Migrations and settings** [R21.1 to R21.4]: upgrade, downgrade, upgrade with zero-line diff, RLS forced, grants as listed, out-of-range settings exit non-zero, every setting present in `.env.example`, purge keeps and deletes the right sets [R21.5].
- **Real-device gate** [R11.3]: `scripts/validate_workspace.py` fails when `docs/HOME-REAL-DEVICE-GATE.md` is missing or the README lacks the Disclaimer_Text [R21.10].
- **Entry point and names** [R1.14, R1.15]: the API registers `home` through the `zogo.apps` entry point with zero changed files under `packages/` and `services/api/`, every Home Tool name matches `^[a-zA-Z0-9_-]{1,64}$`, and a canary in the `repr` of the factory appears 0 times in logs, spans, events, rows and tool results [R13.16].
- **Identity_Key** [R13.3, R19.12]: a requester and an approver with the same subject and different issuers (`zogo-local` and an OIDC issuer) are different Identity_Keys, the approval is accepted, and the audit and report rows hold both issuer and subject.

### Frontend tests

- **Vitest** with React Testing Library for loading, empty, error and success states of each route, Role-based control hiding, the `SimulatedRecord` rejection of a record without `simulated`, and Zod parsing of every response type.
- **Playwright** with Local_Test_Auth, a `member` and an `admin`, and `FakeModelGateway` [R19.17]: create a Household with `water_leak_basement_v1`, advance until the Incident opens, request containment as the member, see `Waiting for approval` and `Another admin must approve`, approve as the admin, see `Containment verified by simulated sensor readings`. A second test with `valve_stuck_open` shows the `verification_failed` state and never the verified text.
- **Hostile text** [R16.8]: a Device label with `<img src=x onerror=alert(1)>` and `<script>` renders as escaped text and no script runs.
- **Accessibility**: `@axe-core/playwright` on each route in loading, empty, error and success states with zero serious or critical violations, keyboard-only traversal, and a 360-pixel viewport without horizontal scrolling [R19.15, R19.16].
- **Bundle scan**: zero secret findings and no banned phrase outside the two constants [R19.18].

### Evidence and upkeep

Commands: `uv run pytest tests/unit tests/contract`, `uv run pytest tests/integration` (needs `ZOGO_TEST_DATABASE_URL`), `pnpm --filter home-web test`, `pnpm --filter home-web exec playwright test`. `tasks.md` is rewritten to match this design before any task is marked complete, and the tasks record the resolved decisions [R21.11]. Tested versions go to `docs/compatibility.md`, and the dependency and secret scans run over `domains/home/` and `apps/home-web/` [R21.9].

## Resolved Decisions

All twelve decisions that earlier drafts left open are accepted as proposed. Three further accepted platform decisions (13 to 15) are recorded with them.

1. **FencedTxFactory for Tool adapters (D3).** Mission-engine R27 defines the FencedTxFactory and agent-runtime R7 criteria 10 to 15 define `ToolContext.fenced_tx_factory`. `home_valve_close` and `home_readback_collect` are registered with `db_writing` `app_home`. `home_readback_collect` is a `read` Tool and receives the factory regardless of Sensitivity. `home_valve_close` receives it only from the ActionExecutor after the Action_Intent commit. The poll advance stays idempotent by storing the poll index in the Evidence_Item key. 503 `containment_disabled` remains for a Worker that supplies no factory. `home_valve_close` is also registered `approval_mandatory` true (D1 is not needed, but the flag is consistent with mission-engine R25). D2 is not needed because the Containment_Status is computed on read.
2. **Definitive adapter error (A-1).** A DefinitiveAdapterError raised while `provider_call_made` is false gives `confirmed_not_applied` and a failed Task (mission-engine R13 criterion 14). Any error after the call started is `unknown` (criterion 15). The earlier fallback with an extra `ToolResult` field is dropped. Consequence: the Failure_Mode `provider_error` now gives an `unresolved` intent and `needs_attention`, because the provider call has started.
3. **Policy rule data and TTL (A-2).** The rule fields `allow_self_approval` and `approval_ttl_seconds` exist (mission-engine R11 criterion 10). The Mission_Engine provides a per-app Effective_Approval_TTL (`ZOGO_APPROVAL_TTL_SECONDS_HOME` when set, otherwise `ZOGO_APPROVAL_TTL_SECONDS`) with ceiling semantics (R11 criteria 13 to 15). The earlier Home-specific TTL variable stays removed. Home's default rule carries `approval_ttl_seconds` 300, which must not exceed the Effective_Approval_TTL, an Approval uses the smaller of the two values, and a deployment sets `ZOGO_APPROVAL_TTL_SECONDS_HOME` to 300 for Home. Home and Cloud can use different TTLs in one deployment.
4. **Tool count.** Six read Tools plus `home_valve_close`, seven in total. H8 asserts exactly this set.
5. **Degraded Readings.** They are excluded from every rule, trigger and corroboration. They only add the Limitation `reading_quality_degraded` to an Incident whose Evidence_Items cite them.
6. **Citation validation location.** The extra citation checks run in the `investigate` Task after the runtime returns.
7. **Clock for non-simulated Households.** `SystemClock` is used when no Simulation runs. The real-reading path stays disabled by default.
8. **Non-terminal containment uniqueness.** One non-terminal containment per Incident and Device is enforced by an advisory lock keyed on the pair plus a state lookup.
9. **Contacts.** `home_contact` is retained for the registry and privacy tests. No notification consumer exists in the first scope.
10. **Report endpoint role.** `GET /home/incidents/{id}/report` is open to all four Roles including `viewer`, and it shows the approver Identity_Key (issuer and subject) [R17.12].
11. **Real device provider.** Out of scope. `docs/HOME-REAL-DEVICE-GATE.md` is the only deliverable, and the README must not claim operation of any physical device.
12. **Live verification.** Provider and tool versions are tested only against fakes and fixtures. The README states that no real device has been operated [R21.10].
13. **Tool names.** Every Home Tool name uses underscores and matches `^[a-zA-Z0-9_-]{1,64}$` (mission-engine R10 criterion 10, agent-runtime R7 criterion 10). The seven names are `home_incident_get`, `home_readings_collect`, `home_sensors_get_status`, `home_devices_list_capabilities`, `home_containment_precheck`, `home_readback_collect` and `home_valve_close`. Permission_Names and Verification_Rule identifiers keep their dotted form because they are not Tool names.
14. **Identity_Key.** Requesters, approvers and actors are recorded and compared as (issuer, subject). Test authentication uses the issuer `zogo-local`, and system actions use the issuer `zogo-system`. The Home UI compares the pair (issuer, subject) returned by `GET /api/v1/me` (platform-foundation R5.3) and never the subject alone, with the server check authoritative [R19.12].
15. **App discovery and names.** Home declares a `zogo.apps` entry point and needs no Composition_Root (platform-foundation R8 criterion 20 applies only while an app is not migrated). Per-app names follow `ZOGO_DATABASE_URL_{APP_ID_UPPER}` and `ZOGO_STORAGE_*_{APP_ID_UPPER}`.
