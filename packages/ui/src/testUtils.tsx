import { QueryClient } from "@tanstack/react-query";
import { vi } from "vitest";
import type { FetchLike } from "./api";
import type { ZogoConfig } from "./frontendConfig";

export const ALPHA = "00000000-0000-4000-8000-00000000a001";
export const BETA = "00000000-0000-4000-8000-00000000b001";

export function config(overrides: Partial<ZogoConfig> = {}): ZogoConfig {
  return {
    appId: "cloud",
    baseUrl: "/api/v1",
    authMode: "local-test",
    oidcAuthorizeUrl: null,
    defaultSubject: null,
    appLinks: [
      { id: "cloud", label: "ZOGO Cloud", url: "http://localhost:5173/" },
      { id: "home", label: "ZOGO Home", url: "http://localhost:5174/" },
      { id: "status-desk", label: "ZOGO Status Desk", url: "http://localhost:5175/" },
    ],
    ...overrides,
  };
}

export function json(status: number, body: unknown): Response {
  return new Response(JSON.stringify(body), { status, headers: { "Content-Type": "application/json" } });
}

export function errorBody(code: string, message: string): unknown {
  return { error: { code, message, correlation_id: "corr-42", details: [] } };
}

export function me(subject: string, tenantId = ALPHA, tenantName = "tenant_alpha", role = "owner"): unknown {
  return { issuer: "zogo-local", subject, tenant_id: tenantId, tenant_name: tenantName, role, apps: ["cloud"] };
}

export interface RecordedCall {
  readonly url: string;
  readonly headers: Record<string, string>;
  readonly init: RequestInit;
}

export function recordingFetch(handler: (call: RecordedCall) => Response | Promise<Response>) {
  const calls: RecordedCall[] = [];
  const fn = vi.fn<FetchLike>((url, init) => {
    const call: RecordedCall = { url, headers: { ...((init?.headers ?? {}) as Record<string, string>) }, init: init ?? {} };
    calls.push(call);
    return Promise.resolve(handler(call));
  });
  return { fn, calls };
}

export function newClient(): QueryClient {
  return new QueryClient({ defaultOptions: { queries: { retry: false } } });
}

export function resetBrowser(path = "/"): void {
  window.sessionStorage.clear();
  window.localStorage.clear();
  window.history.replaceState(null, "", path);
}
