import { describe, expect, it } from "vitest";
import type {
  MissionEvent,
  MissionEvidenceItem,
  MissionTask,
} from "@zogo/contracts";
import { ApiError } from "../api";
import {
  appendEvents,
  clampEventLimit,
  groupEvidence,
  isNeedsAttention,
  isStale,
  orderEvents,
  orderTasks,
  selectPendingApprovals,
  tasksNeedingAttention,
  toErrorState,
  unresolvedIntents,
} from "./missionState";

const NOW = new Date("2026-01-01T12:00:00Z");

function evidence(
  id: string,
  label: string,
  freshUntil: string | null = null,
): MissionEvidenceItem {
  return {
    evidence_id: id,
    label,
    source: null,
    locator: null,
    checksum: null,
    content_ref: null,
    collected_at: "2026-01-01T00:00:00Z",
    observed_at: null,
    fresh_until: freshUntil,
    confidence: null,
    classification: null,
    provenance: {},
    collector: null,
  };
}

function event(
  sequence: number,
  type: string,
  payload: Record<string, unknown> = {},
  id = `e${sequence}`,
): MissionEvent {
  return {
    event_id: id,
    sequence,
    event_type: type,
    correlation_id: "corr-0001",
    actor_kind: "system",
    payload,
    created_at: "2026-01-01T00:00:00Z",
  };
}

function task(
  id: string,
  status: string,
  dependsOn: string[] = [],
): MissionTask {
  return {
    task_id: id,
    name: id,
    status,
    attempt_count: 0,
    depends_on: dependsOn,
    correlation_id: "corr-0001",
  };
}

describe("evidence grouping and staleness", () => {
  it("splits into the five label groups and keeps unknown labels visible", () => {
    const grouped = groupEvidence(
      [
        evidence("a", "observed"),
        evidence("b", "disputed"),
        evidence("c", "observed"),
        evidence("d", "weird"),
      ],
      NOW,
    );
    expect(grouped.groups.observed.map((e) => e.item.evidence_id)).toEqual([
      "a",
      "c",
    ]);
    expect(grouped.groups.disputed).toHaveLength(1);
    expect(grouped.groups.reported).toHaveLength(0);
    expect(grouped.unknownLabel.map((e) => e.item.evidence_id)).toEqual(["d"]);
    expect(grouped.total).toBe(4);
  });

  it("flags stale only when fresh_until is in the past", () => {
    expect(isStale({ fresh_until: "2026-01-01T11:59:59Z" }, NOW)).toBe(true);
    expect(isStale({ fresh_until: "2026-01-01T12:00:01Z" }, NOW)).toBe(false);
    expect(isStale({ fresh_until: null }, NOW)).toBe(false);
    expect(isStale({ fresh_until: "not a date" }, NOW)).toBe(false);
    const grouped = groupEvidence(
      [evidence("a", "observed", "2025-12-31T00:00:00Z")],
      NOW,
    );
    expect(grouped.groups.observed[0]?.stale).toBe(true);
  });
});

describe("timeline ordering", () => {
  it("orders by sequence ascending and drops duplicate event ids", () => {
    const ordered = orderEvents([
      event(3, "c"),
      event(1, "a"),
      event(2, "b"),
      event(2, "b", {}, "e2"),
    ]);
    expect(ordered.map((e) => e.sequence)).toEqual([1, 2, 3]);
  });

  it("appends later pages in order", () => {
    const merged = appendEvents(
      [event(1, "a"), event(2, "b")],
      [event(3, "c")],
    );
    expect(merged.map((e) => e.sequence)).toEqual([1, 2, 3]);
  });

  it("caps the page limit at 200", () => {
    expect(clampEventLimit(undefined)).toBe(100);
    expect(clampEventLimit(5000)).toBe(200);
    expect(clampEventLimit(0)).toBe(1);
  });
});

describe("pending approvals and attention", () => {
  it("selects pending approvals soonest expiry first", () => {
    const approvals = selectPendingApprovals({
      pending_approvals: [
        {
          approval_id: "late",
          action_summary: {},
          expires_at: "2026-01-02T00:00:00Z",
        },
        { approval_id: "bad", action_summary: {}, expires_at: "??" },
        {
          approval_id: "soon",
          action_summary: {},
          expires_at: "2026-01-01T13:00:00Z",
        },
      ],
    });
    expect(approvals.map((a) => a.approval_id)).toEqual([
      "soon",
      "late",
      "bad",
    ]);
  });

  it("detects needs_attention state and tasks", () => {
    expect(isNeedsAttention("needs_attention")).toBe(true);
    expect(isNeedsAttention("running")).toBe(false);
    expect(
      tasksNeedingAttention([
        task("a", "needs_attention"),
        task("b", "succeeded"),
      ]).map((t) => t.task_id),
    ).toEqual(["a"]);
  });

  it("lists unresolved intents until resume or confirm_applied clears them", () => {
    const events = [
      event(1, "action_unresolved", {
        intent_id: "i1",
        reason: "lease_lost_before_receipt",
      }),
      event(2, "action_unresolved", { intent_id: "i2" }),
      event(3, "action_unresolved", { intent_id: "i3" }),
      event(4, "reconciled", { action: "resume", intent_ids: ["i1"] }),
      event(5, "reconciled", { action: "mark_failed", intent_ids: ["i2"] }),
    ];
    expect(unresolvedIntents(events).map((i) => i.intentId)).toEqual([
      "i2",
      "i3",
    ]);
    expect(unresolvedIntents(events.slice(0, 1))[0]?.reason).toBe(
      "lease_lost_before_receipt",
    );
  });

  it("orders tasks dependencies first and tolerates cycles", () => {
    expect(
      orderTasks([
        task("c", "queued", ["b"]),
        task("b", "queued", ["a"]),
        task("a", "queued"),
      ]).map((t) => t.task_id),
    ).toEqual(["a", "b", "c"]);
    expect(
      orderTasks([task("x", "queued", ["y"]), task("y", "queued", ["x"])]),
    ).toHaveLength(2);
  });
});

describe("error state selection", () => {
  it("shows code and correlation id from an envelope and nothing else", () => {
    const error = new ApiError(404, "Mission not found.", {
      code: "not_found",
      message: "Mission not found.",
      correlation_id: "corr-9999",
    } as never);
    expect(toErrorState(error)).toEqual({
      status: "error",
      message: "Mission not found.",
      code: "not_found",
      correlationId: "corr-9999",
    });
  });

  it("uses a generic message for unknown failures", () => {
    expect(toErrorState(new TypeError("boom: secret-token"))).toEqual({
      status: "error",
      message: "The request failed.",
      code: "request_failed",
    });
  });
});
