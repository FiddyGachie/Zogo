import { render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { SessionStore, ZogoApp, type ZogoConfig } from "@zogo/ui";
import { describe, expect, it, vi } from "vitest";
import { HomeRoutes } from "./App";
import { HOME_NAVIGATION } from "./navigation";
import { parseHouseholds, parseSensorStatus } from "./model";
import { DISCLAIMER_TEXT, Footer, SIMULATION_BANNER_TEXT, SimulatedRecord } from "./simulation";

const config: ZogoConfig = {
  appId: "home",
  baseUrl: "/api/v1",
  authMode: "local-test",
  oidcAuthorizeUrl: null,
  defaultSubject: null,
  appLinks: [],
};

const HID = "11111111-1111-4111-8111-111111111111";
const IID = "22222222-2222-4222-8222-222222222222";
const SID = "33333333-3333-4333-8333-333333333333";
const HOSTILE = "<img src=x onerror=alert(1)><script>alert(2)</script>";

type Handler = (url: string, init?: RequestInit) => { status?: number; body: unknown };

function me(role: string): { body: unknown } {
  return { body: { issuer: "https://i", subject: "alice", tenant_id: "t1", tenant_name: "Acme", role, apps: ["home"] } };
}

function envelope(status: number): { status: number; body: unknown } {
  return { status, body: { error: { code: "boom", message: "Server broke", correlation_id: "corr-1", details: [] } } };
}

function renderAt(path: string, handler: Handler, role = "admin", gate?: Promise<void>): ReturnType<typeof vi.fn> {
  window.history.pushState(null, "", path);
  const store = new SessionStore();
  store.signIn("alice");
  const fetchImpl = vi.fn(async (url: string, init?: RequestInit) => {
    if (gate !== undefined && !url.endsWith("/me")) await gate;
    const result = url.endsWith("/me") ? me(role) : handler(url, init);
    return new Response(JSON.stringify(result.body), {
      status: (result as { status?: number }).status ?? 200,
      headers: { "Content-Type": "application/json" },
    });
  });
  render(
    <ZogoApp config={config} brand="ZOGO Home" navigation={HOME_NAVIGATION} footer={<Footer />} store={store} fetchImpl={fetchImpl}>
      <HomeRoutes />
    </ZogoApp>,
  );
  return fetchImpl;
}

const household = { household_id: HID, name: HOSTILE, timezone: "UTC", region_code: "GB", simulation_mode: true, status: "active" };

const sensor = {
  sensor_id: SID,
  zone_id: "basement",
  sensor_type: "water_leak",
  last_seen_at: "2025-01-01T00:00:00+00:00",
  age_seconds: 20,
  max_age_seconds: 120,
  freshness_state: "fresh",
  last_value: "1.0000",
  unit: "bool",
  last_quality: "good",
  confidence: "0.90",
  source: "simulator",
  simulated: true,
};

const incident = {
  incident_id: IID,
  household_id: HID,
  zone_id: "basement",
  hazard_type: "water_leak",
  severity: "high",
  status: "open",
  assessment_basis: "deterministic",
  ambiguity_codes: [],
  opened_at: "2025-01-01T00:01:00+00:00",
  simulated: true,
};

function homeApi(overrides: Record<string, ReturnType<Handler>> = {}): Handler {
  return (url) => {
    for (const [suffix, result] of Object.entries(overrides)) if (url.endsWith(suffix)) return result;
    if (url.endsWith("/home/households")) return { body: { households: [household] } };
    if (url.endsWith("/sensor-status")) return { body: { sensors: [sensor], as_of: "2025-01-01T00:00:20+00:00", simulated: true } };
    if (url.endsWith("/incidents")) return { body: { incidents: [incident], simulated: true } };
    if (url.endsWith("/report")) {
      return {
        body: { incident_id: IID, as_of: "2025-01-01T00:02:00+00:00", complete: false, simulated: true, readback_disclosure: "A simulated readback verifies only simulated world state.", catalog_version: "home-rules-v1" },
      };
    }
    if (url.includes("/home/incidents/")) {
      return {
        body: {
          ...incident,
          signals: [{ rule_id: "water_leak_trigger", role: "trigger", sensor_id: SID, value: "1.0000", unit: "bool", observed_at: "2025-01-01T00:00:50+00:00", checksum: "abc", freshness_state: "fresh", source: "simulator", simulated: true }],
          limitations: [{ code: "simulated_data", text: "All data is simulated." }],
          assumptions: ["Sensors are calibrated."],
          recommended_actions: [{ action_id: "check_valve", text: "Check the shutoff valve." }],
          containment: { status: "none", simulated: true },
          timeline: [{ at: "2025-01-01T00:01:00+00:00", type: "incident_opened", summary: "Incident opened.", simulated: true, link_id: IID }],
          as_of: "2025-01-01T00:02:00+00:00",
        },
      };
    }
    return { status: 404, body: { error: { code: "not_found", message: "Not found", correlation_id: "c", details: [] } } };
  };
}

describe("shell and honesty rules", () => {
  it("puts the SIMULATED banner first in the only main, and the disclaimer in the footer", async () => {
    renderAt("/", homeApi());
    await screen.findByRole("heading", { level: 1, name: "ZOGO Home" });
    const mains = screen.getAllByRole("main");
    expect(mains).toHaveLength(1);
    const first = mains[0]?.firstElementChild;
    expect(first).toHaveAttribute("class", "home-page");
    expect(first?.firstElementChild).toHaveAttribute("data-testid", "simulation-banner");
    expect(within(first?.firstElementChild as HTMLElement).getByText(SIMULATION_BANNER_TEXT)).toBeInTheDocument();
    const footer = screen.getByRole("contentinfo");
    expect(footer).toHaveTextContent(DISCLAIMER_TEXT);
    expect(footer).toHaveTextContent("never physically protect a real household");
  });

  it("shows the banner on a not-found page too", async () => {
    renderAt("/nope", homeApi());
    await screen.findByRole("heading", { name: "Page not found" });
    expect(screen.getByTestId("simulation-banner")).toBeInTheDocument();
  });

  it("rejects a record without the simulated flag and renders nothing else", () => {
    render(
      <SimulatedRecord simulated={undefined as unknown as boolean}>
        <p>secret reading</p>
      </SimulatedRecord>,
    );
    expect(screen.getByRole("alert")).toHaveTextContent("Record rejected: missing simulation flag");
    expect(screen.queryByText("secret reading")).not.toBeInTheDocument();
  });

  it("parses a missing simulated flag as false so the record is rejected", () => {
    const parsed = parseSensorStatus({ as_of: "x", sensors: [{ ...sensor, simulated: undefined }] });
    expect(parsed.sensors[0]?.simulated).toBe(false);
  });

  it("rejects malformed household payloads", () => {
    expect(() => parseHouseholds({ households: [{ name: 1 }] })).toThrow();
  });
});

describe("overview states", () => {
  it("shows loading, then households with hostile text escaped", async () => {
    let release: () => void = () => undefined;
    const gate = new Promise<void>((resolve) => {
      release = resolve;
    });
    renderAt("/", homeApi(), "admin", gate);
    expect(await screen.findByText("Loading households")).toBeInTheDocument();
    release();
    const link = await screen.findByRole("link", { name: `Open ${HOSTILE}` });
    expect(link).toBeInTheDocument();
    expect(document.querySelector("img")).toBeNull();
    expect(document.querySelector("script")).toBeNull();
    expect(screen.getAllByText("SIMULATED").length).toBeGreaterThan(0);
  });

  it("shows an empty state when there are no households", async () => {
    renderAt("/", homeApi({ "/home/households": { body: { households: [] } } }));
    expect(await screen.findByRole("heading", { name: "No households yet" })).toBeInTheDocument();
  });

  it("shows an error with a retry that refetches", async () => {
    let fail = true;
    const handler: Handler = (url, init) => (url.endsWith("/home/households") && fail ? envelope(500) : homeApi()(url, init));
    renderAt("/", handler);
    expect(await screen.findByRole("alert")).toHaveTextContent("Server broke");
    expect(screen.getByText(/Correlation ID: corr-1/)).toBeInTheDocument();
    fail = false;
    await userEvent.click(screen.getByRole("button", { name: "Try again" }));
    expect(await screen.findByRole("link", { name: `Open ${HOSTILE}` })).toBeInTheDocument();
  });
});

describe("household page", () => {
  it("shows sensors with freshness, last seen, confidence and source, plus honest empty states", async () => {
    renderAt(`/households/${HID}`, homeApi());
    const sensorHeading = await screen.findByRole("heading", { level: 3, name: "water leak" });
    const card = sensorHeading.closest("article") as HTMLElement;
    expect(within(card).getByText("fresh")).toBeInTheDocument();
    expect(within(card).getByText(/20 s ago/)).toBeInTheDocument();
    expect(within(card).getByText(/90%/)).toBeInTheDocument();
    expect(within(card).getByText("simulator")).toBeInTheDocument();
    expect(within(card).getByText("SIMULATED")).toBeInTheDocument();
    expect(screen.getByRole("heading", { name: "Device list not available yet" })).toBeInTheDocument();
    expect(await screen.findByRole("link", { name: "Open incident" })).toHaveAttribute("href", `/incidents/${IID}`);
  });

  it("shows empty states for sensors and incidents", async () => {
    renderAt(
      `/households/${HID}`,
      homeApi({
        "/sensor-status": { body: { sensors: [], as_of: "2025-01-01T00:00:00+00:00", simulated: true } },
        "/incidents": { body: { incidents: [], simulated: true } },
      }),
    );
    expect(await screen.findByRole("heading", { name: "No sensors registered" })).toBeInTheDocument();
    expect(await screen.findByRole("heading", { name: "No incidents" })).toBeInTheDocument();
  });

  it("rejects a sensor record whose simulated flag is false", async () => {
    renderAt(
      `/households/${HID}`,
      homeApi({ "/sensor-status": { body: { sensors: [{ ...sensor, simulated: false }], as_of: "2025-01-01T00:00:00+00:00", simulated: true } } }),
    );
    expect(await screen.findByText("Record rejected: missing simulation flag")).toBeInTheDocument();
  });

  it("shows an error state when sensors fail", async () => {
    renderAt(`/households/${HID}`, homeApi({ "/sensor-status": envelope(503) }));
    expect(await screen.findByRole("heading", { name: "Could not load sensors" })).toBeInTheDocument();
  });

  it("shows simulator start controls to an admin and hides them from a member", async () => {
    renderAt(`/households/${HID}`, homeApi(), "admin");
    expect(await screen.findByRole("button", { name: "Start simulation" })).toBeInTheDocument();
  });

  it("members can not start a simulation", async () => {
    renderAt(`/households/${HID}`, homeApi(), "member");
    expect(await screen.findByText("Only an administrator or owner can start a simulation.")).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Start simulation" })).not.toBeInTheDocument();
  });

  it("hides the controls from a role that is not a member", async () => {
    renderAt(`/households/${HID}`, homeApi(), "viewer");
    expect(await screen.findByRole("heading", { name: "Simulator controls hidden" })).toBeInTheDocument();
  });

  it("starts a simulation with a server-derived tenant and labels it simulated", async () => {
    const base = homeApi();
    const fetchImpl = renderAt(
      `/households/${HID}`,
      (url, init) =>
        init?.method === "POST" && url.endsWith("/simulations")
          ? { status: 201, body: { simulation_id: "44444444-4444-4444-8444-444444444444", household_id: HID, scenario_id: "water_leak_basement_v1", failure_mode: "none", status: "running", simulated: true, virtual_now: "2025-01-01T00:00:00Z" } }
          : base(url, init),
    );
    await userEvent.click(await screen.findByRole("button", { name: "Start simulation" }));
    expect(await screen.findByText(/water leak basement v1.*running/)).toBeInTheDocument();
    const post = fetchImpl.mock.calls.find((call) => (call[1] as RequestInit | undefined)?.method === "POST");
    const body = JSON.parse(String((post?.[1] as RequestInit).body)) as Record<string, unknown>;
    expect(body).not.toHaveProperty("tenant_id");
    expect(body).not.toHaveProperty("app_id");
    await waitFor(() => expect(screen.getByRole("button", { name: "Advance 30 s" })).toBeInTheDocument());
  });
});

describe("incident page", () => {
  it("shows signals, timeline, containment and an incomplete verification, never a success claim", async () => {
    renderAt(`/incidents/${IID}`, homeApi());
    expect(await screen.findByRole("heading", { name: "Containment and approval" })).toBeInTheDocument();
    expect(await screen.findByText("Report incomplete")).toBeInTheDocument();
    expect(screen.getByText(/Containment status:/)).toHaveTextContent("none");
    expect(screen.getByText(/not configured yet/)).toBeInTheDocument();
    expect(screen.getByText("Check the shutoff valve.")).toBeInTheDocument();
    expect(screen.getByText(/Incident opened\./)).toBeInTheDocument();
    expect(screen.queryByText(/verified/i)).not.toBeInTheDocument();
    expect(screen.getByTestId("simulation-banner")).toBeInTheDocument();
  });

  it("shows an error state when the incident is missing", async () => {
    renderAt(`/incidents/${IID}`, homeApi({ [`/home/incidents/${IID}`]: { status: 404, body: { error: { code: "not_found", message: "Not found", correlation_id: "c", details: [] } } } }));
    expect(await screen.findByRole("alert")).toHaveTextContent("Not found");
  });
});

describe("shell navigation and region states", () => {
  it("renders section navigation with aria-current on the current route and the scope strip with both notices", async () => {
    renderAt("/", homeApi());
    await screen.findByRole("heading", { level: 1, name: "ZOGO Home" });
    const navs = screen.getAllByRole("navigation", { name: "Home sections" });
    expect(navs.length).toBeGreaterThan(0);
    const current = within(navs[0] as HTMLElement).getByRole("link", { name: /Households/ });
    expect(current).toHaveAttribute("aria-current", "page");
    const strip = screen.getByRole("region", { name: "Simulation scope" });
    expect(strip).toHaveTextContent(SIMULATION_BANNER_TEXT);
    expect(strip).toHaveTextContent(DISCLAIMER_TEXT);
    expect(screen.getAllByRole("main")).toHaveLength(1);
  });

  it("shows exactly one state per region", async () => {
    renderAt("/", homeApi({ "/home/households": { body: { households: [] } } }));
    await screen.findByRole("heading", { name: "No households yet" });
    const regions = document.querySelectorAll("[data-region-state]");
    expect(regions).toHaveLength(1);
    expect(regions[0]).toHaveAttribute("data-region-state", "empty");
    expect(screen.queryByRole("status")).not.toBeInTheDocument();
    expect(screen.queryByRole("alert")).not.toBeInTheDocument();
  });
});