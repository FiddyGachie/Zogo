/**
 * Pure view-model logic for the read-only mission views. Nothing here decides a state
 * transition, policy outcome or verification result: it only groups, orders and flags
 * records the API already returned (Requirement 24.11).
 */
import type {
  EvidenceLabel,
  MissionDetailResponse,
  MissionEvent,
  MissionEvidenceItem,
  MissionTask,
  PendingApproval,
} from "@zogo/contracts";
import { ApiError } from "../api";

export type AsyncState<T> =
  | { status: "loading" }
  | { status: "empty" }
  | {
      status: "error";
      message: string;
      code?: string;
      correlationId?: string;
    }
  | { status: "success"; data: T };

export const EVIDENCE_LABELS: readonly EvidenceLabel[] = [
  "observed",
  "reported",
  "inferred",
  "assumed",
  "disputed",
];

/** Largest page the timeline requests (Requirement 24.14). */
export const MAX_EVENT_PAGE = 200;
export const DEFAULT_EVENT_PAGE = 100;

export const NEEDS_ATTENTION = "needs_attention";

/** Maps any thrown value to a display-safe error state: code and correlation id, no body or stack. */
export function toErrorState(error: unknown): Extract<AsyncState<never>, { status: "error" }> {
  if (error instanceof ApiError) {
    const body = error.error;
    return {
      status: "error",
      message: body?.message ?? "The request failed.",
      code: body?.code ?? `http_${error.status}`,
      ...(body?.correlation_id !== undefined ? { correlationId: body.correlation_id } : {}),
    };
  }
  if (error instanceof Error && error.name === "ZodError")
    return { status: "error", message: "The server returned an unexpected response.", code: "unexpected_response" };
  return { status: "error", message: "The request failed.", code: "request_failed" };
}

export function clampEventLimit(limit: number | undefined): number {
  if (limit === undefined || !Number.isFinite(limit)) return DEFAULT_EVENT_PAGE;
  return Math.min(MAX_EVENT_PAGE, Math.max(1, Math.floor(limit)));
}

/** Timeline order: `sequence` ascending, de-duplicated by `event_id` (first occurrence wins). */
export function orderEvents(events: readonly MissionEvent[]): MissionEvent[] {
  const seen = new Set<string>();
  const unique = events.filter((event) => {
    if (seen.has(event.event_id)) return false;
    seen.add(event.event_id);
    return true;
  });
  return unique.sort((a, b) => a.sequence - b.sequence);
}

/** Merges a further page into the loaded events and returns them in sequence order. */
export function appendEvents(
  current: readonly MissionEvent[],
  next: readonly MissionEvent[],
): MissionEvent[] {
  return orderEvents([...current, ...next]);
}

export function lastSequence(events: readonly MissionEvent[]): number {
  return events.reduce((max, event) => Math.max(max, event.sequence), 0);
}

/** Display-only freshness check. Evidence without `fresh_until` has no expiry and is not stale. */
export function isStale(item: Pick<MissionEvidenceItem, "fresh_until">, now: Date): boolean {
  if (item.fresh_until === null) return false;
  const until = Date.parse(item.fresh_until);
  return Number.isFinite(until) && until < now.getTime();
}

export interface EvidenceEntry {
  readonly item: MissionEvidenceItem;
  readonly stale: boolean;
}

export type EvidenceGroups = Readonly<Record<EvidenceLabel, readonly EvidenceEntry[]>>;

export interface GroupedEvidence {
  readonly groups: EvidenceGroups;
  /** Items whose label is not one of the five known labels. Shown, never dropped. */
  readonly unknownLabel: readonly EvidenceEntry[];
  readonly total: number;
}

/** Splits evidence into the five label groups, keeping API order inside each group. */
export function groupEvidence(items: readonly MissionEvidenceItem[], now: Date): GroupedEvidence {
  const groups: Record<EvidenceLabel, EvidenceEntry[]> = {
    observed: [],
    reported: [],
    inferred: [],
    assumed: [],
    disputed: [],
  };
  const unknownLabel: EvidenceEntry[] = [];
  for (const item of items) {
    const entry: EvidenceEntry = { item, stale: isStale(item, now) };
    const label = EVIDENCE_LABELS.find((known) => known === item.label);
    if (label === undefined) unknownLabel.push(entry);
    else groups[label].push(entry);
  }
  return { groups, unknownLabel, total: items.length };
}

/** Pending approvals, soonest expiry first. Approvals with an unparseable expiry go last. */
export function selectPendingApprovals(mission: Pick<MissionDetailResponse, "pending_approvals">): PendingApproval[] {
  const rank = (approval: PendingApproval): number => {
    const time = Date.parse(approval.expires_at);
    return Number.isFinite(time) ? time : Number.POSITIVE_INFINITY;
  };
  return [...mission.pending_approvals].sort((a, b) => rank(a) - rank(b));
}

export function isNeedsAttention(state: string): boolean {
  return state === NEEDS_ATTENTION;
}

export function tasksNeedingAttention(tasks: readonly MissionTask[]): MissionTask[] {
  return tasks.filter((task) => task.status === NEEDS_ATTENTION);
}

/** Reconcile actions that clear an unresolved intent (`mark_failed` leaves it unresolved). */
const INTENT_CLEARING_ACTIONS: ReadonlySet<string> = new Set(["resume", "confirm_applied"]);

export interface UnresolvedIntent {
  readonly intentId: string;
  readonly sequence: number;
  readonly reason: string | null;
}

function text(value: unknown): string | null {
  return typeof value === "string" && value !== "" ? value : null;
}

/**
 * Intents named by an `action_unresolved` event and not cleared by a later `reconciled`
 * event whose action is `resume` or `confirm_applied`. Derived from loaded events only,
 * so it covers the pages the timeline has loaded.
 */
export function unresolvedIntents(events: readonly MissionEvent[]): UnresolvedIntent[] {
  const open = new Map<string, UnresolvedIntent>();
  for (const event of orderEvents(events)) {
    if (event.event_type === "action_unresolved") {
      const intentId = text(event.payload["intent_id"]);
      if (intentId !== null)
        open.set(intentId, { intentId, sequence: event.sequence, reason: text(event.payload["reason"]) });
    } else if (event.event_type === "reconciled") {
      const action = text(event.payload["action"]);
      const ids = event.payload["intent_ids"];
      if (action !== null && INTENT_CLEARING_ACTIONS.has(action) && Array.isArray(ids))
        for (const id of ids) if (typeof id === "string") open.delete(id);
    }
  }
  return [...open.values()].sort((a, b) => a.sequence - b.sequence);
}

/** Tasks in dependency-first order (stable, ignores unknown dependencies, tolerates cycles). */
export function orderTasks(tasks: readonly MissionTask[]): MissionTask[] {
  const byId = new Map(tasks.map((task) => [task.task_id, task]));
  const placed = new Set<string>();
  const result: MissionTask[] = [];
  const visiting = new Set<string>();
  const visit = (task: MissionTask): void => {
    if (placed.has(task.task_id) || visiting.has(task.task_id)) return;
    visiting.add(task.task_id);
    for (const dependency of task.depends_on) {
      const parent = byId.get(dependency);
      if (parent !== undefined) visit(parent);
    }
    visiting.delete(task.task_id);
    placed.add(task.task_id);
    result.push(task);
  };
  for (const task of tasks) visit(task);
  return result;
}

/** Tone for text badges. The text is always shown too, so colour is never the only signal. */
export function stateTone(state: string): "neutral" | "success" | "warning" | "danger" | "info" {
  if (state === "succeeded" || state === "passed") return "success";
  if (state === "failed" || state === "cancelled") return "danger";
  if (state === NEEDS_ATTENTION || state === "awaiting_approval") return "warning";
  if (state === "running" || state === "verifying" || state === "planning") return "info";
  return "neutral";
}

export function humanizeToken(value: string): string {
  return value.replace(/_/g, " ");
}
