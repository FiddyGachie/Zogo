export type Tone = "neutral" | "success" | "warning" | "danger" | "info";

export type ZogoAppId = "cloud" | "home" | "status-desk";

/** Joins class names, skipping falsy values. */
export function cx(...parts: readonly (string | false | null | undefined)[]): string {
  return parts.filter((part): part is string => typeof part === "string" && part !== "").join(" ");
}
