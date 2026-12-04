/**
 * Typed shapes and hand-written parsers for the Home API responses that exist today
 * (apps/zogo-home/domain/zogo_home/routes.py). Parsers reject unexpected shapes instead of guessing.
 * Every string here is untrusted and must be rendered as text only.
 */

export type Obj = Readonly<Record<string, unknown>>;

export function isObj(value: unknown): value is Obj {
  return typeof value === "object" && value !== null && !Array.isArray(value);
}

function str(value: unknown, name: string): string {
  if (typeof value !== "string") throw new Error(`Invalid ${name}`);
  return value;
}

function optStr(value: unknown): string | null {
  return typeof value === "string" ? value : null;
}

function num(value: unknown): number | null {
  return typeof value === "number" && Number.isFinite(value) ? value : null;
}

function list(value: unknown, name: string): readonly unknown[] {
  if (!Array.isArray(value)) throw new Error(`Invalid ${name}`);
  return value;
}

function obj(value: unknown, name: string): Obj {
  if (!isObj(value)) throw new Error(`Invalid ${name}`);
  return value;
}

/** `simulated` is true only when the server said so; anything else is rejected by SimulatedRecord. */
function flag(value: unknown): boolean {
  return value === true;
}

export interface Household {
  readonly householdId: string;
  readonly name: string;
  readonly timezone: string;
  readonly regionCode: string;
  readonly simulationMode: boolean;
  readonly status: string;
}

export function parseHouseholds(payload: unknown): readonly Household[] {
  const body = obj(payload, "households response");
  return list(body["households"], "households").map((row) => {
    const item = obj(row, "household");
    return {
      householdId: str(item["household_id"], "household_id"),
      name: str(item["name"], "name"),
      timezone: str(item["timezone"], "timezone"),
      regionCode: str(item["region_code"], "region_code"),
      simulationMode: item["simulation_mode"] === true,
      status: str(item["status"], "status"),
    };
  });
}

export interface SensorStatus {
  readonly sensorId: string;
  readonly zoneId: string;
  readonly sensorType: string;
  readonly lastSeenAt: string | null;
  readonly ageSeconds: number | null;
  readonly maxAgeSeconds: number | null;
  readonly freshness: string;
  readonly lastValue: string | null;
  readonly unit: string;
  readonly lastQuality: string | null;
  readonly confidence: string;
  readonly source: string | null;
  readonly simulated: boolean;
}

export interface SensorStatusResponse {
  readonly sensors: readonly SensorStatus[];
  readonly asOf: string;
  readonly simulated: boolean;
}

export function parseSensorStatus(payload: unknown): SensorStatusResponse {
  const body = obj(payload, "sensor status response");
  return {
    asOf: str(body["as_of"], "as_of"),
    simulated: flag(body["simulated"]),
    sensors: list(body["sensors"], "sensors").map((row) => {
      const item = obj(row, "sensor");
      return {
        sensorId: str(item["sensor_id"], "sensor_id"),
        zoneId: str(item["zone_id"], "zone_id"),
        sensorType: str(item["sensor_type"], "sensor_type"),
        lastSeenAt: optStr(item["last_seen_at"]),
        ageSeconds: num(item["age_seconds"]),
        maxAgeSeconds: num(item["max_age_seconds"]),
        freshness: str(item["freshness_state"], "freshness_state"),
        lastValue: optStr(item["last_value"]),
        unit: str(item["unit"], "unit"),
        lastQuality: optStr(item["last_quality"]),
        confidence: str(item["confidence"], "confidence"),
        source: optStr(item["source"]),
        simulated: flag(item["simulated"]),
      };
    }),
  };
}

export interface IncidentSummary {
  readonly incidentId: string;
  readonly householdId: string;
  readonly zoneId: string;
  readonly hazardType: string;
  readonly severity: string;
  readonly status: string;
  readonly assessmentBasis: string;
  readonly openedAt: string;
  readonly simulated: boolean;
}

function parseIncidentSummary(row: unknown): IncidentSummary {
  const item = obj(row, "incident");
  return {
    incidentId: str(item["incident_id"], "incident_id"),
    householdId: str(item["household_id"], "household_id"),
    zoneId: str(item["zone_id"], "zone_id"),
    hazardType: str(item["hazard_type"], "hazard_type"),
    severity: str(item["severity"], "severity"),
    status: str(item["status"], "status"),
    assessmentBasis: str(item["assessment_basis"], "assessment_basis"),
    openedAt: str(item["opened_at"], "opened_at"),
    simulated: flag(item["simulated"]),
  };
}

export function parseIncidents(payload: unknown): readonly IncidentSummary[] {
  const body = obj(payload, "incidents response");
  return list(body["incidents"], "incidents").map(parseIncidentSummary);
}

export interface Signal {
  readonly ruleId: string;
  readonly role: string;
  readonly sensorId: string;
  readonly value: string;
  readonly unit: string;
  readonly observedAt: string;
  readonly checksum: string;
  readonly freshness: string;
  readonly source: string;
  readonly simulated: boolean;
}

export interface TimelineEntry {
  readonly at: string;
  readonly type: string;
  readonly summary: string;
  readonly linkId: string;
  readonly simulated: boolean;
}

export interface Containment {
  readonly status: string;
  readonly simulated: boolean;
}

export interface TextItem {
  readonly code: string;
  readonly text: string;
}

export interface IncidentDetail extends IncidentSummary {
  readonly ambiguityCodes: readonly string[];
  readonly signals: readonly Signal[];
  readonly limitations: readonly TextItem[];
  readonly assumptions: readonly string[];
  readonly recommendedActions: readonly TextItem[];
  readonly containment: Containment;
  readonly timeline: readonly TimelineEntry[];
  readonly asOf: string;
}

export function parseIncidentDetail(payload: unknown): IncidentDetail {
  const body = obj(payload, "incident");
  const summary = parseIncidentSummary(body);
  const containment = obj(body["containment"], "containment");
  return {
    ...summary,
    ambiguityCodes: list(body["ambiguity_codes"], "ambiguity_codes").map((c) => str(c, "ambiguity code")),
    asOf: str(body["as_of"], "as_of"),
    assumptions: list(body["assumptions"], "assumptions").map((a) => str(a, "assumption")),
    limitations: list(body["limitations"], "limitations").map((row) => {
      const item = obj(row, "limitation");
      return { code: str(item["code"], "code"), text: str(item["text"], "text") };
    }),
    recommendedActions: list(body["recommended_actions"], "recommended_actions").map((row) => {
      const item = obj(row, "action");
      return { code: str(item["action_id"], "action_id"), text: str(item["text"], "text") };
    }),
    containment: { status: str(containment["status"], "containment status"), simulated: flag(containment["simulated"]) },
    signals: list(body["signals"], "signals").map((row) => {
      const item = obj(row, "signal");
      return {
        ruleId: str(item["rule_id"], "rule_id"),
        role: str(item["role"], "role"),
        sensorId: str(item["sensor_id"], "sensor_id"),
        value: str(item["value"], "value"),
        unit: str(item["unit"], "unit"),
        observedAt: str(item["observed_at"], "observed_at"),
        checksum: str(item["checksum"], "checksum"),
        freshness: str(item["freshness_state"], "freshness_state"),
        source: str(item["source"], "source"),
        simulated: flag(item["simulated"]),
      };
    }),
    timeline: list(body["timeline"], "timeline").map((row) => {
      const item = obj(row, "timeline entry");
      return {
        at: str(item["at"], "at"),
        type: str(item["type"], "type"),
        summary: str(item["summary"], "summary"),
        linkId: str(item["link_id"], "link_id"),
        simulated: flag(item["simulated"]),
      };
    }),
  };
}

export interface IncidentReport {
  readonly incidentId: string;
  readonly asOf: string;
  readonly complete: boolean;
  readonly simulated: boolean;
  readonly readbackDisclosure: string;
  readonly catalogVersion: string;
}

export function parseReport(payload: unknown): IncidentReport {
  const body = obj(payload, "report");
  return {
    incidentId: str(body["incident_id"], "incident_id"),
    asOf: str(body["as_of"], "as_of"),
    complete: body["complete"] === true,
    simulated: flag(body["simulated"]),
    readbackDisclosure: str(body["readback_disclosure"], "readback_disclosure"),
    catalogVersion: str(body["catalog_version"], "catalog_version"),
  };
}

export interface Simulation {
  readonly simulationId: string;
  readonly householdId: string;
  readonly scenarioId: string;
  readonly failureMode: string;
  readonly status: string;
  readonly virtualNow: string;
  readonly simulated: boolean;
}

export function parseSimulation(payload: unknown): Simulation {
  const body = obj(payload, "simulation");
  return {
    simulationId: str(body["simulation_id"], "simulation_id"),
    householdId: str(body["household_id"], "household_id"),
    scenarioId: str(body["scenario_id"], "scenario_id"),
    failureMode: str(body["failure_mode"], "failure_mode"),
    status: str(body["status"], "status"),
    virtualNow: str(body["virtual_now"], "virtual_now"),
    simulated: flag(body["simulated"]),
  };
}

export interface AdvanceResult {
  readonly virtualNow: string;
  readonly emitted: number;
  readonly incidentIds: readonly string[];
}

export function parseAdvance(payload: unknown): AdvanceResult {
  const body = obj(payload, "advance result");
  return {
    virtualNow: str(body["virtual_now"], "virtual_now"),
    emitted: num(body["emitted"]) ?? 0,
    incidentIds: list(body["incident_ids"], "incident_ids").map((id) => str(id, "incident id")),
  };
}

export function parseRole(payload: unknown): string {
  return str(obj(payload, "me")["role"], "role");
}
