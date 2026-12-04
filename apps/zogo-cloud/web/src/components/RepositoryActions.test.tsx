import { Routes, SessionStore, ZogoApp, type ZogoConfig } from "@zogo/ui";
import { render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it } from "vitest";
import { SAMPLE_IDS } from "../cloud/sample/fixtures";
import { CLOUD_ROUTES, NotFoundPage } from "../routes";
import { CLOUD_NAVIGATION } from "./Frame";

const TENANT = "00000000-0000-4000-8000-00000000a001";
const REPO_ID = "22222222-2222-4222-8222-222222222222";
const IMPORT_A = "33333333-3333-4333-8333-333333333331";
const IMPORT_B = "33333333-3333-4333-8333-333333333332";
const FINDING = "55555555-5555-4555-8555-555555555555";
const ASSESSMENT = "44444444-4444-4444-8444-444444444444";
const config: ZogoConfig = { appId: "cloud", baseUrl: "/api/v1", authMode: "local-test", oidcAuthorizeUrl: null, defaultSubject: null, appLinks: [] };

const CAPABILITIES = {
  providers: [{ provider_id: "github", enabled: true, reason: null, instances: [] }],
  scan_formats: ["sarif", "pip_audit", "npm_audit"],
  max_scan_bytes: 1000,
  forecast_horizon_days_options: [7, 30, 90],
  remediation_types_by_provider: {},
};

const json = (status: number, body: unknown): Response => new Response(JSON.stringify(body), { status, headers: { "Content-Type": "application/json" } });
const errorBody = (code: string, message: string, details: unknown[] = []): unknown => ({ error: { code, message, correlation_id: "corr-7", details } });
const scanRow = (id: string, name: string): unknown => ({ import_id: id, repository_id: REPO_ID, format: "sarif", tool_name: name, tool_version: "1.0", generated_at: null, result_count: 2, checksum: "abc123" });

interface Call {
  readonly method: string;
  readonly url: string;
  readonly headers: Record<string, string>;
  readonly body: string | undefined;
  readonly raw: ArrayBuffer | undefined;
}

interface Options {
  readonly role?: string;
  readonly provider?: string;
  readonly capabilities?: () => Response | Promise<Response>;
  readonly imports?: unknown[];
  readonly importPost?: (call: Call) => Response | Promise<Response>;
  readonly assessPost?: (call: Call) => Response | Promise<Response>;
  readonly sample?: boolean;
  readonly path?: string;
}

function mount(options: Options = {}): Call[] {
  window.history.replaceState(null, "", options.path ?? `/repositories/${REPO_ID}`);
  const store = new SessionStore();
  store.signIn("alice");
  store.setTenant("alice", TENANT);
  const calls: Call[] = [];
  const fetchImpl = (url: string, init?: RequestInit): Promise<Response> => {
    const method = init?.method ?? "GET";
    const raw = init?.body instanceof ArrayBuffer ? init.body : undefined;
    const call: Call = {
      method,
      url,
      headers: { ...((init?.headers ?? {}) as Record<string, string>) },
      body: typeof init?.body === "string" ? init.body : undefined,
      raw,
    };
    calls.push(call);
    if (url.endsWith("/me")) return Promise.resolve(json(200, { issuer: "zogo-local", subject: "alice", tenant_id: TENANT, tenant_name: "t", role: options.role ?? "member", apps: ["cloud"] }));
    if (url.endsWith("/cloud/capabilities")) return Promise.resolve((options.capabilities ?? (() => json(200, CAPABILITIES)))());
    if (url === `/api/v1/cloud/repositories/${REPO_ID}`) {
      return Promise.resolve(json(200, { repository_id: REPO_ID, provider_id: options.provider ?? "github", full_name: "octo-org/service-api", default_branch: "main", visibility: "private", criticality: "medium" }));
    }
    if (url.includes("/scan-imports") && method === "POST") return Promise.resolve((options.importPost ?? (() => json(201, scanRow(IMPORT_A, "scanner-x"))))(call));
    if (url.endsWith("/scan-imports")) return Promise.resolve(json(200, options.imports ?? [scanRow(IMPORT_A, "scanner-a"), scanRow(IMPORT_B, "scanner-b")]));
    if (url.endsWith("/assessments") && method === "POST") {
      return Promise.resolve((options.assessPost ?? (() => json(201, { assessment_id: ASSESSMENT, state: "queued" })))(call));
    }
    if (url.endsWith(`/cloud/findings/${FINDING}`)) {
      return Promise.resolve(
        json(200, { finding_id: FINDING, finding_type: "vulnerable_dependency", rule_id: "DEP-01", severity: "high", title: "Vulnerable dependency", locator_key: "demo@1.0", status: "open", risk: null, evidence: [], limitations: [] }),
      );
    }
    if (url.endsWith("/cloud/repositories")) return Promise.resolve(json(200, [{ repository_id: REPO_ID, provider_id: options.provider ?? "github", full_name: "octo-org/service-api", default_branch: "main", visibility: "private", criticality: "medium" }]));
    return Promise.resolve(json(404, errorBody("not_found", "Not found")));
  };
  render(
    <ZogoApp
      config={config}
      brand="ZOGO Cloud"
      fetchImpl={fetchImpl}
      store={store}
      navigation={CLOUD_NAVIGATION}
      sampleWorkspace={options.sample === true ? { allowed: true, initialEnabled: true } : { allowed: false }}
    >
      <Routes routes={CLOUD_ROUTES} notFound={<NotFoundPage />} />
    </ZogoApp>,
  );
  return calls;
}

const posts = (calls: readonly Call[]): Call[] => calls.filter((call) => call.method === "POST");
const text = (buffer: ArrayBuffer | undefined): string => (buffer === undefined ? "" : new TextDecoder().decode(buffer));
const file = (content: string, name = "report.sarif"): File => new File([content], name);

async function chooseFile(content: string, name?: string): Promise<void> {
  const input = (await screen.findByLabelText(/^Scan file/)) as HTMLInputElement;
  await userEvent.upload(input, file(content, name));
}

beforeEach(() => {
  window.sessionStorage.clear();
  window.localStorage.clear();
});

describe("scan import and assessment: access", () => {
  it("is hidden for viewer and never loads capabilities", async () => {
    const calls = mount({ role: "viewer" });
    expect(await screen.findByText("octo-org/service-api", { selector: "h2, h3, h4" })).toBeInTheDocument();
    await waitFor(() => expect(calls.some((c) => c.url.endsWith("/me"))).toBe(true));
    expect(screen.queryByText("Import a scan file")).not.toBeInTheDocument();
    expect(screen.queryByText("Start an assessment")).not.toBeInTheDocument();
    expect(calls.some((c) => c.url.endsWith("/cloud/capabilities"))).toBe(false);
  });

  it.each(["member", "admin", "owner"])("is shown for %s", async (role) => {
    mount({ role });
    expect(await screen.findByLabelText(/^Scan file/)).toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Start assessment" })).toBeInTheDocument();
  });

  it("is disabled in the sample workspace and sends nothing", async () => {
    const calls = mount({ sample: true, path: `/repositories/${SAMPLE_IDS.storefront}` });
    expect(await screen.findByText(/SAMPLE workspace: importing a scan file and starting an assessment are disabled/)).toBeInTheDocument();
    expect(screen.getByLabelText(/^Scan file/)).toBeDisabled();
    expect(screen.getByRole("button", { name: "Import scan file" })).toBeDisabled();
    expect(screen.getByRole("button", { name: "Start assessment" })).toBeDisabled();
    expect(calls.filter((c) => !c.url.endsWith("/me"))).toEqual([]);
  });
});

describe("scan import and assessment: states", () => {
  it("shows Loading while capabilities are pending", async () => {
    mount({ capabilities: () => new Promise<Response>(() => undefined) });
    const label = await screen.findByText("Loading");
    expect(label.closest("[role=status]")).toHaveAttribute("aria-busy", "true");
    expect(screen.queryByLabelText(/^Scan file/)).not.toBeInTheDocument();
  });

  it("shows an alert with the correlation id when capabilities fail", async () => {
    mount({ capabilities: () => json(500, errorBody("internal_error", "Internal server error")) });
    const alert = await screen.findByText("Scan import unavailable");
    expect(alert.closest("[role=alert]")).toHaveTextContent("Correlation ID: corr-7");
    expect(screen.queryByLabelText(/^Scan file/)).not.toBeInTheDocument();
  });

  it("shows the empty state inside the assessment action when nothing is imported", async () => {
    mount({ imports: [] });
    expect(await screen.findByText("No scan files imported")).toBeInTheDocument();
    expect(screen.queryByRole("checkbox")).not.toBeInTheDocument();
  });

  it("offers the three formats, the file types, and no timestamp input while the route has none", async () => {
    mount();
    const format = await screen.findByLabelText(/^Format/);
    expect(within(format).getAllByRole("option").map((o) => o.getAttribute("value"))).toEqual(["sarif", "pip_audit", "npm_audit"]);
    expect(screen.getByLabelText(/^Scan file/)).toHaveAttribute("accept", ".json,.sarif");
    await userEvent.selectOptions(format, "pip_audit");
    expect(screen.queryByLabelText(/Generated at/)).not.toBeInTheDocument();
  });
});

describe("scan import: request", () => {
  it("sends the file bytes unchanged with the right Content-Type and shows the result", async () => {
    const calls = mount();
    await chooseFile('{"version":"2.1.0"}');
    expect(screen.getByText("report.sarif")).toBeInTheDocument();
    await userEvent.click(screen.getByRole("button", { name: "Import scan file" }));
    const status = (await screen.findByText("Scan file imported.")).closest("[role=status]") as HTMLElement;
    expect(status).toHaveTextContent(IMPORT_A);
    expect(status).toHaveTextContent("scanner-x 1.0");
    expect(status).toHaveTextContent("unknown");
    expect(status).toHaveTextContent("abc123");
    const [post] = posts(calls);
    expect(post?.url).toBe(`/api/v1/cloud/repositories/${REPO_ID}/scan-imports?format_name=sarif`);
    expect(post?.headers["Content-Type"]).toBe("application/sarif+json");
    expect(text(post?.raw)).toBe('{"version":"2.1.0"}');
    expect(post?.headers["X-Zogo-Tenant"]).toBe(TENANT);
    expect(post?.url).not.toMatch(/tenant|app_id|token/);
    // The list is refreshed and the input emptied.
    await waitFor(() => expect(calls.filter((c) => c.url.endsWith("/scan-imports") && c.method === "GET").length).toBeGreaterThan(1));
    expect((screen.getByLabelText(/^Scan file/) as HTMLInputElement).files).toHaveLength(0);
  });

  it("uses application/json for pip_audit and never previews the content", async () => {
    const calls = mount();
    await userEvent.selectOptions(await screen.findByLabelText(/^Format/), "pip_audit");
    await chooseFile('{"dependencies":[],"secret":"PREVIEW-MARKER"}', "audit.json");
    expect(document.body).not.toHaveTextContent("PREVIEW-MARKER");
    await userEvent.click(screen.getByRole("button", { name: "Import scan file" }));
    await screen.findByText("Scan file imported.");
    expect(posts(calls)[0]?.headers["Content-Type"]).toBe("application/json");
    expect(posts(calls)[0]?.url).toContain("format_name=pip_audit");
    expect(document.body).not.toHaveTextContent("PREVIEW-MARKER");
  });

  it("refuses a file above max_scan_bytes before sending anything", async () => {
    const calls = mount();
    await chooseFile("x".repeat(2000));
    await userEvent.click(screen.getByRole("button", { name: "Import scan file" }));
    const alert = await screen.findByTestId("import-error-summary");
    expect(alert).toHaveFocus();
    expect(screen.getByLabelText(/^Scan file/)).toHaveAttribute("aria-invalid", "true");
    expect(screen.getAllByText(/larger than the/).length).toBeGreaterThan(0);
    expect(posts(calls)).toEqual([]);
  });

  it("asks for a file when none is chosen and sends nothing", async () => {
    const calls = mount();
    await userEvent.click(await screen.findByRole("button", { name: "Import scan file" }));
    expect(await screen.findByTestId("import-error-summary")).toHaveTextContent("Choose a scan file");
    expect(posts(calls)).toEqual([]);
  });

  it("is busy and shows Uploading while pending", async () => {
    let release: (value: Response) => void = () => undefined;
    mount({ importPost: () => new Promise<Response>((resolve) => (release = resolve)) });
    await chooseFile("{}");
    await userEvent.click(screen.getByRole("button", { name: "Import scan file" }));
    const form = (await screen.findByText("Uploading", { selector: "p" })).closest("form") as HTMLFormElement;
    expect(form).toHaveAttribute("aria-busy", "true");
    expect(within(form).getByRole("button", { name: "Uploading" })).toBeDisabled();
    release(json(201, scanRow(IMPORT_A, "scanner-x")));
    await screen.findByText("Scan file imported.");
  });

  it("lists scan_import_invalid details as path and reason without submitted values", async () => {
    mount({
      importPost: () =>
        json(422, errorBody("scan_import_invalid", "The scan file is not valid.", [{ path: "$.runs[0].results[1]", reason: "ruleId is missing", value: "SUBMITTED-SECRET" }])),
    });
    await chooseFile('{"leak":"SUBMITTED-SECRET"}');
    await userEvent.click(screen.getByRole("button", { name: "Import scan file" }));
    const alert = await screen.findByTestId("import-error-summary");
    expect(alert).toHaveAttribute("role", "alert");
    expect(alert).toHaveTextContent("The scan file is not valid.");
    expect(alert).toHaveTextContent("Correlation ID: corr-7");
    const items = within(alert).getAllByRole("listitem");
    expect(items).toHaveLength(1);
    expect(items[0]).toHaveTextContent("$.runs[0].results[1]: ruleId is missing");
    expect(document.body).not.toHaveTextContent("SUBMITTED-SECRET");
    await waitFor(() => expect(alert).toHaveFocus());
  });

  it("keeps the same file selected and sends the same bytes again after a failed import", async () => {
    let attempt = 0;
    const calls = mount({ importPost: () => (attempt++ === 0 ? json(503, errorBody("service_unavailable", "Temporarily unavailable.")) : json(201, scanRow(IMPORT_A, "scanner-x"))) });
    await chooseFile('{"a":1}');
    await userEvent.click(screen.getByRole("button", { name: "Import scan file" }));
    await screen.findByTestId("import-error-summary");
    await userEvent.click(screen.getByRole("button", { name: "Import scan file" }));
    await screen.findByText("Scan file imported.");
    const [first, second] = posts(calls);
    expect(text(second?.raw)).toBe(text(first?.raw));
    expect(second?.url).toBe(first?.url);
  });

  it.each([
    ["unsupported_media_type", "Unsupported media type."],
    ["payload_too_large", "The payload is too large."],
    ["scan_format_unsupported", "Scan format is not supported."],
  ])("shows the API message for %s", async (code, message) => {
    mount({ importPost: () => json(422, errorBody(code, message)) });
    await chooseFile("{}");
    await userEvent.click(screen.getByRole("button", { name: "Import scan file" }));
    expect(await screen.findByTestId("import-error-summary")).toHaveTextContent(message);
  });
});

describe("start assessment", () => {
  async function startWith(ids: readonly string[]): Promise<void> {
    await screen.findByRole("group", { name: "Scan files to include" });
    for (const id of ids) {
      const label = id === IMPORT_A ? /scanner-a/ : /scanner-b/;
      await userEvent.click(await screen.findByRole("checkbox", { name: label }));
    }
  }

  it("groups scans in a fieldset with legend, none selected, horizon defaults to 30", async () => {
    mount();
    const group = await screen.findByRole("group", { name: "Scan files to include" });
    expect(group.tagName).toBe("FIELDSET");
    expect(within(group).getAllByRole("checkbox")).toHaveLength(2);
    for (const box of within(group).getAllByRole("checkbox")) expect(box).not.toBeChecked();
    expect(within(group).getByText("No scan files selected")).toBeInTheDocument();
    expect(within(group).getByText("Dependency findings need an imported scan file.")).toBeInTheDocument();
    expect(screen.getByLabelText(/^Forecast horizon/)).toHaveValue("30");
  });

  it("sends ref, scan_import_ids and forecast_horizon_days only, with an Idempotency-Key, then links to the risk report", async () => {
    const calls = mount();
    await startWith([IMPORT_B, IMPORT_A]);
    await userEvent.type(screen.getByLabelText(/^Branch, tag or commit/), "release/1.2");
    await userEvent.selectOptions(screen.getByLabelText(/^Forecast horizon/), "90");
    await userEvent.click(screen.getByRole("button", { name: "Start assessment" }));
    const status = (await screen.findByText("Assessment started.")).closest("[role=status]") as HTMLElement;
    expect(status).toHaveTextContent(ASSESSMENT);
    expect(status).toHaveTextContent("queued");
    expect(within(status).getByRole("link", { name: /Open risk report/ })).toHaveAttribute("href", "/risk");
    const [post] = posts(calls);
    expect(post?.url).toBe(`/api/v1/cloud/repositories/${REPO_ID}/assessments`);
    expect(JSON.parse(post?.body ?? "{}")).toEqual({ ref: "release/1.2", scan_import_ids: [IMPORT_A, IMPORT_B], forecast_horizon_days: 90 });
    expect(post?.headers["Idempotency-Key"]).toBeTruthy();
    expect(post?.body).not.toMatch(/tenant_id|app_id|token/);
  });

  it("is busy and shows Starting assessment while pending", async () => {
    let release: (value: Response) => void = () => undefined;
    mount({ assessPost: () => new Promise<Response>((resolve) => (release = resolve)) });
    await startWith([]);
    await userEvent.click(screen.getByRole("button", { name: "Start assessment" }));
    const form = (await screen.findByText("Starting assessment", { selector: "p" })).closest("form") as HTMLFormElement;
    expect(form).toHaveAttribute("aria-busy", "true");
    release(json(201, { assessment_id: ASSESSMENT, state: "queued" }));
    await screen.findByText("Assessment started.");
  });

  it("reuses the Idempotency-Key on a retry, and uses a new one after an input change and after a success", async () => {
    let attempt = 0;
    const calls = mount({
      assessPost: () => {
        attempt += 1;
        return attempt <= 2 ? json(503, errorBody("service_unavailable", "Temporarily unavailable.")) : json(201, { assessment_id: ASSESSMENT, state: "queued" });
      },
    });
    await startWith([IMPORT_A]);
    const submit = (): Promise<void> => userEvent.click(screen.getByRole("button", { name: "Start assessment" }));
    await submit();
    const alert = await screen.findByTestId("assessment-error-summary");
    expect(alert).toHaveTextContent("Correlation ID: corr-7");
    await waitFor(() => expect(alert).toHaveFocus());
    await submit();
    await waitFor(() => expect(posts(calls)).toHaveLength(2));
    await screen.findByTestId("assessment-error-summary");
    // Same inputs: same key.
    const keys = posts(calls).map((c) => c.headers["Idempotency-Key"]);
    expect(keys[0]).toBe(keys[1]);
    // Input change: new key.
    await userEvent.click(screen.getByRole("checkbox", { name: /scanner-b/ }));
    await submit();
    await screen.findByText("Assessment started.");
    const third = posts(calls)[2]?.headers["Idempotency-Key"];
    expect(third).toBeTruthy();
    expect(third).not.toBe(keys[0]);
    // After a success: the same inputs again use a new key.
    await userEvent.click(screen.getByRole("checkbox", { name: /scanner-a/ }));
    await userEvent.click(screen.getByRole("checkbox", { name: /scanner-b/ }));
    await submit();
    await waitFor(() => expect(posts(calls)).toHaveLength(4));
    expect(posts(calls)[3]?.headers["Idempotency-Key"]).not.toBe(third);
  });

  it("maps a validation detail onto the ref field", async () => {
    mount({
      assessPost: () => json(422, errorBody("validation_error", "The request is not valid.", [{ loc: ["body", "ref"], msg: "Ref was not accepted." }])),
    });
    await startWith([]);
    await userEvent.type(screen.getByLabelText(/^Branch, tag or commit/), "main");
    await userEvent.click(screen.getByRole("button", { name: "Start assessment" }));
    await screen.findByTestId("assessment-error-summary");
    const ref = screen.getByLabelText(/^Branch, tag or commit/);
    expect(ref).toHaveAttribute("aria-invalid", "true");
    const described = (ref.getAttribute("aria-describedby") ?? "").split(" ").map((id) => document.getElementById(id)?.textContent);
    expect(described).toContain("Ref was not accepted.");
  });

  it("shows mission_quota_exceeded in the alert", async () => {
    mount({ assessPost: () => json(429, errorBody("mission_quota_exceeded", "Mission quota exceeded.")) });
    await startWith([]);
    await userEvent.click(screen.getByRole("button", { name: "Start assessment" }));
    expect(await screen.findByTestId("assessment-error-summary")).toHaveTextContent("Mission quota exceeded.");
  });

  it("rejects a malformed ref before sending", async () => {
    const calls = mount();
    await startWith([]);
    await userEvent.type(screen.getByLabelText(/^Branch, tag or commit/), "bad..ref");
    await userEvent.click(screen.getByRole("button", { name: "Start assessment" }));
    expect(await screen.findByTestId("assessment-error-summary")).toHaveFocus();
    expect(screen.getByLabelText(/^Branch, tag or commit/)).toHaveAttribute("aria-invalid", "true");
    expect(posts(calls)).toEqual([]);
  });
});

describe("issue remediation control", () => {
  const FIXED = "Issue creation is available for GitHub repositories only; a patch proposal can be requested instead";

  it("is replaced by the fixed text when no repository is on GitHub, keeping the patch request", async () => {
    mount({ provider: "gitlab", path: `/findings/${FINDING}` });
    expect(await screen.findByText(FIXED)).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: "Request issue for approval" })).not.toBeInTheDocument();
    expect(screen.getByRole("button", { name: "Request patch proposal for approval" })).toBeInTheDocument();
  });

  it("is offered when a repository is on GitHub", async () => {
    mount({ provider: "github", path: `/findings/${FINDING}` });
    expect(await screen.findByRole("button", { name: "Request issue for approval" })).toBeInTheDocument();
    expect(screen.queryByText(FIXED)).not.toBeInTheDocument();
  });
});
