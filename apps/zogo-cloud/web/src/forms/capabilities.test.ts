import { ApiError } from "@zogo/ui";
import { renderHook, waitFor } from "@testing-library/react";
import { beforeEach, describe, expect, it, vi } from "vitest";
import {
  enabledProviders,
  parseCapabilities,
  useCapabilities,
} from "./capabilities";

const request = vi.fn();

vi.mock("@zogo/ui", async (importOriginal) => {
  const actual = await importOriginal<typeof import("@zogo/ui")>();
  return { ...actual, useApiClient: () => client };
});
const client = { request: (...args: unknown[]) => request(...args) };

const BODY = {
  providers: [
    { provider_id: "github", enabled: true, reason: null },
    {
      provider_id: "gitlab",
      enabled: true,
      reason: null,
      instances: [{ label: "gitlab-com", host: "gitlab.com" }],
    },
    { provider_id: "local_fixture", enabled: false, reason: "not_local_env" },
    { provider_id: "local_checkout", enabled: false, reason: "not_local_env" },
  ],
  scan_formats: ["sarif", "pip_audit", "npm_audit"],
  max_scan_bytes: 1048576,
  forecast_horizon_days_options: [7, 30, 90],
  remediation_types_by_provider: {
    github: ["issue", "patch"],
    gitlab: ["patch"],
  },
};

describe("parseCapabilities", () => {
  it("parses the API shape", () => {
    const parsed = parseCapabilities(BODY);
    expect(parsed.max_scan_bytes).toBe(1048576);
    expect(parsed.providers[1]?.instances).toEqual([
      { label: "gitlab-com", host: "gitlab.com" },
    ]);
    expect(parsed.providers[0]?.instances).toEqual([]);
    expect(parsed.remediation_types_by_provider["github"]).toEqual([
      "issue",
      "patch",
    ]);
    expect(enabledProviders(parsed).map((p) => p.provider_id)).toEqual([
      "github",
      "gitlab",
    ]);
  });

  it.each([
    ["not an object", null],
    [
      "unknown provider",
      {
        ...BODY,
        providers: [{ provider_id: "bitbucket", enabled: true, reason: null }],
      },
    ],
    [
      "non-boolean enabled",
      {
        ...BODY,
        providers: [{ provider_id: "github", enabled: "yes", reason: null }],
      },
    ],
    ["bad max_scan_bytes", { ...BODY, max_scan_bytes: "1" }],
    ["zero max_scan_bytes", { ...BODY, max_scan_bytes: 0 }],
    ["bad horizon", { ...BODY, forecast_horizon_days_options: ["7"] }],
    [
      "bad remediation map",
      { ...BODY, remediation_types_by_provider: { github: "issue" } },
    ],
    ["missing providers", { ...BODY, providers: undefined }],
  ])("rejects %s", (_name, payload) => {
    expect(() => parseCapabilities(payload)).toThrow();
  });
});

describe("useCapabilities", () => {
  beforeEach(() => {
    request.mockReset();
  });

  it("starts loading, then succeeds with parsed data", async () => {
    request.mockImplementation(
      (_p: string, options: { parse: (p: unknown) => unknown }) =>
        Promise.resolve(options.parse(BODY)),
    );
    const { result } = renderHook(() => useCapabilities());
    expect(result.current.state).toEqual({ status: "loading" });
    await waitFor(() => expect(result.current.state.status).toBe("success"));
    expect(request.mock.calls[0]?.[0]).toBe("/cloud/capabilities");
  });

  it("is empty when no provider is enabled", async () => {
    const none = {
      ...BODY,
      providers: BODY.providers.map((p) => ({ ...p, enabled: false })),
    };
    request.mockImplementation(
      (_p: string, options: { parse: (p: unknown) => unknown }) =>
        Promise.resolve(options.parse(none)),
    );
    const { result } = renderHook(() => useCapabilities());
    await waitFor(() => expect(result.current.state.status).toBe("empty"));
  });

  it("reports an API error with code and correlation id, and retry reloads", async () => {
    request.mockRejectedValueOnce(
      new ApiError(503, "Unavailable", {
        code: "feature_disabled",
        message: "Unavailable",
        correlation_id: "c-9",
        details: [],
      }),
    );
    request.mockImplementationOnce(
      (_p: string, options: { parse: (p: unknown) => unknown }) =>
        Promise.resolve(options.parse(BODY)),
    );
    const { result } = renderHook(() => useCapabilities());
    await waitFor(() => expect(result.current.state.status).toBe("error"));
    expect(result.current.state).toEqual({
      status: "error",
      message: "Unavailable",
      code: "feature_disabled",
      correlationId: "c-9",
    });
    result.current.retry();
    await waitFor(() => expect(result.current.state.status).toBe("success"));
    expect(request).toHaveBeenCalledTimes(2);
  });

  it("maps an unexpected failure to a generic error", async () => {
    request.mockRejectedValueOnce(new Error("kaboom"));
    const { result } = renderHook(() => useCapabilities());
    await waitFor(() => expect(result.current.state.status).toBe("error"));
    expect(result.current.state).toMatchObject({
      code: "request_failed",
      message: "The request failed.",
    });
  });

  it("stays loading and sends nothing when disabled", () => {
    const { result } = renderHook(() => useCapabilities(false));
    expect(result.current.state).toEqual({ status: "loading" });
    expect(request).not.toHaveBeenCalled();
  });
});
