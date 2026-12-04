import { describe, expect, it, vi } from "vitest";
import { ApiError } from "../api";
import { LocalTestAuthProvider } from "../auth";
import { createMissionClient } from "./missionClient";

const ID = "11111111-1111-4111-8111-111111111111";

const mission = {
  mission_id: ID,
  mission_type: "reference_noop",
  app_id: "cloud",
  objective: "Investigate",
  state: "running",
  state_reason: "",
  cancel_requested: false,
  correlation_id: "corr-1",
  created_at: "2026-01-01T00:00:00Z",
  updated_at: "2026-01-01T00:00:01Z",
  deadline_at: "2026-01-01T01:00:00Z",
  tasks: [{ task_id: "t1", name: "plan", status: "queued", attempt_count: 0, depends_on: [], correlation_id: "c" }],
  pending_approvals: [],
};
const report = {
  mission_id: ID,
  objective: "Investigate",
  state: "succeeded",
  findings: [],
  evidence: {},
  verification_checks: [{ rule_id: "r1", required: true, result: "pass", reason: null, evidence_ids: [] }],
  uncertainties: ["none"],
  narrative: { source_of_truth: false },
};

function setup(status: number, body: unknown) {
  const calls: { url: string; init: RequestInit }[] = [];
  const fetchImpl = vi.fn(async (url: string, init?: RequestInit) => {
    calls.push({ url, init: init ?? {} });
    return new Response(typeof body === "string" ? body : JSON.stringify(body), {
      status,
      headers: { "Content-Type": "application/json" },
    });
  });
  const client = createMissionClient({
    baseUrl: "/api/v1",
    appId: "cloud",
    auth: new LocalTestAuthProvider("alice"),
    fetchImpl,
  });
  return { client, calls };
}

describe("missionClient reads", () => {
  it("sends GET with X-Zogo-App and bearer token, no body, and no tenant/app id in the URL", async () => {
    const { client, calls } = setup(200, mission);
    const result = await client.getMission(ID);
    expect(result.state).toBe("running");
    const call = calls[0]!;
    const headers = call.init.headers as Record<string, string>;
    expect(call.init.method).toBe("GET");
    expect(call.init.body).toBeUndefined();
    expect(headers["X-Zogo-App"]).toBe("cloud");
    expect(headers["Authorization"]).toBe("Bearer test:alice");
    expect(call.url).toBe(`/api/v1/missions/${ID}`);
    expect(call.url).not.toMatch(/tenant|app_id|cloud/);
  });

  it("uses only GET for every method and keeps ids out of query strings", async () => {
    const { client, calls } = setup(200, {});
    await client.listEvents(ID, { afterSequence: 3, limit: 10 }).catch(() => undefined);
    await client.listEvidence(ID, { label: "observed", limit: 5 }).catch(() => undefined);
    await client.getReport(ID).catch(() => undefined);
    expect(calls.map((c) => c.init.method)).toEqual(["GET", "GET", "GET"]);
    expect(calls[0]!.url).toBe(`/api/v1/missions/${ID}/events?after_sequence=3&limit=10`);
    expect(calls[1]!.url).toBe(`/api/v1/missions/${ID}/evidence?label=observed&limit=5`);
    for (const call of calls) {
      expect(call.init.body).toBeUndefined();
      expect(call.url).not.toMatch(/tenant_id|app_id/);
    }
  });

  it("sends the tenant only as a header when provided", async () => {
    const { calls } = setup(200, mission);
    const fetchImpl = vi.fn(async (url: string, init?: RequestInit) => {
      calls.push({ url, init: init ?? {} });
      return new Response(JSON.stringify(mission), { status: 200 });
    });
    const client = createMissionClient({
      baseUrl: "/api/v1",
      appId: "cloud",
      auth: new LocalTestAuthProvider("alice"),
      tenantId: "22222222-2222-4222-8222-222222222222",
      fetchImpl,
    });
    await client.getMission(ID);
    expect((calls[0]!.init.headers as Record<string, string>)["X-Zogo-Tenant"]).toBe(
      "22222222-2222-4222-8222-222222222222",
    );
    expect(calls[0]!.url).not.toContain("2222");
  });

  it("validates the report response at runtime", async () => {
    const ok = await setup(200, report).client.getReport(ID);
    expect(ok.narrative.source_of_truth).toBe(false);
    await expect(setup(200, { ...report, narrative: { source_of_truth: true } }).client.getReport(ID)).rejects.toBeInstanceOf(
      ApiError,
    );
    await expect(setup(200, { ...mission, extra: 1 }).client.getMission(ID)).rejects.toBeInstanceOf(ApiError);
  });

  it("parses the Error_Envelope into an ApiError", async () => {
    const envelope = {
      error: { code: "not_found", message: "Not found", correlation_id: "corr-9", details: [] },
    };
    const error = await setup(404, envelope).client.getMission(ID).catch((e: unknown) => e);
    expect(error).toBeInstanceOf(ApiError);
    const api = error as ApiError;
    expect(api.status).toBe(404);
    expect(api.error?.code).toBe("not_found");
    expect(api.error?.correlation_id).toBe("corr-9");
  });

  it.each([
    ["non-JSON body", "<html>oops</html>"],
    ["missing error key", { message: "x" }],
    ["missing correlation_id", { error: { code: "x", message: "m", details: [] } }],
    ["extra field", { error: { code: "x", message: "m", correlation_id: "c", details: [], stack: "s" } }],
    ["wrong details type", { error: { code: "x", message: "m", correlation_id: "c", details: "no" } }],
  ])("treats a malformed envelope (%s) as an ApiError with no envelope", async (_name, body) => {
    const error = await setup(500, body).client.getMission(ID).catch((e: unknown) => e);
    expect(error).toBeInstanceOf(ApiError);
    expect((error as ApiError).status).toBe(500);
    expect((error as ApiError).error).toBeNull();
  });
});
