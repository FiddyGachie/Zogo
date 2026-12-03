import { describe, expect, it } from "vitest";
import { parseFinding, parseForecast, parseMission, parseRiskReport } from "./model";

const finding = {
  finding_id: "f1",
  finding_type: "exposed_secret",
  rule_id: "S1",
  severity: "high",
  title: "Leaked token",
  locator_key: "a.txt:1",
  status: "open",
  risk: null,
  evidence: [{ evidence_id: "e1", label: "observed", source: "scan.sarif", locator: "a.txt:1", observed_at: "2025-01-01T00:00:00Z", stale: false, excerpt: "x" }],
  limitations: ["exploit_status_unknown"],
};

describe("model parsers", () => {
  it("accepts a valid finding", () => {
    expect(parseFinding(finding).evidence[0]?.locator).toBe("a.txt:1");
  });

  it("rejects a finding with a missing field", () => {
    const { title: _title, ...rest } = finding;
    expect(() => parseFinding(rest)).toThrow();
  });

  it("rejects non-object payloads", () => {
    expect(() => parseFinding(null)).toThrow();
    expect(() => parseRiskReport([])).toThrow();
  });

  it("parses a risk report with factors", () => {
    const report = parseRiskReport({
      scope_statement: "s",
      scoring_version: "v",
      complete: true,
      limitations: [],
      items: [{ risk_item_id: "r", finding_id: "f", factors: { e: "0.5" }, factor_sources: { e: "declared" }, b: "1", q: "1", score: 50, risk_band: "medium", scoring_version: "v", rank: 1, evidence_ids: ["e1"] }],
    });
    expect(report.items[0]?.factors["e"]).toBe("0.5");
  });

  it("parses an empty forecast", () => {
    expect(parseForecast({ scenarios: [], limitations: ["runtime_telemetry_not_collected"] }).scenarios).toEqual([]);
  });

  it("parses a mission and tolerates missing optional lists", () => {
    const mission = parseMission({ mission_id: "m", mission_type: "t", objective: "o", state: "queued", state_reason: "", cancel_requested: false, correlation_id: "c", created_at: "a", updated_at: "b", deadline_at: "d" });
    expect(mission.tasks).toEqual([]);
  });
});
