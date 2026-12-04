import { Routes, SessionStore, ZogoApp, type ZogoConfig } from "@zogo/ui";
import { render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it } from "vitest";
import { CLOUD_NAVIGATION } from "./Frame";
import { CLOUD_ROUTES, NotFoundPage } from "../routes";

const TENANT = "00000000-0000-4000-8000-00000000a001";
const REPO_ID = "22222222-2222-4222-8222-222222222222";
const config: ZogoConfig = {
  appId: "cloud",
  baseUrl: "/api/v1",
  authMode: "local-test",
  oidcAuthorizeUrl: null,
  defaultSubject: null,
  appLinks: [],
};

const CAPABILITIES = {
  providers: [
    { provider_id: "github", enabled: true, reason: null, instances: [] },
    { provider_id: "gitlab", enabled: true, reason: null, instances: [{ label: "gitlab-com", host: "gitlab.com" }, { label: "corp", host: "git.corp.example" }] },
    { provider_id: "local_fixture", enabled: false, reason: "disabled_in_this_environment", instances: [] },
    { provider_id: "local_checkout", enabled: true, reason: null, instances: [] },
  ],
  scan_formats: ["sarif"],
  max_scan_bytes: 1000,
  forecast_horizon_days_options: [30],
  remediation_types_by_provider: {},
};

const json = (status: number, body: unknown): Response =>
  new Response(JSON.stringify(body), { status, headers: { "Content-Type": "application/json" } });
const errorBody = (code: string, message: string, details: unknown[] = []): unknown => ({
  error: { code, message, correlation_id: "corr-9", details },
});
const connected = (result: string, name = "octo-org/service-api"): Response =>
  json(201, { repository_id: REPO_ID, full_name: name, credential_check: { result, method: "none", scopes: [], checked_at: "2025-01-01T00:00:00Z" } });

interface Call {
  readonly method: string;
  readonly url: string;
  readonly headers: Record<string, string>;
  readonly body: unknown;
}

interface Options {
  readonly role?: string;
  readonly capabilities?: () => Response | Promise<Response>;
  readonly connect?: (call: Call) => Response;
  readonly sample?: boolean;
}

function mount(options: Options = {}): Call[] {
  window.history.replaceState(null, "", "/repositories");
  const store = new SessionStore();
  store.signIn("alice");
  store.setTenant("alice", TENANT);
  const calls: Call[] = [];
  const fetchImpl = (url: string, init?: RequestInit): Promise<Response> => {
    const method = init?.method ?? "GET";
    const body = typeof init?.body === "string" ? (JSON.parse(init.body) as unknown) : undefined;
    calls.push({ method, url, headers: { ...((init?.headers ?? {}) as Record<string, string>) }, body });
    if (url.endsWith("/me")) {
      return Promise.resolve(json(200, { issuer: "zogo-local", subject: "alice", tenant_id: TENANT, tenant_name: "tenant_alpha", role: options.role ?? "admin", apps: ["cloud"] }));
    }
    if (url.endsWith("/cloud/capabilities")) return Promise.resolve((options.capabilities ?? (() => json(200, CAPABILITIES)))());
    if (url.endsWith("/cloud/repositories") && method === "POST") {
      return Promise.resolve((options.connect ?? (() => connected("read_only_verified")))(calls[calls.length - 1] as Call));
    }
    if (url.endsWith("/cloud/repositories")) return Promise.resolve(json(200, []));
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
async function fillGithub(name = "octo-org/service-api", ref = "GITHUB_READ_TOKEN"): Promise<void> {
  await screen.findByLabelText(/^Repository name/);
  await userEvent.type(screen.getByLabelText(/^Repository name/), name);
  await userEvent.type(screen.getByLabelText(/^Credential variable name/), ref);
}

beforeEach(() => {
  window.sessionStorage.clear();
  window.localStorage.clear();
});

describe("connect-repository form: access", () => {
  it.each(["viewer", "member"])("is hidden for %s and never loads capabilities", async (role) => {
    const calls = mount({ role });
    expect(await screen.findByText("No repositories connected")).toBeInTheDocument();
    expect(screen.getByText(/Members and viewers cannot connect one/)).toBeInTheDocument();
    expect(screen.queryByText("Connect a repository")).not.toBeInTheDocument();
    expect(calls.some((call) => call.url.endsWith("/cloud/capabilities"))).toBe(false);
  });

  it.each(["admin", "owner"])("is shown for %s", async (role) => {
    mount({ role });
    expect(await screen.findByLabelText(/^Repository name/)).toBeInTheDocument();
  });

  it("is disabled in the sample workspace and sends nothing", async () => {
    const calls = mount({ sample: true });
    expect(await screen.findByText("SAMPLE workspace: connecting a repository is disabled and nothing is sent.")).toBeInTheDocument();
    expect(screen.getByLabelText(/^Repository name/)).toBeDisabled();
    expect(screen.getByRole("button", { name: "Connect repository" })).toBeDisabled();
    expect(calls.filter((call) => !call.url.endsWith("/me"))).toEqual([]);
  });
});

describe("connect-repository form: states", () => {
  it("shows Loading while capabilities are pending", async () => {
    mount({ capabilities: () => new Promise<Response>(() => undefined) });
    const label = await screen.findByText("Loading");
    expect(label.closest("[role=status]")).toHaveAttribute("aria-busy", "true");
    expect(screen.queryByLabelText(/^Repository name/)).not.toBeInTheDocument();
  });

  it("shows an alert 'Providers unavailable' and a disabled form when capabilities fail", async () => {
    mount({ capabilities: () => json(500, errorBody("internal_error", "Internal server error")) });
    const alert = await screen.findByRole("alert");
    expect(alert).toHaveTextContent("Providers unavailable");
    expect(alert).toHaveTextContent("Correlation ID: corr-9");
    expect(screen.getByLabelText(/^Repository name/)).toBeDisabled();
    expect(screen.getByRole("button", { name: "Connect repository" })).toBeDisabled();
  });

  it("shows an empty state when no provider is enabled", async () => {
    mount({ capabilities: () => json(200, { ...CAPABILITIES, providers: CAPABILITIES.providers.map((p) => ({ ...p, enabled: false, reason: "off" })) }) });
    expect(await screen.findByText("No providers are enabled")).toBeInTheDocument();
    expect(screen.queryByLabelText(/^Repository name/)).not.toBeInTheDocument();
  });

  it("lists only enabled providers in the select and the disabled ones with their reason", async () => {
    mount();
    const select = await screen.findByLabelText(/^Provider/);
    const options = within(select).getAllByRole("option").map((option) => option.textContent);
    expect(options).toEqual(["GitHub", "GitLab", "Local checkout (LOCAL, development only)"]);
    expect(screen.getByText("Local fixture is not available: disabled_in_this_environment")).toBeInTheDocument();
  });
});

describe("connect-repository form: fields", () => {
  it("labels the credential as a server variable name, as a plain text input with autocomplete off", async () => {
    mount();
    const input = await screen.findByLabelText(/^Credential variable name/);
    expect(input).toHaveAttribute("type", "text");
    expect(input).toHaveAttribute("autocomplete", "off");
    expect(input).toHaveAttribute("spellcheck", "false");
    expect(input.getAttribute("aria-describedby")).toBeTruthy();
    const checkbox = screen.getByRole("checkbox", { name: /read-only/ });
    expect(document.getElementById(checkbox.getAttribute("aria-describedby") ?? "")).toHaveTextContent("ZOGO cannot verify this claim");
  });

  it("shows a per-provider name hint and the GitLab instance select only for gitlab", async () => {
    mount();
    const provider = await screen.findByLabelText(/^Provider/);
    expect(screen.queryByLabelText("GitLab instance *")).not.toBeInTheDocument();
    expect(screen.getByLabelText(/^Repository name/).getAttribute("aria-describedby")).toBeTruthy();
    expect(screen.getByText(/owner\/repository, for example/)).toBeInTheDocument();
    await userEvent.selectOptions(provider, "gitlab");
    const instance = screen.getByLabelText(/^GitLab instance/);
    expect(within(instance).getAllByRole("option").map((o) => o.textContent)).toEqual(["gitlab-com", "corp"]);
    expect(screen.getByText(/group\/project or group\/subgroup\/project/)).toBeInTheDocument();
  });

  it("hides credential and attestation for local_checkout and shows the permanent LOCAL notice", async () => {
    const calls = mount();
    await userEvent.selectOptions(await screen.findByLabelText(/^Provider/), "local_checkout");
    expect(screen.queryByLabelText(/^Credential variable name/)).not.toBeInTheDocument();
    expect(screen.queryByRole("checkbox")).not.toBeInTheDocument();
    expect(screen.getByText("LOCAL working copy: development only. Environment files and generated folders are not read.")).toBeInTheDocument();
    await userEvent.type(screen.getByLabelText(/^Repository name/), "local/zogo");
    await userEvent.click(screen.getByRole("button", { name: "Connect repository" }));
    await waitFor(() => expect(posts(calls)).toHaveLength(1));
    expect(posts(calls)[0]?.body).toEqual({ provider_id: "local_checkout", full_name: "local/zogo" });
  });
});

describe("connect-repository form: example repository", () => {
  it("fills only provider and repository name, leaves the credential empty and sends nothing until submit", async () => {
    const calls = mount();
    await screen.findByLabelText(/^Repository name/);
    await userEvent.selectOptions(screen.getByLabelText(/^Provider/), "gitlab");
    await userEvent.click(screen.getByRole("button", { name: "Use the example repository" }));
    expect(screen.getByLabelText(/^Provider/)).toHaveValue("github");
    expect((screen.getByLabelText(/^Repository name/) as HTMLInputElement).value).toBe("FiddyGachie/Zogo");
    expect((screen.getByLabelText(/^Credential variable name/) as HTMLInputElement).value).toBe("");
    expect(screen.getByRole("checkbox", { name: /read-only/ })).not.toBeChecked();
    expect(screen.getByText(/ZOGO_CLOUD_GITHUB_TOKEN_ZOGO/)).toBeInTheDocument();
    expect(posts(calls)).toEqual([]);

    await userEvent.type(screen.getByLabelText(/^Credential variable name/), "ZOGO_CLOUD_GITHUB_TOKEN_ZOGO");
    await userEvent.click(screen.getByRole("checkbox", { name: /read-only/ }));
    await userEvent.click(screen.getByRole("button", { name: "Connect repository" }));
    await waitFor(() => expect(posts(calls)).toHaveLength(1));
    expect(posts(calls)[0]?.body).toEqual({
      provider_id: "github",
      full_name: "FiddyGachie/Zogo",
      credential_ref: "ZOGO_CLOUD_GITHUB_TOKEN_ZOGO",
      read_only_attestation: true,
    });
  });

  it("is hidden when github is not an enabled provider", async () => {
    mount({
      capabilities: () =>
        json(200, { ...CAPABILITIES, providers: CAPABILITIES.providers.map((p) => (p.provider_id === "github" ? { ...p, enabled: false, reason: "off" } : p)) }),
    });
    await screen.findByLabelText(/^Repository name/);
    expect(screen.queryByRole("button", { name: "Use the example repository" })).not.toBeInTheDocument();
  });

  it("is not offered in the sample workspace", async () => {
    mount({ sample: true });
    await screen.findByText(/SAMPLE workspace/);
    expect(screen.queryByRole("button", { name: "Use the example repository" })).not.toBeInTheDocument();
  });
});

describe("connect-repository form: submit", () => {
  it("sends only the permitted fields, sets no Idempotency-Key, and then shows the success status", async () => {
    const calls = mount();
    await fillGithub();
    await userEvent.click(screen.getByRole("checkbox", { name: /read-only/ }));
    await userEvent.click(screen.getByRole("button", { name: "Connect repository" }));
    const status = await screen.findByText("Repository connected.");
    const box = status.closest("[role=status]") as HTMLElement;
    expect(box).toHaveTextContent(REPO_ID);
    expect(box).toHaveTextContent("octo-org/service-api");
    expect(box).toHaveTextContent("Read-only verified");
    expect(within(box).getByRole("link", { name: /Open repository/ })).toHaveAttribute("href", `/repositories/${REPO_ID}`);
    const [post] = posts(calls);
    expect(post?.url).toBe("/api/v1/cloud/repositories");
    expect(post?.body).toEqual({ provider_id: "github", full_name: "octo-org/service-api", credential_ref: "GITHUB_READ_TOKEN", read_only_attestation: true });
    expect(post?.headers["X-Zogo-Tenant"]).toBe(TENANT);
    expect(post?.headers["Idempotency-Key"]).toBeUndefined();
    expect(JSON.stringify(post?.body)).not.toMatch(/tenant_id|app_id|base_url|token"/);
    expect((screen.getByLabelText(/^Repository name/) as HTMLInputElement).value).toBe("");
  });

  it("is busy while pending and keeps the controls inert", async () => {
    let release: (value: Response) => void = () => undefined;
    mount({ connect: () => new Promise<Response>((resolve) => (release = resolve)) as unknown as Response });
    await fillGithub();
    await userEvent.click(screen.getByRole("checkbox", { name: /read-only/ }));
    await userEvent.click(screen.getByRole("button", { name: "Connect repository" }));
    const busy = await screen.findByRole("button", { name: "Connecting" });
    expect(busy).toBeDisabled();
    expect(busy.closest("form")).toHaveAttribute("aria-busy", "true");
    expect(screen.getByLabelText(/^Repository name/)).toBeDisabled();
    release(connected("read_only_verified"));
    await screen.findByText("Repository connected.");
  });

  it("sends the chosen GitLab instance label and no host", async () => {
    const calls = mount();
    await userEvent.selectOptions(await screen.findByLabelText(/^Provider/), "gitlab");
    await userEvent.selectOptions(screen.getByLabelText(/^GitLab instance/), "corp");
    await userEvent.type(screen.getByLabelText(/^Repository name/), "group/project");
    await userEvent.type(screen.getByLabelText(/^Credential variable name/), "GITLAB_READ_TOKEN");
    await userEvent.click(screen.getByRole("checkbox", { name: /read-only/ }));
    await userEvent.click(screen.getByRole("button", { name: "Connect repository" }));
    await screen.findByText("Repository connected.");
    const body = posts(calls)[0]?.body as Record<string, unknown>;
    expect(body).toEqual({
      provider_id: "gitlab",
      provider_instance: "corp",
      full_name: "group/project",
      credential_ref: "GITLAB_READ_TOKEN",
      read_only_attestation: true,
    });
    expect(JSON.stringify(body)).not.toContain("git.corp.example");
  });

  it("states the limitation for an attested result", async () => {
    mount({ connect: () => connected("scope_undetectable_attested") });
    await fillGithub();
    await userEvent.click(screen.getByRole("button", { name: "Connect repository" }));
    const box = (await screen.findByText("Repository connected.")).closest("[role=status]") as HTMLElement;
    expect(box).toHaveTextContent("Scope not detectable, attested by you");
    expect(box).toHaveTextContent(/cannot verify that the credential is read-only/);
  });

  it("shows 'Local working copy, no credential' for a local result", async () => {
    mount({ connect: () => connected("not_applicable_local", "local/zogo") });
    await userEvent.selectOptions(await screen.findByLabelText(/^Provider/), "local_checkout");
    await userEvent.type(screen.getByLabelText(/^Repository name/), "local/zogo");
    await userEvent.click(screen.getByRole("button", { name: "Connect repository" }));
    expect(await screen.findByText("Local working copy, no credential")).toBeInTheDocument();
  });

  it.each(["ghp_abcdef", "gho_x", "ghs_x", "ghu_x", "github_pat_11AAA", "glpat-abc"])(
    "clears a token-looking value (%s), sends nothing and explains why",
    async (token) => {
      const calls = mount();
      await fillGithub("octo-org/service-api", token);
      await userEvent.click(screen.getByRole("button", { name: "Connect repository" }));
      const input = screen.getByLabelText(/^Credential variable name/) as HTMLInputElement;
      await waitFor(() => expect(input.value).toBe(""));
      expect(screen.getAllByText("Enter the name of the server variable, not the token itself").length).toBeGreaterThan(0);
      expect(input).toHaveAttribute("aria-invalid", "true");
      expect((screen.getByLabelText(/^Repository name/) as HTMLInputElement).value).toBe("octo-org/service-api");
      expect(posts(calls)).toEqual([]);
      expect(JSON.stringify(calls)).not.toContain(token);
    },
  );

  it("rejects a malformed variable name or repository name before sending", async () => {
    const calls = mount();
    await fillGithub("not a repo", "lower_case");
    await userEvent.click(screen.getByRole("button", { name: "Connect repository" }));
    expect(await screen.findByTestId("connect-error-summary")).toHaveFocus();
    expect(screen.getByLabelText(/^Repository name/)).toHaveAttribute("aria-invalid", "true");
    expect(screen.getByLabelText(/^Credential variable name/)).toHaveAttribute("aria-invalid", "true");
    expect(posts(calls)).toEqual([]);
  });

  it("shows the alert with message and correlation id, focuses it, and maps field errors", async () => {
    mount({
      connect: () =>
        json(422, errorBody("validation_error", "The request is not valid.", [{ loc: ["body", "full_name"], msg: "Repository name was not accepted." }])),
    });
    await fillGithub();
    await userEvent.click(screen.getByRole("button", { name: "Connect repository" }));
    const alert = await screen.findByTestId("connect-error-summary");
    expect(alert).toHaveAttribute("role", "alert");
    expect(alert).toHaveTextContent("The request is not valid.");
    expect(alert).toHaveTextContent("Correlation ID: corr-9");
    await waitFor(() => expect(alert).toHaveFocus());
    const name = screen.getByLabelText(/^Repository name/);
    expect(name).toHaveAttribute("aria-invalid", "true");
    const described = (name.getAttribute("aria-describedby") ?? "").split(" ").map((id) => document.getElementById(id)?.textContent);
    expect(described).toContain("Repository name was not accepted.");
    // The credential variable name is kept after an ordinary error.
    expect((screen.getByLabelText(/^Credential variable name/) as HTMLInputElement).value).toBe("GITHUB_READ_TOKEN");
  });

  it("names the offending scopes for credential_write_scope_detected", async () => {
    mount({ connect: () => json(422, errorBody("credential_write_scope_detected", "The credential can write.", [{ scope: "repo" }, { scopes: ["admin:org"] }])) });
    await fillGithub();
    await userEvent.click(screen.getByRole("button", { name: "Connect repository" }));
    const alert = await screen.findByTestId("connect-error-summary");
    expect(alert).toHaveTextContent("Offending scopes: repo, admin:org");
  });

  it("clears only credential_ref after secret_in_request_rejected and keeps the other values", async () => {
    mount({ connect: () => json(422, errorBody("secret_in_request_rejected", "A secret was rejected.")) });
    await fillGithub();
    await userEvent.click(screen.getByRole("button", { name: "Connect repository" }));
    await screen.findByTestId("connect-error-summary");
    expect((screen.getByLabelText(/^Credential variable name/) as HTMLInputElement).value).toBe("");
    expect((screen.getByLabelText(/^Repository name/) as HTMLInputElement).value).toBe("octo-org/service-api");
  });

  it("resubmits an identical request on retry after a failure", async () => {
    let attempt = 0;
    const calls = mount({ connect: () => (attempt++ === 0 ? json(503, errorBody("git_provider_unavailable", "Provider unavailable.")) : connected("read_only_verified")) });
    await fillGithub();
    await userEvent.click(screen.getByRole("button", { name: "Connect repository" }));
    await screen.findByTestId("connect-error-summary");
    await userEvent.click(screen.getByRole("button", { name: "Connect repository" }));
    await screen.findByText("Repository connected.");
    const [first, second] = posts(calls);
    expect(second?.body).toEqual(first?.body);
    expect(second?.headers).toEqual(first?.headers);
  });
});
