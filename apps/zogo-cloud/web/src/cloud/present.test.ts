import { describe, expect, it } from "vitest";
import type { Finding } from "./model";
import { evidenceFreshness, factorPercent, formatTime, isUuid, severityTone, sortFindings, stateTone, summarizeFindings } from "./present";

function finding(id: string, severity: string, score: number | null, status = "open"): Finding {
  return {
    finding_id: id,
    finding_type: "vulnerable_dependency",
    rule_id: "R1",
    severity,
    title: id,
    locator_key: "x",
    status,
    risk: score === null ? null : { score, risk_band: "high", rank: 1 },
    evidence: [],
    limitations: [],
  };
}

describe("present", () => {
  it("validates UUIDs before they are used in paths", () => {
    expect(isUuid("00000000-0000-4000-8000-00000000a001")).toBe(true);
    expect(isUuid("../../etc/passwd")).toBe(false);
    expect(isUuid("")).toBe(false);
  });

  it("maps severity and state to tones", () => {
    expect(severityTone("critical")).toBe("danger");
    expect(severityTone("medium")).toBe("warning");
    expect(severityTone("unknown")).toBe("neutral");
    expect(stateTone("succeeded")).toBe("success");
    expect(stateTone("needs_attention")).toBe("warning");
    expect(stateTone("failed")).toBe("danger");
  });

  it("summarizes findings deterministically", () => {
    const summary = summarizeFindings([finding("a", "high", 70), finding("b", "low", null), finding("c", "high", 85, "issue_opened")]);
    expect(summary).toEqual({ total: 3, open: 2, bySeverity: { high: 2, low: 1 }, topScore: 85 });
  });

  it("sorts most severe first without mutating the input", () => {
    const input = [finding("l", "low", null), finding("c", "critical", null), finding("m", "medium", null)];
    expect(sortFindings(input).map((f) => f.finding_id)).toEqual(["c", "m", "l"]);
    expect(input[0]?.finding_id).toBe("l");
  });

  it("converts factors to percentages and rejects out-of-range values", () => {
    expect(factorPercent("0.8")).toBe(80);
    expect(factorPercent("1.5")).toBeNull();
    expect(factorPercent("abc")).toBeNull();
  });

  it("reports evidence freshness", () => {
    expect(evidenceFreshness([])).toBe("none");
    expect(evidenceFreshness([{ stale: false }])).toBe("fresh");
    expect(evidenceFreshness([{ stale: false }, { stale: true }])).toBe("stale");
  });

  it("formats times and flags invalid ones", () => {
    expect(formatTime("2025-01-02T03:04:05.000Z")).toBe("2025-01-02 03:04:05 UTC");
    expect(formatTime(null)).toBe("not recorded");
    expect(formatTime("nope")).toBe("invalid time");
  });
});
