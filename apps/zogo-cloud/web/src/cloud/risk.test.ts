import { describe, expect, it } from "vitest";
import { computeBreakdown, parseFactor, recomputeScore, riskBand } from "./risk";
import { getSampleWorkspace } from "./sample/fixtures";
import { deriveWorkflow } from "./workflow";

const SERVER_EXAMPLE = {
  exposure: "0.3000",
  exploitability: "0.8000",
  privilege: "0.2500",
  criticality: "0.5000",
  confidence: "0.8000",
  freshness: "1.0000",
};

describe("risk breakdown (cloud-risk-v1)", () => {
  it("reproduces the server's seeded score for a high-severity finding", () => {
    // b = 0.465, q = 0.9, floor(100 * 0.465 * 0.9 + 0.5) = 42 (apps/zogo-cloud/domain/zogo_cloud/store.py seed path)
    expect(recomputeScore(SERVER_EXAMPLE)).toBe(42);
    expect(riskBand(42)).toBe("medium");
  });

  it("accepts letter keys and long keys alike", () => {
    expect(recomputeScore({ e: "0.3", x: "0.8", p: "0.25", c: "0.5", k: "0.8", f: "1" })).toBe(42);
  });

  it("points always add up to the recomputed score", () => {
    const values = ["0", "0.0001", "0.1234", "0.3333", "0.5", "0.6667", "0.9999", "1"];
    for (const e of values)
      for (const x of values.slice(2, 6))
        for (const k of values.slice(3)) {
          const factors = { e, x, p: "0.25", c: "0.75", k, f: "0.9" };
          const breakdown = computeBreakdown(factors, {}, 0);
          if (!breakdown.complete) throw new Error("expected complete");
          expect(breakdown.rows.reduce((sum, row) => sum + row.points, 0)).toBe(breakdown.total);
          // Independent float reference (values chosen away from .5 rounding boundaries).
          const b = 0.3 * Number(e) + 0.25 * Number(x) + 0.2 * 0.25 + 0.25 * 0.75;
          const q = 0.5 + 0.5 * Number(k) * 0.9;
          expect(Math.abs(breakdown.total - Math.floor(100 * b * q + 0.5))).toBeLessThanOrEqual(1);
        }
  });

  it("reports a mismatch with the API score instead of hiding it", () => {
    const breakdown = computeBreakdown(SERVER_EXAMPLE, { exposure: "evidence" }, 72);
    expect(breakdown.complete && breakdown.matchesReported).toBe(false);
    expect(breakdown.complete && breakdown.rows[0]?.source).toBe("evidence");
    expect(breakdown.complete && breakdown.qualityMultiplier).toBe("0.9000");
  });

  it("marks missing or out-of-range factors as incomplete", () => {
    const breakdown = computeBreakdown({ e: "0.8", x: "1.5" }, {}, 50);
    expect(breakdown.complete).toBe(false);
    if (!breakdown.complete) expect(breakdown.invalid).toEqual(["x", "p", "c", "k", "f"]);
    expect(parseFactor("abc")).toBeNull();
    expect(parseFactor("0.12345")).toBeNull();
    expect(parseFactor("1.0000")).toBe(10_000n);
    expect(parseFactor(".5")).toBe(5_000n);
  });
});

describe("sample fixtures", () => {
  const sample = getSampleWorkspace();

  it("every sample risk score equals the sum of its factor points from the shared breakdown code", () => {
    expect(sample.riskReport.items.length).toBeGreaterThan(0);
    for (const item of sample.riskReport.items) {
      const breakdown = computeBreakdown(item.factors, item.factor_sources, item.score);
      if (!breakdown.complete) throw new Error("sample breakdown incomplete");
      expect(breakdown.matchesReported).toBe(true);
      expect(breakdown.rows.reduce((sum, row) => sum + row.points, 0)).toBe(item.score);
      expect(item.risk_band).toBe(riskBand(item.score));
    }
  });

  it("uses only obviously fictional identifiers and no real advisory IDs", () => {
    const text = JSON.stringify(sample);
    expect(text).not.toMatch(/CVE-\d{4}-\d+/i);
    expect(text).not.toMatch(/GHSA-|PYSEC-|OSV-/i);
    expect(text).not.toMatch(/known_exploited|actively exploited/i);
    for (const finding of sample.findings) {
      expect(finding.title.startsWith("SAMPLE")).toBe(true);
      expect(finding.rule_id.startsWith("SAMPLE-")).toBe(true);
      expect(finding.finding_id.startsWith("00000000-0000-4000-8000-")).toBe(true);
    }
    for (const repository of sample.repositories) expect(repository.full_name).toMatch(/^example-org\/sample-/);
  });
});

describe("onboarding workflow", () => {
  it("shows the first step as current in an empty workspace", () => {
    const state = deriveWorkflow({ repositories: 0, findings: 0, scoredRisks: 0 });
    expect(state.empty).toBe(true);
    expect(state.steps.map((step) => step.status)).toEqual(["current", "upcoming", "upcoming"]);
  });
  it("advances as data appears and completes when risks are scored", () => {
    expect(deriveWorkflow({ repositories: 2, findings: 0, scoredRisks: 0 }).steps.map((s) => s.status)).toEqual(["done", "current", "upcoming"]);
    const done = deriveWorkflow({ repositories: 2, findings: 4, scoredRisks: 4 });
    expect(done.complete).toBe(true);
    expect(done.empty).toBe(false);
  });
  it("does not guess while counts are unavailable", () => {
    expect(deriveWorkflow({ repositories: null, findings: null, scoredRisks: null }).steps.map((s) => s.status)).toEqual(["unknown", "unknown", "unknown"]);
  });
});
