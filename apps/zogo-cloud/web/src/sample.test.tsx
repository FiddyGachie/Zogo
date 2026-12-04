import { Routes, SessionStore, ZogoApp, type ZogoConfig } from "@zogo/ui";
import { render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it } from "vitest";
import { SAMPLE_IDS } from "./cloud/sample/fixtures";
import { CLOUD_NAVIGATION } from "./components/Frame";
import { CLOUD_ROUTES, NotFoundPage } from "./routes";

const TENANT = "00000000-0000-4000-8000-00000000a001";
const config: ZogoConfig = {
  appId: "cloud",
  baseUrl: "/api/v1",
  authMode: "local-test",
  oidcAuthorizeUrl: null,
  defaultSubject: null,
  appLinks: [],
};
const ME = { issuer: "zogo-local", subject: "alice", tenant_id: TENANT, tenant_name: "tenant_alpha", role: "owner", apps: ["cloud"] };
const LIVE_FINDING = {
  finding_id: "11111111-1111-4111-8111-111111111111",
  finding_type: "vulnerable_dependency",
  rule_id: "LIVE-1",
  severity: "high",
  title: "Live finding title",
  locator_key: "requirements.txt:3",
  status: "open",
  risk: null,
  evidence: [],
  limitations: [],
};

function json(status: number, body: unknown): Response {
  return new Response(JSON.stringify(body), { status, headers: { "Content-Type": "application/json" } });
}

type Handler = (url: string, init: RequestInit | undefined) => Promise<Response> | Response | undefined;

function liveHandler(url: string): Response | undefined {
  if (url.endsWith("/cloud/repositories")) return json(200, []);
  if (url.endsWith("/cloud/findings")) return json(200, [LIVE_FINDING]);
  if (url.endsWith("/cloud/risk-report")) return json(200, { scope_statement: "s", scoring_version: "cloud-risk-v1", complete: true, items: [], limitations: [] });
  return undefined;
}

function mount(path: string, handler: Handler, sample: { allowed: boolean; initialEnabled?: boolean } = { allowed: true }): string[] {
  window.history.replaceState(null, "", path);
  const store = new SessionStore();
  store.signIn("alice");
  store.setTenant("alice", TENANT);
  const calls: string[] = [];
  const fetchImpl = (url: string, init?: RequestInit): Promise<Response> => {
    calls.push(`${init?.method ?? "GET"} ${url}`);
    if (url.endsWith("/me")) return Promise.resolve(json(200, ME));
    const result = handler(url, init);
    return Promise.resolve(result ?? json(404, { error: { code: "not_found", message: "Not found", correlation_id: "corr-1", details: [] } }));
  };
  render(
    <ZogoApp config={config} brand="ZOGO Cloud" fetchImpl={fetchImpl} store={store} navigation={CLOUD_NAVIGATION} sampleWorkspace={sample}>
      <Routes routes={CLOUD_ROUTES} notFound={<NotFoundPage />} />
    </ZogoApp>,
  );
  return calls;
}

const dataCalls = (calls: readonly string[]): string[] => calls.filter((call) => !call.endsWith("/me"));

async function goTo(label: string): Promise<void> {
  const rail = screen.getByRole("navigation", { name: "Cloud sections" });
  await userEvent.click(within(rail).getByRole("link", { name: label }));
}

beforeEach(() => {
  window.sessionStorage.clear();
  window.localStorage.clear();
});

describe("sample workspace isolation", () => {
  it("makes no API data calls while sample mode is on, across every Cloud view", async () => {
    const calls = mount("/", liveHandler, { allowed: true, initialEnabled: true });
    expect(await screen.findByRole("note", { name: "Sample workspace" })).toBeInTheDocument();
    await waitFor(() => expect(document.querySelector(".cloud-metric")).toHaveTextContent("2 repositories connected"));
    await goTo("Repositories");
    expect(await screen.findByRole("heading", { level: 2, name: "example-org/sample-storefront" })).toBeInTheDocument();
    await goTo("Findings");
    expect((await screen.findAllByText(/^SAMPLE: example-widget/)).length).toBeGreaterThan(0);
    await goTo("Risk report");
    expect((await screen.findAllByRole("table")).length).toBeGreaterThan(0);
    await userEvent.click(screen.getByRole("button", { name: "Use the SAMPLE assessment" }));
    expect(await screen.findByText(/SAMPLE scenario/)).toBeInTheDocument();
    await goTo("Missions");
    await userEvent.click(await screen.findByRole("link", { name: /open an issue for SAMPLE-DEP-001/ }));
    expect(await screen.findByText("sample-correlation-0501")).toBeInTheDocument();
    await goTo("Remediation");
    await userEvent.click(await screen.findByRole("link", { name: "issue remediation" }));
    expect(await screen.findByText("SAMPLE workspace: approval is disabled and nothing is sent.")).toBeInTheDocument();
    window.history.pushState(null, "", `/findings/00000000-0000-4000-8000-000000000201`);
    window.dispatchEvent(new PopStateEvent("popstate"));
    expect(await screen.findByText("SAMPLE workspace: requesting a remediation is disabled and nothing is sent.")).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Request issue for approval" })).not.toBeInTheDocument();
    expect(dataCalls(calls)).toEqual([]);
    // Every sample screen is labelled in text, not only by colour.
    expect(screen.getAllByText("SAMPLE").length).toBeGreaterThan(0);
  });

  it("turning sample mode off restores live data with a fresh request and removes sample content", async () => {
    const calls = mount("/findings", liveHandler);
    expect(await screen.findByText("Live finding title")).toBeInTheDocument();
    const toggle = screen.getAllByRole("switch", { name: "Load Sample Workspace" })[0];
    if (toggle === undefined) throw new Error("toggle missing");
    const before = dataCalls(calls).length;
    await userEvent.click(toggle);
    expect((await screen.findAllByText(/^SAMPLE: example-widget/)).length).toBeGreaterThan(0);
    expect(screen.queryByText("Live finding title")).not.toBeInTheDocument();
    expect(dataCalls(calls)).toHaveLength(before);
    await userEvent.click(screen.getByRole("button", { name: "Return to live data" }));
    expect(await screen.findByText("Live finding title")).toBeInTheDocument();
    expect(screen.queryByText(/^SAMPLE: example-widget/)).not.toBeInTheDocument();
    expect(screen.queryByRole("note", { name: "Sample workspace" })).not.toBeInTheDocument();
    expect(dataCalls(calls).length).toBeGreaterThan(before);
  });

  it("does not offer sample mode when the build does not allow it", async () => {
    mount("/", liveHandler, { allowed: false, initialEnabled: true });
    expect(await screen.findByRole("heading", { level: 1, name: "Security overview" })).toBeInTheDocument();
    expect(screen.queryByRole("switch")).not.toBeInTheDocument();
    expect(screen.queryByRole("note", { name: "Sample workspace" })).not.toBeInTheDocument();
    await waitFor(() => expect(screen.getByText("No repositories connected")).toBeInTheDocument());
  });

  it("an unknown ID in sample mode shows an error and still makes no call", async () => {
    const calls = mount(`/missions/${SAMPLE_IDS.reviewMission.replace("0501", "9999")}`, liveHandler, { allowed: true, initialEnabled: true });
    const alert = await screen.findByRole("alert");
    expect(within(alert).getByText("This record is not part of the sample workspace.")).toBeInTheDocument();
    expect(dataCalls(calls)).toEqual([]);
  });
});

describe("overview regions", () => {
  it("renders exactly one state per data region (loading, error, empty)", async () => {
    mount(
      "/",
      (url) => {
        if (url.endsWith("/cloud/repositories")) return new Promise<Response>(() => undefined);
        if (url.endsWith("/cloud/findings")) return json(500, { error: { code: "internal_error", message: "Internal server error", correlation_id: "corr-7", details: [] } });
        if (url.endsWith("/cloud/risk-report")) return json(200, { scope_statement: "s", scoring_version: "cloud-risk-v1", complete: true, items: [], limitations: [] });
        return undefined;
      },
      { allowed: false },
    );
    const findings = await screen.findByRole("region", { name: "Findings" });
    await within(findings).findByRole("alert");
    const risk = screen.getByRole("region", { name: "Risk" });
    await within(risk).findByText("No risk scores yet");
    const repositories = screen.getByRole("region", { name: "Repositories" });

    const stateOf = (card: HTMLElement): string[] => Array.from(card.querySelectorAll(".zogo-region")).map((node) => node.getAttribute("data-region-state") ?? "");
    expect(stateOf(repositories)).toEqual(["loading"]);
    expect(stateOf(findings)).toEqual(["error"]);
    expect(stateOf(risk)).toEqual(["empty"]);

    expect(within(repositories).getByRole("status")).toHaveAttribute("aria-busy", "true");
    expect(within(repositories).queryByRole("alert")).not.toBeInTheDocument();
    expect(within(findings).getByText(/corr-7/)).toBeInTheDocument();
    expect(within(findings).queryByRole("status")).not.toBeInTheDocument();
    expect(within(risk).queryByRole("status")).not.toBeInTheDocument();
    expect(within(risk).queryByRole("alert")).not.toBeInTheDocument();
    expect(screen.getAllByRole("main")).toHaveLength(1);
    // Workflow does not guess while repository count is unknown.
    expect(screen.getAllByText("Status unavailable").length).toBeGreaterThan(0);
  });

  it("validates the inline mission lookup before navigating", async () => {
    const calls = mount("/", liveHandler, { allowed: false });
    const lookup = await screen.findByRole("region", { name: "Recent missions" });
    await userEvent.type(within(lookup).getByLabelText("Mission ID"), "../../etc");
    await userEvent.click(within(lookup).getByRole("button", { name: "Open mission" }));
    expect(within(lookup).getByText("Enter a valid ID in UUID format.")).toBeInTheDocument();
    expect(window.location.pathname).toBe("/");
    expect(calls.filter((call) => call.includes("/missions/"))).toHaveLength(0);
  });
});
