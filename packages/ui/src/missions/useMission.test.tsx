import { act, renderHook, waitFor } from "@testing-library/react";
import { describe, expect, it, vi } from "vitest";
import type { MissionEvent } from "@zogo/contracts";
import { ApiError } from "../api";
import type { MissionClient } from "./missionClient";
import { useMissionEvents, useMissionEvidence } from "./useMission";

function ev(sequence: number): MissionEvent {
  return {
    event_id: `e${sequence}`,
    sequence,
    event_type: "x",
    correlation_id: "corr-0001",
    actor_kind: "system",
    payload: {},
    created_at: "2026-01-01T00:00:00Z",
  };
}

function client(overrides: Partial<MissionClient>): MissionClient {
  const fail = (): Promise<never> => Promise.reject(new Error("unused"));
  return { getMission: fail, getReport: fail, listEvents: fail, listEvidence: fail, ...overrides };
}

describe("mission hooks", () => {
  it("moves loading to empty for zero evidence", async () => {
    const listEvidence = vi.fn(async () => ({ mission_id: "m", label: null, limit: 100, evidence: [] }));
    const { result } = renderHook(() => useMissionEvidence(client({ listEvidence }), "m"));
    expect(result.current.state.status).toBe("loading");
    await waitFor(() => expect(result.current.state.status).toBe("empty"));
  });

  it("returns an error state with code and correlation id, then retries", async () => {
    let calls = 0;
    const listEvidence = vi.fn(async () => {
      calls += 1;
      if (calls === 1)
        throw new ApiError(500, "x", { code: "internal_error", message: "Failed.", correlation_id: "corr-1234" } as never);
      return { mission_id: "m", label: null, limit: 100, evidence: [] };
    });
    const { result } = renderHook(() => useMissionEvidence(client({ listEvidence }), "m"));
    await waitFor(() => expect(result.current.state.status).toBe("error"));
    expect(result.current.state).toMatchObject({ code: "internal_error", correlationId: "corr-1234" });
    act(() => result.current.retry());
    await waitFor(() => expect(result.current.state.status).toBe("empty"));
  });

  it("orders events and loads more with after_sequence and a capped limit", async () => {
    const listEvents = vi.fn(async (_id: string, o?: { afterSequence?: number; limit?: number }) => {
      const events = o?.afterSequence === 0 ? [ev(2), ev(1)] : [ev(3)];
      return { mission_id: "m", after_sequence: o?.afterSequence ?? 0, limit: o?.limit ?? 1, events };
    });
    const { result } = renderHook(() => useMissionEvents(client({ listEvents }), "m", 2));
    await waitFor(() => expect(result.current.state.status).toBe("success"));
    expect(listEvents).toHaveBeenLastCalledWith("m", { afterSequence: 0, limit: 2 });
    act(() => result.current.loadMore());
    await waitFor(() => {
      const s = result.current.state;
      expect(s.status === "success" && s.data.events.map((e) => e.sequence)).toEqual([1, 2, 3]);
    });
    expect(listEvents).toHaveBeenLastCalledWith("m", { afterSequence: 2, limit: 2 });
    const s = result.current.state;
    expect(s.status === "success" && s.data.hasMore).toBe(false);
  });
});
