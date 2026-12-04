/**
 * Pure Status Desk logic: response validation and derived display state.
 * No React here. All strings that come from the API are treated as untrusted text.
 */
import type { Tone } from "@zogo/ui";

export const PUBLISH_MISSION_TYPE = "status_desk_publish_notice";
export const MAX_NOTICE_CHARS = 2000;
export const MAX_RATIONALE_CHARS = 1000;
export const COMPONENTS_PATH = "/status-desk/components";

export interface ComponentRow {
  readonly componentId: string;
  readonly name: string;
  readonly status: string;
}

export interface MissionTask {
  readonly taskId: string;
  readonly name: string;
  readonly status: string;
  readonly attemptCount: number;
}

export interface PendingApproval {
  readonly approvalId: string;
  readonly actionSummary: Readonly<Record<string, unknown>>;
  readonly expiresAt: string;
}

export interface MissionView {
  readonly missionId: string;
  readonly missionType: string;
  readonly objective: string;
  readonly state: string;
  readonly stateReason: string;
  readonly correlationId: string;
  readonly createdAt: string;
  readonly updatedAt: string;
  readonly tasks: readonly MissionTask[];
  readonly pendingApprovals: readonly PendingApproval[];
}

function isRecord(value: unknown): value is Record<string, unknown> {
  return typeof value === "object" && value !== null && !Array.isArray(value);
}

function text(source: Record<string, unknown>, key: string): string {
  const value = source[key];
  if (typeof value !== "string") throw new Error(`Invalid field: ${key}`);
  return value;
}

export function parseComponents(payload: unknown): readonly ComponentRow[] {
  if (!isRecord(payload) || !Array.isArray(payload["components"])) throw new Error("Invalid components");
  return payload["components"].map((raw: unknown) => {
    if (!isRecord(raw)) throw new Error("Invalid component");
    return { componentId: text(raw, "component_id"), name: text(raw, "name"), status: text(raw, "status") };
  });
}

export function parseCreatedMissionId(payload: unknown): string {
  if (!isRecord(payload)) throw new Error("Invalid mission");
  return text(payload, "mission_id");
}

export function parseMission(payload: unknown): MissionView {
  if (!isRecord(payload) || !Array.isArray(payload["tasks"]) || !Array.isArray(payload["pending_approvals"])) {
    throw new Error("Invalid mission");
  }
  const tasks = payload["tasks"].map((raw: unknown): MissionTask => {
    if (!isRecord(raw)) throw new Error("Invalid task");
    const attempts = raw["attempt_count"];
    return {
      taskId: text(raw, "task_id"),
      name: text(raw, "name"),
      status: text(raw, "status"),
      attemptCount: typeof attempts === "number" ? attempts : 0,
    };
  });
  const pendingApprovals = payload["pending_approvals"].map((raw: unknown): PendingApproval => {
    if (!isRecord(raw)) throw new Error("Invalid approval");
    const summary = raw["action_summary"];
    return {
      approvalId: text(raw, "approval_id"),
      actionSummary: isRecord(summary) ? summary : {},
      expiresAt: text(raw, "expires_at"),
    };
  });
  return {
    missionId: text(payload, "mission_id"),
    missionType: text(payload, "mission_type"),
    objective: text(payload, "objective"),
    state: text(payload, "state"),
    stateReason: typeof payload["state_reason"] === "string" ? payload["state_reason"] : "",
    correlationId: typeof payload["correlation_id"] === "string" ? payload["correlation_id"] : "",
    createdAt: text(payload, "created_at"),
    updatedAt: text(payload, "updated_at"),
    tasks,
    pendingApprovals,
  };
}

export function componentTone(status: string): Tone {
  switch (status) {
    case "operational":
      return "success";
    case "degraded":
    case "maintenance":
      return "warning";
    case "outage":
      return "danger";
    default:
      return "neutral";
  }
}

export function missionTone(state: string): Tone {
  switch (state) {
    case "succeeded":
      return "success";
    case "failed":
      return "danger";
    case "needs_attention":
    case "awaiting_approval":
    case "cancelled":
      return "warning";
    case "queued":
    case "planning":
    case "running":
    case "verifying":
      return "info";
    default:
      return "neutral";
  }
}

export type StepState = "not_started" | "in_progress" | "done" | "failed" | "blocked";

export interface NoticeProgress {
  readonly approval: "pending" | "not_required_yet" | "resolved";
  readonly publish: StepState;
  readonly verification: StepState;
  /** True only when the mission itself reached `succeeded` and the verify task succeeded. */
  readonly verified: boolean;
}

function stepState(task: MissionTask | undefined): StepState {
  if (task === undefined) return "not_started";
  switch (task.status) {
    case "succeeded":
      return "done";
    case "running":
      return "in_progress";
    case "failed":
    case "needs_attention":
      return "failed";
    case "awaiting_approval":
    case "cancelled":
    case "skipped":
      return "blocked";
    default:
      return "not_started";
  }
}

/** Publish state and read-back verification come from server task records, never from model text. */
export function noticeProgress(mission: MissionView): NoticeProgress {
  const publish = stepState(mission.tasks.find((task) => task.name === "publish"));
  const verification = stepState(mission.tasks.find((task) => task.name === "verify"));
  const approval =
    mission.pendingApprovals.length > 0
      ? "pending"
      : mission.state === "awaiting_approval"
        ? "pending"
        : publish === "not_started"
          ? "not_required_yet"
          : "resolved";
  return {
    approval,
    publish,
    verification,
    verified: mission.state === "succeeded" && verification === "done",
  };
}

export function stepLabel(step: StepState): string {
  return {
    not_started: "Not started",
    in_progress: "In progress",
    done: "Done",
    failed: "Failed",
    blocked: "Blocked",
  }[step];
}

export function stepTone(step: StepState): Tone {
  return { not_started: "neutral", in_progress: "info", done: "success", failed: "danger", blocked: "warning" }[step] as Tone;
}

export function validateNotice(body: string): string | null {
  const trimmed = body.trim();
  if (trimmed === "") return "Enter the notice text.";
  if (trimmed.length > MAX_NOTICE_CHARS) return `Notice must be at most ${MAX_NOTICE_CHARS} characters.`;
  return null;
}

export function noticeObjective(body: string): string {
  const flat = body.trim().replace(/\s+/g, " ");
  const short = flat.length > 80 ? `${flat.slice(0, 77)}...` : flat;
  return `Publish Status Desk notice: ${short}`;
}

export function validateRationale(value: string): string | null {
  const trimmed = value.trim();
  if (trimmed === "") return "Enter a rationale for your decision.";
  if (trimmed.length > MAX_RATIONALE_CHARS) return `Rationale must be at most ${MAX_RATIONALE_CHARS} characters.`;
  return null;
}

/** Mission ids are UUIDs; reject anything else before it becomes part of a URL path. */
export function isMissionId(value: string): boolean {
  return /^[0-9a-fA-F-]{8,64}$/.test(value);
}
