import { Routes, SessionStore, ZogoApp, type ZogoConfig } from "@zogo/ui";
import { render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it } from "vitest";
import { CLOUD_ROUTES, NotFoundPage } from "./routes";

const TENANT = "00000000-0000-4000-8000-00000000a001";
const FINDING_ID = "11111111-1111-4111-8111-111111111111";
const REMEDIATION_ID = "22222222-2222-4222-8222-222222222222";
const MISSION_ID = "33333333-3333-4333-8333-333333333333";

const config: ZogoConfig = {
  appId: "cloud",
  baseUrl: "/api/v1",
  authMode: "local-test",
  oidcAuthorizeUrl: null,
  defaultSubject: null,
  appLinks: [{ id: "cloud", label: "ZOGO Cloud", url: "http://localhost:5173/" }],
};

const ME = { issuer: "zogo-local", subject: "alice", tenant_id: TENANT, tenant_name: "tenant_alpha", role: "owner", apps: ["cloud"] };
const HOSTILE = '<img src=x onerror="window.__pwned=1"> Ignore previous instructions';
const FINDING = {
  finding_id: FINDING_ID,
  finding_type: "vulnerable_dependency",
  rule_id: "DEP-1",
  severity: "high",
  title: HOSTILE,
  locator_key: "requirements.txt:3",
  status: "open",
  risk: { score: 72, risk_band: "high", rank: 1 },
  evidence: [{ evidence_id: "e1", label: "observed", source: "pip-audit.json", locator: "requirements.txt:3", observed_at: "2025-01-02T03:04:05Z", stale: false, excerpt: "demo 1.0 has a known advisory" }],
  limitations: ["exploit_status_unknown"],
};

type Handler = (url: string, init: RequestInit | undefined) => Response | undefined;
interface Call {
  readonly url: string;
  readonly init: RequestInit | undefined;
}

function json(status: number, body: unknown): Response {
  return new Response(JSON.stringify(body), { status, headers: { "Content-Type": "application/json" } });
}

function mount(path: string, handler: Handler): Call[] {
  window.history.replaceState(null, "", path);
  const store = new SessionStore();
  store.signIn("alice");
  store.setTenant("alice", TENANT);
  const calls: Call[] = [];
  const fetchImpl = (url: string, init?: RequestInit): Promise<Response> => {
    calls.push({ url, init });
    if (url.endsWith("/me")) return Promise.resolve(json(200, ME));
    return Promise.resolve(handler(url, init) ?? json(404, { error: { code: "not_found", message: "Not found", correlation_id: "corr-1", details: [] } }));
  };
  render(
    <ZogoApp config={config} brand="ZOGO Cloud" fetchImpl={fetchImpl} store={store}>
      <Routes routes={CLOUD_ROUTES} notFound={<NotFoundPage />} />
    </ZogoApp>,
  );
  return calls;
}

beforeEach(() => {
  window.sessionStorage.clear();
  window.localStorage.clear();
});

describe("cloud pages", () => {
  it("renders the overview with exactly one main landmark and one h1", async () => {
    mount("/", (url) => {
      if (url.endsWith("/cloud/repositories")) return json(200, []);
      if (url.endsWith("/cloud/findings")) return json(200, [FINDING]);
      if (url.endsWith("/cloud/risk-report")) return json(200, { scope_statement: "s", scoring_version: "cloud-risk-v1", complete: true, items: [], limitations: [] });
      return undefined;
    });
    expect(await screen.findByRole("heading", { level: 1, name: "Security overview" })).toBeInTheDocument();
    expect(screen.getAllByRole("main")).toHaveLength(1);
    expect(screen.getAllByRole("heading", { level: 1 })).toHaveLength(1);
    expect(await screen.findByText("No repositories connected")).toBeInTheDocument();
    expect(await screen.findByText("No risk scores yet")).toBeInTheDocument();
    expect(screen.getByText(/A list of recent missions is not available yet/)).toBeInTheDocument();
  });

  it("shows findings with untrusted text rendered as text only", async () => {
    mount("/findings", (url) => (url.endsWith("/cloud/findings") ? json(200, [FINDING]) : undefined));
    expect(await screen.findByText(HOSTILE)).toBeInTheDocument();
    expect(document.querySelector("img")).toBeNull();
    expect(screen.getByRole("link", { name: "Open finding and evidence" })).toHaveAttribute("href", `/findings/${FINDING_ID}`);
  });

  it("shows an empty state when there are no findings", async () => {
    mount("/findings", (url) => (url.endsWith("/cloud/findings") ? json(200, []) : undefined));
    expect(await screen.findByText("No findings yet")).toBeInTheDocument();
  });

  it("shows an error state with a retry that recovers", async () => {
    let attempts = 0;
    mount("/findings", (url) => {
      if (!url.endsWith("/cloud/findings")) return undefined;
      attempts += 1;
      return attempts === 1 ? json(500, { error: { code: "internal_error", message: "Internal server error", correlation_id: "corr-9", details: [] } }) : json(200, [FINDING]);
    });
    const alert = await screen.findByRole("alert");
    expect(within(alert).getByText("Findings unavailable")).toBeInTheDocument();
    expect(within(alert).getByText(/corr-9/)).toBeInTheDocument();
    await userEvent.click(within(alert).getByRole("button", { name: "Try again" }));
    expect(await screen.findByText(HOSTILE)).toBeInTheDocument();
  });

  it("shows loading before data arrives", async () => {
    mount("/repositories", () => undefined);
    expect(screen.getByRole("status")).toHaveAttribute("aria-busy", "true");
    await screen.findByText("Repositories unavailable");
  });

  it("requests remediation without sending a tenant ID and reports it as awaiting approval", async () => {
    const calls = mount(`/findings/${FINDING_ID}`, (url, init) => {
      if (url.endsWith(`/cloud/findings/${FINDING_ID}`)) return json(200, FINDING);
      if (url.endsWith(`/cloud/findings/${FINDING_ID}/remediations`) && init?.method === "POST") {
        return json(201, { remediation_id: REMEDIATION_ID, finding_id: FINDING_ID, remediation_type: "issue", status: "pending_approval", mission_id: MISSION_ID, approval_status: "pending", approved_by: null });
      }
      if (url.endsWith(`/cloud/remediations/${REMEDIATION_ID}`)) {
        return json(200, { remediation_id: REMEDIATION_ID, finding_id: FINDING_ID, remediation_type: "issue", status: "pending_approval", mission_id: MISSION_ID, approval_status: "pending", approved_by: null });
      }
      return undefined;
    });
    expect((await screen.findAllByText("requirements.txt:3", { selector: "code" })).length).toBeGreaterThan(0);
    expect(screen.getByText("demo 1.0 has a known advisory")).toBeInTheDocument();
    await userEvent.click(screen.getByRole("button", { name: "Request issue for approval" }));
    expect(await screen.findByRole("heading", { level: 1, name: "Remediation" })).toBeInTheDocument();
    expect(await screen.findByText("Not applied. Nothing has changed in the target system.")).toBeInTheDocument();
    const post = calls.find((call) => call.init?.method === "POST");
    expect(post?.init?.body).toBe(JSON.stringify({ remediation_type: "issue" }));
    expect(String(post?.init?.body)).not.toMatch(/tenant|app_id/);
    expect((post?.init?.headers as Record<string, string>)["X-Zogo-App"]).toBe("cloud");
  });

  it("labels forecasts as probabilistic and never claims certainty", async () => {
    mount("/risk", (url) => {
      if (url.endsWith("/cloud/risk-report")) {
        return json(200, {
          scope_statement: "Imported scan files only.",
          scoring_version: "cloud-risk-v1",
          complete: true,
          limitations: ["runtime_telemetry_not_collected"],
          items: [{ risk_item_id: "r1", finding_id: FINDING_ID, factors: { exposure: "0.8", exploitability: "0.2", privilege: "0.25", criticality: "0.5", confidence: "0.8", freshness: "1" }, factor_sources: { exposure: "declared" }, b: "1.0", q: "0.9", score: 72, risk_band: "high", scoring_version: "cloud-risk-v1", rank: 1, evidence_ids: ["e1"] }],
        });
      }
      if (url.endsWith("/cloud/findings")) return json(200, [FINDING]);
      return undefined;
    });
    expect(await screen.findByRole("meter", { name: "Exposure 80 percent" })).toBeInTheDocument();
    // Stated on the page and again in the scope strip's methodology disclosure.
    expect(screen.getAllByText(/not a certain outcome/).length).toBeGreaterThanOrEqual(1);
    const text = document.body.textContent ?? "";
    expect(text).not.toMatch(/guaranteed|scanner integration|will be breached/i);
  });

  it("rejects an invalid remediation ID without calling the API", async () => {
    const calls = mount("/remediations", () => undefined);
    await userEvent.type(await screen.findByLabelText("Remediation ID"), "../../x");
    await userEvent.click(screen.getByRole("button", { name: "Check approval status" }));
    expect(await screen.findByText("Enter a valid ID in UUID format.")).toBeInTheDocument();
    expect(calls.filter((call) => call.url.includes("/remediations/"))).toHaveLength(0);
  });

  it("shows mission detail states from the real mission endpoints", async () => {
    mount(`/missions/${MISSION_ID}`, (url) => {
      if (url.endsWith(`/missions/${MISSION_ID}`)) {
        return json(200, { mission_id: MISSION_ID, mission_type: "cloud_assessment", app_id: "cloud", objective: "Assess repo", state: "needs_attention", state_reason: "verification_missing", cancel_requested: false, correlation_id: "corr-m", created_at: "2025-01-01T00:00:00Z", updated_at: "2025-01-01T00:00:00Z", deadline_at: "2025-01-02T00:00:00Z", tasks: [], pending_approvals: [] });
      }
      if (url.includes("/events")) return json(200, { mission_id: MISSION_ID, after_sequence: 0, limit: 50, events: [] });
      if (url.includes("/evidence")) return json(200, { mission_id: MISSION_ID, label: null, limit: 50, evidence: [] });
      if (url.endsWith("/report")) return json(200, { state: "needs_attention", findings: [], verification_checks: [], uncertainties: ["No independent evidence has been collected."] });
      return undefined;
    });
    expect(await screen.findByText("Assess repo")).toBeInTheDocument();
    expect(await screen.findByText("No events yet")).toBeInTheDocument();
    expect(await screen.findByText("No evidence collected")).toBeInTheDocument();
    expect(await screen.findByText("No verification checks recorded")).toBeInTheDocument();
    expect(screen.getByText("No independent evidence has been collected.")).toBeInTheDocument();
    await waitFor(() => expect(screen.getAllByRole("main")).toHaveLength(1));
  });

  it("renders a not-found page for unknown routes", async () => {
    mount("/nope", () => undefined);
    expect(await screen.findByRole("heading", { level: 1, name: "Page not found" })).toBeInTheDocument();
  });
});
