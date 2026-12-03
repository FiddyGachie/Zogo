import type { Tone } from "@zogo/ui";

export function freshnessTone(state: string): Tone {
  if (state === "fresh") return "success";
  if (state === "stale") return "warning";
  if (state === "offline") return "danger";
  return "neutral";
}

export function severityTone(severity: string): Tone {
  if (severity === "critical" || severity === "high") return "danger";
  if (severity === "medium") return "warning";
  return "neutral";
}

export function humanize(code: string): string {
  return code.replace(/_/g, " ");
}

export function formatTime(iso: string | null): string {
  if (iso === null) return "never";
  const date = new Date(iso);
  return Number.isNaN(date.getTime()) ? iso : date.toISOString().replace("T", " ").replace(/\.\d+Z$/, "Z").replace(/Z$/, " UTC");
}

export function formatAge(seconds: number | null): string {
  if (seconds === null) return "no reading";
  if (seconds < 60) return `${seconds} s ago`;
  if (seconds < 3600) return `${Math.floor(seconds / 60)} min ago`;
  return `${Math.floor(seconds / 3600)} h ago`;
}

export function percent(confidence: string): string {
  const value = Number(confidence);
  return Number.isFinite(value) ? `${Math.round(value * 100)}%` : confidence;
}
