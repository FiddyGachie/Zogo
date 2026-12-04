import type { Tone } from "@zogo/ui";
import type { Finding, Repository } from "./model";

/** Pure presentation rules. No React, no I/O, so they are unit-testable. */

/** The shared UUID check from @zogo/ui; re-exported so existing imports keep working. */
export { isUuid } from "@zogo/ui";

export function severityTone(value: string): Tone {
  switch (value) {
    case "critical":
    case "high":
      return "danger";
    case "medium":
      return "warning";
    case "low":
      return "info";
    default:
      return "neutral";
  }
}

export function stateTone(state: string): Tone {
  switch (state) {
    case "succeeded":
    case "resolved_verified":
    case "applied":
    case "approved":
    case "passed":
      return "success";
    case "failed":
    case "denied":
    case "expired":
    case "cancelled":
      return "danger";
    case "needs_attention":
    case "awaiting_approval":
    case "pending":
    case "pending_approval":
      return "warning";
    default:
      return "info";
  }
}

export function humanize(value: string): string {
  return value.replace(/_/g, " ");
}

export function formatTime(iso: string | null): string {
  if (iso === null) return "not recorded";
  const date = new Date(iso);
  return Number.isNaN(date.getTime())
    ? "invalid time"
    : date
        .toISOString()
        .replace("T", " ")
        .replace(/\.\d+Z$/, " UTC");
}

export interface FindingSummary {
  readonly total: number;
  readonly open: number;
  readonly bySeverity: Readonly<Record<string, number>>;
  readonly topScore: number | null;
}
export function summarizeFindings(
  findings: readonly Finding[],
): FindingSummary {
  const bySeverity: Record<string, number> = {};
  let topScore: number | null = null;
  for (const finding of findings) {
    bySeverity[finding.severity] = (bySeverity[finding.severity] ?? 0) + 1;
    if (
      finding.risk !== null &&
      (topScore === null || finding.risk.score > topScore)
    )
      topScore = finding.risk.score;
  }
  return {
    total: findings.length,
    open: findings.filter((f) => f.status === "open").length,
    bySeverity,
    topScore,
  };
}

export function countByCriticality(
  repositories: readonly Repository[],
): Readonly<Record<string, number>> {
  const out: Record<string, number> = {};
  for (const repository of repositories)
    out[repository.criticality] = (out[repository.criticality] ?? 0) + 1;
  return out;
}

/** Order that shows the most severe findings first; ties keep API order. */
const SEVERITY_ORDER = ["critical", "high", "medium", "low", "none", "unknown"];
export function sortFindings(findings: readonly Finding[]): readonly Finding[] {
  return [...findings].sort(
    (a, b) =>
      SEVERITY_ORDER.indexOf(a.severity) - SEVERITY_ORDER.indexOf(b.severity),
  );
}

/** A factor value is a decimal string in [0, 1]; returns a percentage for display, or null if invalid. */
export function factorPercent(value: string): number | null {
  const parsed = Number(value);
  if (!Number.isFinite(parsed) || parsed < 0 || parsed > 1) return null;
  return Math.round(parsed * 100);
}

export const FACTOR_LABELS: Readonly<Record<string, string>> = {
  e: "Exposure",
  x: "Exploitability evidence",
  p: "Privilege",
  c: "Asset criticality",
  k: "Confidence",
  f: "Freshness",
};

export function evidenceFreshness(
  items: readonly { readonly stale: boolean }[],
): "fresh" | "stale" | "none" {
  if (items.length === 0) return "none";
  return items.some((item) => item.stale) ? "stale" : "fresh";
}
