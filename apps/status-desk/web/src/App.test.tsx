import { ZogoApp, type ZogoConfig } from "@zogo/ui";
import { QueryClient } from "@tanstack/react-query";
import { render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { StatusDeskPages } from "./App";
import { STATUS_DESK_NAVIGATION } from "./navigation";

const TENANT = "00000000-0000-4000-8000-00000000a001";
const config: ZogoConfig = {
  appId: "status_desk",
  baseUrl: "/api/v1",
  authMode: "local-test",
  oidcAuthorizeUrl: null,
  defaultSubject: null,
  appLinks: [],
};

function json(status: number, body: unknown): Response {
  return new Response(JSON.stringify(body), { status, headers: { "Content-Type": "application/json" } });
}

type Handler = (url: string, init: RequestInit | undefined) => Response;

function renderApp(path: string, handler: Handler) {
  window.sessionStorage.clear();
  window.sessionStorage.setItem("zogo.session.subject", "alice");
  window.history.replaceState(null, "", path);
  const calls: { url: string; init: RequestInit | undefined }[] = [];
  const fetchImpl = vi.fn((url: string, init?: RequestInit) => {
    calls.push({ url, init });
    if (url.endsWith("/me")) {
      return Promise.resolve(
        json(200, { issuer: "zogo-local", subject: "alice", tenant_id: TENANT, tenant_name: "tenant_alpha", role: "owner", apps: ["status_desk"] }),
      );
    }
    return Promise.resolve(handler(url, init));
  });
  const queryClient = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  render(
    <ZogoApp config={config} brand="ZOGO Status Desk" navigation={STATUS_DESK_NAVIGATION} queryClient={queryClient} fetchImpl={fetchImpl}>
      <StatusDeskPages />
    </ZogoApp>,
  );
  return { calls };
}

beforeEach(() => {
  window.sessionStorage.clear();
});

describe("Status Desk", () => {
  it("shows components from the API inside a single main landmark, as text", async () => {
    const { calls } = renderApp("/", () =>
      json(200, { app_id: "status_desk", components: [{ component_id: "c1", name: "<b>API</b>", status: "operational" }] }),
    );
    expect(await screen.findByRole("heading", { level: 2, name: "<b>API</b>" })).toBeInTheDocument();
    expect(screen.getAllByRole("main")).toHaveLength(1);
    expect(document.querySelector("b")).toBeNull();
    const call = calls.find((entry) => entry.url.endsWith("/status-desk/components"));
    expect(call).toBeDefined();
    expect(JSON.stringify(call?.init?.headers)).not.toContain("tenant_id");
  });

  it("shows an error state with retry when components fail", async () => {
    renderApp("/", () => json(500, { error: { code: "internal", message: "Boom", correlation_id: "c-9", details: [] } }));
    expect(await screen.findByRole("alert")).toHaveTextContent("Boom");
    expect(screen.getByText(/Correlation ID: c-9/)).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Try again" })).toBeInTheDocument();
  });

  it("shows an empty state when there are no components", async () => {
    renderApp("/", () => json(200, { app_id: "status_desk", components: [] }));
    expect(await screen.findByRole("heading", { name: "No components" })).toBeInTheDocument();
  });

  it("notices page states that listing is unavailable and validates before sending", async () => {
    const { calls } = renderApp("/notices", () => json(500, {}));
    expect(await screen.findByRole("heading", { name: "Notice list unavailable" })).toBeInTheDocument();
    await userEvent.click(screen.getByRole("button", { name: "Request publication" }));
    expect(await screen.findByText("Enter the notice text.")).toBeInTheDocument();
    expect(calls.some((entry) => entry.url.endsWith("/missions"))).toBe(false);
  });

  it("creates a publish mission with an idempotency key and no client tenant or app in the body", async () => {
    const { calls } = renderApp("/notices", (url) =>
      url.endsWith("/missions")
        ? json(201, { mission_id: "0f8fad5b-d9cb-469f-a165-70867728950e", state: "queued" })
        : json(404, {}),
    );
    await userEvent.type(await screen.findByLabelText(/Notice text/), "Maintenance tonight");
    await userEvent.click(screen.getByRole("button", { name: "Request publication" }));
    await waitFor(() => expect(window.location.pathname).toBe("/missions/0f8fad5b-d9cb-469f-a165-70867728950e"));
    const create = calls.find((entry) => entry.url.endsWith("/missions") && entry.init?.method === "POST");
    const headers = create?.init?.headers as Record<string, string>;
    expect(headers["Idempotency-Key"]).toBeTruthy();
    expect(headers["X-Zogo-App"]).toBe("status_desk");
    const body = JSON.parse(String(create?.init?.body)) as Record<string, unknown>;
    expect(body).not.toHaveProperty("tenant_id");
    expect(body).not.toHaveProperty("app_id");
  });

  it("shows approval and unverified read-back for a mission awaiting approval", async () => {
    const id = "0f8fad5b-d9cb-469f-a165-70867728950e";
    renderApp(`/missions/${id}`, () =>
      json(200, {
        mission_id: id,
        mission_type: "status_desk_publish_notice",
        app_id: "status_desk",
        objective: "Publish",
        state: "awaiting_approval",
        state_reason: "",
        cancel_requested: false,
        correlation_id: "corr",
        created_at: "t",
        updated_at: "t",
        deadline_at: "t",
        tasks: [{ task_id: "1", name: "publish", status: "awaiting_approval", attempt_count: 0, depends_on: [], correlation_id: "c" }],
        pending_approvals: [{ approval_id: "ap1", action_summary: { op: "publish" }, expires_at: "later" }],
      }),
    );
    expect(await screen.findByRole("heading", { name: "Approval required" })).toBeInTheDocument();
    expect(screen.getByText(/Not verified/)).toBeInTheDocument();
    await userEvent.click(screen.getByRole("button", { name: "Approve" }));
    expect(await screen.findByText("Enter a rationale for your decision.")).toBeInTheDocument();
  });

  it("renders section navigation with aria-current on the current route", async () => {
    renderApp("/notices", () => json(500, {}));
    await screen.findByRole("heading", { level: 1, name: "Notices" });
    const navs = screen.getAllByRole("navigation", { name: "Status Desk sections" });
    const link = within(navs[0] as HTMLElement).getByRole("link", { name: /Notices/ });
    expect(link).toHaveAttribute("aria-current", "page");
    expect(within(navs[0] as HTMLElement).getByRole("link", { name: /Components/ })).not.toHaveAttribute("aria-current");
    expect(screen.getAllByRole("main")).toHaveLength(1);
  });

  it("shows exactly one state per data region", async () => {
    renderApp("/", () => json(200, { app_id: "status_desk", components: [] }));
    await screen.findByRole("heading", { name: "No components" });
    const regions = document.querySelectorAll("[data-region-state]");
    expect(regions).toHaveLength(1);
    expect(regions[0]).toHaveAttribute("data-region-state", "empty");
    expect(screen.queryByRole("alert")).not.toBeInTheDocument();
  });});
