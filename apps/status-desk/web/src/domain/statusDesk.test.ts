import { describe, expect, it } from "vitest";
import {
  isMissionId,
  noticeObjective,
  noticeProgress,
  parseComponents,
  parseMission,
  validateNotice,
  validateRationale,
} from "./statusDesk";

function mission(state: string, tasks: { name: string; status: string }[], approvals: unknown[] = []): unknown {
  return {
    mission_id: "m-1234567890",
    mission_type: "status_desk_publish_notice",
    objective: "o",
    state,
    created_at: "t",
    updated_at: "t",
    tasks: tasks.map((task, index) => ({ task_id: `t${index}`, attempt_count: 1, ...task })),
    pending_approvals: approvals,
  };
}

describe("parsing", () => {
  it("rejects malformed component payloads", () => {
    expect(() => parseComponents({ components: [{ name: "API" }] })).toThrow();
    expect(() => parseComponents(null)).toThrow();
  });
  it("parses components", () => {
    expect(parseComponents({ components: [{ component_id: "c", name: "API", status: "operational" }] })).toHaveLength(1);
  });
});

describe("noticeProgress", () => {
  it("is not verified until the mission succeeded and the verify task succeeded", () => {
    const running = noticeProgress(
      parseMission(mission("running", [{ name: "publish", status: "succeeded" }, { name: "verify", status: "running" }])),
    );
    expect(running.verified).toBe(false);
    const modelClaim = noticeProgress(
      parseMission(mission("verifying", [{ name: "publish", status: "succeeded" }, { name: "verify", status: "succeeded" }])),
    );
    expect(modelClaim.verified).toBe(false);
    const done = noticeProgress(
      parseMission(mission("succeeded", [{ name: "publish", status: "succeeded" }, { name: "verify", status: "succeeded" }])),
    );
    expect(done.verified).toBe(true);
  });
  it("reports a pending approval", () => {
    const view = parseMission(
      mission("awaiting_approval", [{ name: "publish", status: "awaiting_approval" }], [
        { approval_id: "a", action_summary: { x: 1 }, expires_at: "e" },
      ]),
    );
    expect(noticeProgress(view).approval).toBe("pending");
    expect(noticeProgress(view).publish).toBe("blocked");
  });
});

describe("validation", () => {
  it("validates notice text and rationale", () => {
    expect(validateNotice("  ")).not.toBeNull();
    expect(validateNotice("x".repeat(2001))).not.toBeNull();
    expect(validateNotice("ok")).toBeNull();
    expect(validateRationale("")).not.toBeNull();
    expect(validateRationale("fine")).toBeNull();
  });
  it("shortens objectives and restricts mission ids", () => {
    expect(noticeObjective("a\n".repeat(100)).length).toBeLessThan(120);
    expect(isMissionId("../etc")).toBe(false);
    expect(isMissionId("0f8fad5b-d9cb-469f-a165-70867728950e")).toBe(true);
  });
});
