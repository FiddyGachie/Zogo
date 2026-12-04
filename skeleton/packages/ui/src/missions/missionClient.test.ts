import { describe, expect, it, vi } from "vitest";
import { createMission, MissionApiError } from "./missionClient";

describe("createMission", () => {
  it("sends app header and idempotency key without tenant or app body fields", async () => {
    const fetchImpl = vi.fn(async (_input: string, init?: RequestInit) => {
      return new Response(
        JSON.stringify({
          mission_id: "mission-1",
          app_id: "cloud",
          mission_type: "reference_noop",
          objective: "Investigate",
          state: "queued",
          created_at: "2026-01-01T00:00:00Z",
        }),
        { status: 201, headers: { "Content-Type": "application/json" } },
      );
    });
    vi.stubGlobal("fetch", fetchImpl);
    const mission = await createMission(
      "/api/v1",
      "cloud",
      "test:alice",
      "idem-key-123",
      { mission_type: "reference_noop", objective: "Investigate", inputs: {} },
    );
    expect(mission.state).toBe("queued");
    const [, init] = fetchImpl.mock.calls[0] as [string, RequestInit];
    expect((init.headers as Record<string, string>)["X-Zogo-App"]).toBe("cloud");
    expect((init.headers as Record<string, string>)["Idempotency-Key"]).toBe("idem-key-123");
    expect(init.body).not.toContain("tenant_id");
    expect(init.body).not.toContain("app_id");
  });

  it("parses a fixed error envelope", async () => {
    vi.stubGlobal(
      "fetch",
      vi.fn(async () =>
        new Response(
          JSON.stringify({
            error: {
              code: "not_found",
              message: "Not found",
              correlation_id: "corr-123",
              details: [],
            },
          }),
          { status: 404, headers: { "Content-Type": "application/json" } },
        ),
      ),
    );
    await expect(
      createMission("/api/v1", "cloud", null, "idem-key-123", {
        mission_type: "reference_noop",
        objective: "Investigate",
        inputs: {},
      }),
    ).rejects.toBeInstanceOf(MissionApiError);
  });
});
