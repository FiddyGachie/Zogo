/**
 * Typed, validated shapes for the Cloud and mission endpoints this app reads.
 * Every payload is checked at the boundary; anything unexpected throws and the shared
 * API client turns that into an error state. Strings here are untrusted: render as text only.
 */

type Rec = Readonly<Record<string, unknown>>;

function rec(value: unknown): Rec {
  if (typeof value !== "object" || value === null || Array.isArray(value)) throw new Error("shape");
  return value as Rec;
}
function str(r: Rec, key: string): string {
  const value = r[key];
  if (typeof value !== "string") throw new Error(`shape:${key}`);
  return value;
}
function optStr(r: Rec, key: string): string | null {
  const value = r[key];
  if (value === undefined || value === null) return null;
  if (typeof value !== "string") throw new Error(`shape:${key}`);
  return value;
}
function int(r: Rec, key: string): number {
  const value = r[key];
  if (typeof value !== "number" || !Number.isFinite(value)) throw new Error(`shape:${key}`);
  return value;
}
function bool(r: Rec, key: string, fallback = false): boolean {
  const value = r[key];
  if (value === undefined) return fallback;
  if (typeof value !== "boolean") throw new Error(`shape:${key}`);
  return value;
}
function list<T>(value: unknown, map: (item: unknown) => T): readonly T[] {
  if (!Array.isArray(value)) throw new Error("shape:list");
  return value.map(map);
}
function strList(value: unknown): readonly string[] {
  return list(value ?? [], (item) => {
    if (typeof item !== "string") throw new Error("shape:string");
    return item;
  });
}
function strMap(value: unknown): Readonly<Record<string, string>> {
  const out: Record<string, string> = {};
  for (const [key, item] of Object.entries(rec(value ?? {}))) out[key] = String(item);
  return out;
}

export interface Repository {
  readonly repository_id: string;
  readonly provider_id: string;
  readonly full_name: string;
  readonly default_branch: string;
  readonly visibility: string;
  readonly criticality: string;
}
export function parseRepository(value: unknown): Repository {
  const r = rec(value);
  return {
    repository_id: str(r, "repository_id"),
    provider_id: str(r, "provider_id"),
    full_name: str(r, "full_name"),
    default_branch: str(r, "default_branch"),
    visibility: str(r, "visibility"),
    criticality: str(r, "criticality"),
  };
}
export const parseRepositories = (value: unknown): readonly Repository[] => list(value, parseRepository);

export interface ScanImport {
  readonly import_id: string;
  readonly format: string;
  readonly tool_name: string;
  readonly tool_version: string;
  readonly generated_at: string | null;
  readonly result_count: number;
  readonly checksum: string;
}
export function parseScanImport(value: unknown): ScanImport {
  const r = rec(value);
  return {
    import_id: str(r, "import_id"),
    format: str(r, "format"),
    tool_name: str(r, "tool_name"),
    tool_version: str(r, "tool_version"),
    generated_at: optStr(r, "generated_at"),
    result_count: int(r, "result_count"),
    checksum: str(r, "checksum"),
  };
}
export const parseScanImports = (value: unknown): readonly ScanImport[] => list(value, parseScanImport);

export interface EvidenceItem {
  readonly evidence_id: string;
  readonly label: string;
  readonly source: string;
  readonly locator: string;
  readonly observed_at: string;
  readonly stale: boolean;
  readonly excerpt: string;
}
function parseEvidenceItem(value: unknown): EvidenceItem {
  const r = rec(value);
  return {
    evidence_id: str(r, "evidence_id"),
    label: str(r, "label"),
    source: str(r, "source"),
    locator: str(r, "locator"),
    observed_at: str(r, "observed_at"),
    stale: bool(r, "stale"),
    excerpt: optStr(r, "excerpt") ?? "",
  };
}

export interface FindingRisk {
  readonly score: number;
  readonly risk_band: string;
  readonly rank: number;
}
export interface Finding {
  readonly finding_id: string;
  readonly finding_type: string;
  readonly rule_id: string;
  readonly severity: string;
  readonly title: string;
  readonly locator_key: string;
  readonly status: string;
  readonly risk: FindingRisk | null;
  readonly evidence: readonly EvidenceItem[];
  readonly limitations: readonly string[];
}
export function parseFinding(value: unknown): Finding {
  const r = rec(value);
  const riskRaw = r["risk"];
  const risk =
    riskRaw === null || riskRaw === undefined
      ? null
      : (() => {
          const rr = rec(riskRaw);
          return { score: int(rr, "score"), risk_band: str(rr, "risk_band"), rank: int(rr, "rank") };
        })();
  return {
    finding_id: str(r, "finding_id"),
    finding_type: str(r, "finding_type"),
    rule_id: str(r, "rule_id"),
    severity: str(r, "severity"),
    title: str(r, "title"),
    locator_key: str(r, "locator_key"),
    status: str(r, "status"),
    risk,
    evidence: list(r["evidence"] ?? [], parseEvidenceItem),
    limitations: strList(r["limitations"]),
  };
}
export const parseFindings = (value: unknown): readonly Finding[] => list(value, parseFinding);

export interface RiskItem {
  readonly risk_item_id: string;
  readonly finding_id: string;
  readonly factors: Readonly<Record<string, string>>;
  readonly factor_sources: Readonly<Record<string, string>>;
  readonly b: string;
  readonly q: string;
  readonly score: number;
  readonly risk_band: string;
  readonly scoring_version: string;
  readonly rank: number;
  readonly evidence_ids: readonly string[];
}
export interface RiskReport {
  readonly scope_statement: string;
  readonly scoring_version: string;
  readonly complete: boolean;
  readonly items: readonly RiskItem[];
  readonly limitations: readonly string[];
}
export function parseRiskReport(value: unknown): RiskReport {
  const r = rec(value);
  return {
    scope_statement: str(r, "scope_statement"),
    scoring_version: str(r, "scoring_version"),
    complete: bool(r, "complete"),
    limitations: strList(r["limitations"]),
    items: list(r["items"], (item) => {
      const i = rec(item);
      return {
        risk_item_id: str(i, "risk_item_id"),
        finding_id: str(i, "finding_id"),
        factors: strMap(i["factors"]),
        factor_sources: strMap(i["factor_sources"]),
        b: str(i, "b"),
        q: str(i, "q"),
        score: int(i, "score"),
        risk_band: str(i, "risk_band"),
        scoring_version: str(i, "scoring_version"),
        rank: int(i, "rank"),
        evidence_ids: strList(i["evidence_ids"]),
      };
    }),
  };
}

export interface ForecastScenario {
  readonly title: string;
  readonly time_horizon_days: number | null;
  readonly likelihood_band: string;
  readonly confidence_label: string;
  readonly probabilistic_label: string;
  readonly assumptions: readonly string[];
  readonly evidence_ids: readonly string[];
}
export interface Forecast {
  readonly scenarios: readonly ForecastScenario[];
  readonly limitations: readonly string[];
}
export function parseForecast(value: unknown): Forecast {
  const r = rec(value);
  return {
    limitations: strList(r["limitations"]),
    scenarios: list(r["scenarios"], (item) => {
      const s = rec(item);
      const horizon = s["time_horizon_days"];
      return {
        title: str(s, "title"),
        time_horizon_days: typeof horizon === "number" ? horizon : null,
        likelihood_band: str(s, "likelihood_band"),
        confidence_label: str(s, "confidence_label"),
        probabilistic_label: str(s, "probabilistic_label"),
        assumptions: strList(s["assumptions"]),
        evidence_ids: strList(s["evidence_ids"]),
      };
    }),
  };
}

export interface Remediation {
  readonly remediation_id: string;
  readonly finding_id: string;
  readonly remediation_type: string;
  readonly status: string;
  readonly mission_id: string;
  readonly approval_status: string;
  readonly approved_by: string | null;
}
export function parseRemediation(value: unknown): Remediation {
  const r = rec(value);
  return {
    remediation_id: str(r, "remediation_id"),
    finding_id: str(r, "finding_id"),
    remediation_type: str(r, "remediation_type"),
    status: str(r, "status"),
    mission_id: str(r, "mission_id"),
    approval_status: str(r, "approval_status"),
    approved_by: optStr(r, "approved_by"),
  };
}

export interface MissionTask {
  readonly task_id: string;
  readonly name: string;
  readonly status: string;
  readonly attempt_count: number;
}
export interface PendingApproval {
  readonly approval_id: string;
  readonly expires_at: string;
}
export interface Mission {
  readonly mission_id: string;
  readonly mission_type: string;
  readonly objective: string;
  readonly state: string;
  readonly state_reason: string;
  readonly cancel_requested: boolean;
  readonly correlation_id: string;
  readonly created_at: string;
  readonly updated_at: string;
  readonly deadline_at: string;
  readonly tasks: readonly MissionTask[];
  readonly pending_approvals: readonly PendingApproval[];
}
export function parseMission(value: unknown): Mission {
  const r = rec(value);
  return {
    mission_id: str(r, "mission_id"),
    mission_type: str(r, "mission_type"),
    objective: str(r, "objective"),
    state: str(r, "state"),
    state_reason: optStr(r, "state_reason") ?? "",
    cancel_requested: bool(r, "cancel_requested"),
    correlation_id: str(r, "correlation_id"),
    created_at: str(r, "created_at"),
    updated_at: str(r, "updated_at"),
    deadline_at: str(r, "deadline_at"),
    tasks: list(r["tasks"] ?? [], (item) => {
      const t = rec(item);
      return { task_id: str(t, "task_id"), name: str(t, "name"), status: str(t, "status"), attempt_count: int(t, "attempt_count") };
    }),
    pending_approvals: list(r["pending_approvals"] ?? [], (item) => {
      const p = rec(item);
      return { approval_id: str(p, "approval_id"), expires_at: str(p, "expires_at") };
    }),
  };
}

export interface MissionEvent {
  readonly event_id: string;
  readonly sequence: number;
  readonly event_type: string;
  readonly actor_kind: string;
  readonly created_at: string;
}
export function parseMissionEvents(value: unknown): readonly MissionEvent[] {
  return list(rec(value)["events"], (item) => {
    const e = rec(item);
    return {
      event_id: str(e, "event_id"),
      sequence: int(e, "sequence"),
      event_type: str(e, "event_type"),
      actor_kind: str(e, "actor_kind"),
      created_at: str(e, "created_at"),
    };
  });
}

export interface MissionEvidenceItem {
  readonly evidence_id: string;
  readonly label: string;
  readonly source: string | null;
  readonly locator: string | null;
  readonly observed_at: string | null;
  readonly fresh_until: string | null;
  readonly confidence: string | null;
}
export function parseMissionEvidence(value: unknown): readonly MissionEvidenceItem[] {
  return list(rec(value)["evidence"], (item) => {
    const e = rec(item);
    return {
      evidence_id: str(e, "evidence_id"),
      label: str(e, "label"),
      source: optStr(e, "source"),
      locator: optStr(e, "locator"),
      observed_at: optStr(e, "observed_at"),
      fresh_until: optStr(e, "fresh_until"),
      confidence: optStr(e, "confidence"),
    };
  });
}

export interface ReportCheck {
  readonly rule_id: string;
  readonly required: boolean;
  readonly result: string;
  readonly reason: string | null;
}
export interface MissionReport {
  readonly state: string;
  readonly findings: readonly { readonly finding_id: string; readonly text: string }[];
  readonly checks: readonly ReportCheck[];
  readonly uncertainties: readonly string[];
}
export function parseMissionReport(value: unknown): MissionReport {
  const r = rec(value);
  return {
    state: str(r, "state"),
    findings: list(r["findings"] ?? [], (item) => {
      const f = rec(item);
      return { finding_id: str(f, "finding_id"), text: str(f, "text") };
    }),
    checks: list(r["verification_checks"] ?? [], (item) => {
      const c = rec(item);
      return { rule_id: str(c, "rule_id"), required: bool(c, "required"), result: str(c, "result"), reason: optStr(c, "reason") };
    }),
    uncertainties: strList(r["uncertainties"]),
  };
}
