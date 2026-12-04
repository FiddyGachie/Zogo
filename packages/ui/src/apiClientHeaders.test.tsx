import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it } from "vitest";
import { apiRequest, TENANT_HEADER } from "./api";
import { LocalTestAuthProvider } from "./auth";
import { assertAllowedExtraHeaders, useApiClient, type ApiClientRequestOptions } from "./auth/session";
import { ALPHA, config, json, me, newClient, recordingFetch, resetBrowser, type RecordedCall } from "./testUtils";
import { ZogoApp } from "./ZogoApp";

type Options = ApiClientRequestOptions<unknown>;

/** Renders a button that runs one request through `useApiClient` and records any thrown error. */
function mount(options: Options, errors: unknown[] = []) {
  window.sessionStorage.setItem("zogo.session.subject", "alice");
  window.sessionStorage.setItem("zogo.session.tenant.alice", ALPHA);
  const { fn, calls } = recordingFetch((call) => (call.url.endsWith("/me") ? json(200, me("alice")) : json(200, { ok: true })));
  function Send() {
    const api = useApiClient();
    return (
      <button
        type="button"
        onClick={() => {
          try {
            api.request("/cloud/things", options).catch((error: unknown) => errors.push(error));
          } catch (error) {
            errors.push(error);
          }
        }}
      >
        Send
      </button>
    );
  }
  render(
    <ZogoApp config={config()} brand="ZOGO Cloud" queryClient={newClient()} fetchImpl={fn}>
      <Send />
    </ZogoApp>,
  );
  return { calls, errors };
}

const thing = (calls: readonly RecordedCall[]): RecordedCall | undefined => calls.find((call) => call.url.endsWith("/cloud/things"));

beforeEach(() => {
  resetBrowser("/");
});

describe("useApiClient extra headers and raw body", () => {
  it("sends an Idempotency-Key next to the standard headers", async () => {
    const { calls } = mount({ method: "POST", body: { a: 1 }, headers: { "Idempotency-Key": "key-1" } });
    await userEvent.click(await screen.findByRole("button", { name: "Send" }));
    await waitFor(() => expect(thing(calls)).toBeDefined());
    const call = thing(calls);
    expect(call?.headers["Idempotency-Key"]).toBe("key-1");
    expect(call?.headers["X-Zogo-App"]).toBe("cloud");
    expect(call?.headers["X-Zogo-Tenant"]).toBe(ALPHA);
    expect(call?.headers["Authorization"]).toMatch(/^Bearer /);
    expect(call?.headers["Content-Type"]).toBe("application/json");
    expect(call?.init.body).toBe(JSON.stringify({ a: 1 }));
  });

  it("sends a raw body unchanged with its own Content-Type and no JSON encoding", async () => {
    const bytes = new TextEncoder().encode('{"runs":[]}').buffer as ArrayBuffer;
    const { calls } = mount({
      method: "POST",
      rawBody: { data: bytes, contentType: "application/octet-stream" },
      headers: { "Idempotency-Key": "k" },
    });
    await userEvent.click(await screen.findByRole("button", { name: "Send" }));
    await waitFor(() => expect(thing(calls)).toBeDefined());
    const call = thing(calls);
    expect(call?.headers["Content-Type"]).toBe("application/octet-stream");
    expect(call?.init.body).toBe(bytes);
    expect(call?.headers["X-Zogo-Tenant"]).toBe(ALPHA);
  });

  it.each(["Authorization", "authorization", "X-Zogo-App", "x-zogo-app", "X-Zogo-Tenant", "x-zogo-tenant", "X-Zogo-Other", "Content-Type"])(
    "refuses the reserved header %s and sends nothing",
    async (name) => {
      const errors: unknown[] = [];
      const { calls } = mount({ method: "POST", body: { a: 1 }, headers: { [name]: "attacker" } }, errors);
      await userEvent.click(await screen.findByRole("button", { name: "Send" }));
      await waitFor(() => expect(errors).toHaveLength(1));
      expect(errors[0]).toBeInstanceOf(TypeError);
      expect(thing(calls)).toBeUndefined();
    },
  );
});

describe("assertAllowedExtraHeaders", () => {
  it("accepts ordinary headers and undefined", () => {
    expect(() => assertAllowedExtraHeaders(undefined)).not.toThrow();
    expect(() => assertAllowedExtraHeaders({ "Idempotency-Key": "k", "X-Request-Note": "n" })).not.toThrow();
  });

  it("rejects reserved names regardless of case or padding", () => {
    expect(() => assertAllowedExtraHeaders({ " AUTHORIZATION ": "x" })).toThrow(TypeError);
    expect(() => assertAllowedExtraHeaders({ "X-ZOGO-Tenant": "x" })).toThrow(TypeError);
  });
});

describe("apiRequest", () => {
  it("applies Authorization and tenant after caller headers, and rejects body plus rawBody", async () => {
    const { fn, calls } = recordingFetch(() => json(200, {}));
    const auth = new LocalTestAuthProvider("alice");
    const base = { config: { baseUrl: "/api/v1", auth, fetchImpl: fn }, tenantId: ALPHA, path: "/x" };
    await apiRequest({ ...base, headers: { Authorization: "Bearer attacker" } });
    expect(calls[0]?.headers["Authorization"]).toBe("Bearer test:alice");
    expect(calls[0]?.headers[TENANT_HEADER]).toBe(ALPHA);
    await expect(
      apiRequest({ ...base, method: "POST", body: {}, rawBody: { data: new ArrayBuffer(1), contentType: "application/json" } }),
    ).rejects.toBeInstanceOf(TypeError);
    expect(calls).toHaveLength(1);
  });
});
