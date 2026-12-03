import { QueryClient } from "@tanstack/react-query";
import { render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it, vi } from "vitest";
import type { AuthProvider } from "./auth";
import { SESSION_EXPIRED_MESSAGE, useApiClient } from "./auth/session";
import { Link, Routes } from "./router";
import { ALPHA, BETA, config, errorBody, json, me, newClient, recordingFetch, resetBrowser } from "./testUtils";
import { ZogoApp, type ZogoAppProps } from "./ZogoApp";
import { LoadingState } from "./components/States";

function Pages() {
  return (
    <Routes
      routes={[
        { path: "/", element: () => <p>Home page</p> },
        { path: "/missions/:id", element: (p) => <p>Mission {p["id"]}</p> },
      ]}
      notFound={<p>Not found</p>}
    />
  );
}

function renderApp(props: Partial<ZogoAppProps> & Pick<ZogoAppProps, "fetchImpl">) {
  const queryClient = props.queryClient ?? newClient();
  const utils = render(
    <ZogoApp config={config()} brand="ZOGO Cloud" queryClient={queryClient} {...props}>
      {props.children ?? <Pages />}
    </ZogoApp>,
  );
  return { ...utils, queryClient };
}

const meHandler = (subject: string) => () => json(200, me(subject));

beforeEach(() => {
  resetBrowser("/");
});

describe("sign-in and return-to", () => {
  it("sends signed-out users to sign-in, then back to the page they asked for", async () => {
    resetBrowser("/missions/m-7?tab=evidence");
    const { fn, calls } = recordingFetch(meHandler("alice"));
    renderApp({ fetchImpl: fn });

    expect(await screen.findByRole("heading", { level: 1, name: "Sign in to ZOGO Cloud" })).toBeInTheDocument();
    expect(window.location.pathname).toBe("/sign-in");
    expect(new URLSearchParams(window.location.search).get("returnTo")).toBe("/missions/m-7?tab=evidence");
    expect(calls).toHaveLength(0);

    await userEvent.click(screen.getByRole("button", { name: "Sign in as alice" }));
    expect(await screen.findByText("Mission m-7")).toBeInTheDocument();
    expect(window.location.pathname).toBe("/missions/m-7");
    expect(window.location.search).toBe("?tab=evidence");
    expect(calls[0]?.headers["Authorization"]).toBe("Bearer test:alice");
    expect(screen.getAllByRole("main")).toHaveLength(1);
  });

  it("lists exactly the four seeded identities with their tenants and roles in local-test mode", async () => {
    renderApp({ fetchImpl: recordingFetch(meHandler("alice")).fn, config: config({ defaultSubject: "bob" }) });
    await screen.findByRole("heading", { level: 1, name: /Sign in/ });
    expect(screen.getByText(/Development only/)).toBeInTheDocument();
    for (const subject of ["alice", "bob", "carol", "dave"]) {
      expect(screen.getByRole("button", { name: `Sign in as ${subject}` })).toBeInTheDocument();
    }
    const dave = screen.getByRole("article", { name: "Dave" });
    expect(dave).toHaveTextContent("tenant_alpha: member");
    expect(dave).toHaveTextContent("tenant_beta: member");
    expect(within(screen.getByRole("article", { name: "Bob" })).getByText("Suggested")).toBeInTheDocument();
  });

  it("is keyboard operable: Tab reaches the sign-in buttons and Enter / Space activate them", async () => {
    const { fn } = recordingFetch(meHandler("alice"));
    renderApp({ fetchImpl: fn });
    await screen.findByRole("heading", { level: 1, name: /Sign in/ });
    // The redirect to /sign-in is a route change, so focus starts at the top of <main>.
    expect(screen.getByRole("main")).toHaveFocus();
    await userEvent.tab();
    expect(screen.getByRole("button", { name: "Sign in as alice" })).toHaveFocus();
    await userEvent.tab();
    expect(screen.getByRole("button", { name: "Sign in as bob" })).toHaveFocus();
    await userEvent.keyboard("{Enter}");
    expect(await screen.findByText("Home page")).toBeInTheDocument();
    expect(window.sessionStorage.getItem("zogo.session.subject")).toBe("bob");
  });

  it("keeps the session token source out of localStorage and stores only the subject in sessionStorage", async () => {
    const { fn } = recordingFetch(meHandler("alice"));
    renderApp({ fetchImpl: fn });
    await userEvent.click(await screen.findByRole("button", { name: "Sign in as alice" }));
    await screen.findByText("Home page");
    expect(window.localStorage.length).toBe(0);
    const stored = Object.keys(window.sessionStorage).map((key) => window.sessionStorage.getItem(key));
    expect(stored).toContain("alice");
    expect(stored.join("|")).not.toContain("test:");
  });
});

describe("401 handling and sign-out", () => {
  it("signs the user out with a message when /me returns 401", async () => {
    window.sessionStorage.setItem("zogo.session.subject", "alice");
    const { fn } = recordingFetch(() => json(401, errorBody("unauthenticated", "Bad token")));
    renderApp({ fetchImpl: fn });
    expect(await screen.findByText(SESSION_EXPIRED_MESSAGE)).toBeInTheDocument();
    expect(screen.getByRole("heading", { level: 1, name: /Sign in/ })).toBeInTheDocument();
    expect(window.sessionStorage.getItem("zogo.session.subject")).toBeNull();
    expect(window.location.pathname).toBe("/sign-in");
  });

  it("signs the user out when an app request through useApiClient returns 401", async () => {
    window.sessionStorage.setItem("zogo.session.subject", "alice");
    const { fn } = recordingFetch((call) =>
      call.url.endsWith("/me") ? json(200, me("alice")) : json(401, errorBody("unauthenticated", "Expired")),
    );
    function Data() {
      const api = useApiClient();
      return (
        <button type="button" onClick={() => void api.request("/cloud/findings").catch(() => undefined)}>
          Load
        </button>
      );
    }
    renderApp({ fetchImpl: fn, children: <Data /> });
    await userEvent.click(await screen.findByRole("button", { name: "Load" }));
    expect(await screen.findByText(SESSION_EXPIRED_MESSAGE)).toBeInTheDocument();
    expect(window.sessionStorage.length).toBe(0);
  });

  it("sign-out clears session storage and the React Query cache", async () => {
    window.sessionStorage.setItem("zogo.session.subject", "alice");
    const { fn } = recordingFetch(meHandler("alice"));
    const queryClient = new QueryClient({ defaultOptions: { queries: { retry: false } } });
    renderApp({ fetchImpl: fn, queryClient });
    await screen.findByText("Home page");
    queryClient.setQueryData(["app", "secret-data"], { a: 1 });
    await userEvent.click(screen.getByRole("button", { name: /Account: alice/ }));
    await userEvent.click(screen.getByRole("button", { name: "Sign out" }));
    expect(await screen.findByRole("heading", { level: 1, name: /Sign in/ })).toBeInTheDocument();
    expect(queryClient.getQueryData(["app", "secret-data"])).toBeUndefined();
    // Idle observers may re-register an empty entry; none may retain data.
    expect(queryClient.getQueryCache().getAll().every((q) => q.state.data === undefined)).toBe(true);
    expect(window.sessionStorage.length).toBe(0);
    expect(screen.queryByText("Home page")).not.toBeInTheDocument();
  });
});

describe("tenant selection", () => {
  it("prompts on 400 tenant_selection_required and then sends only X-Zogo-Tenant", async () => {
    window.sessionStorage.setItem("zogo.session.subject", "dave");
    const { fn, calls } = recordingFetch((call) =>
      call.headers["X-Zogo-Tenant"] === undefined
        ? json(400, errorBody("tenant_selection_required", "Choose a tenant."))
        : json(200, me("dave", call.headers["X-Zogo-Tenant"], call.headers["X-Zogo-Tenant"] === BETA ? "tenant_beta" : "tenant_alpha", "member")),
    );
    renderApp({ fetchImpl: fn });

    const prompt = await screen.findByRole("region", { name: "Choose a tenant" });
    expect(prompt).toHaveTextContent("Choose a tenant.");
    expect(prompt).toHaveTextContent("Correlation ID: corr-42");
    expect(screen.queryByText("Home page")).not.toBeInTheDocument();
    expect(Object.keys(calls[0]?.headers ?? {})).not.toContain("X-Zogo-Tenant");

    await userEvent.click(within(prompt).getByRole("button", { name: "tenant_beta (member)" }));
    expect(await screen.findByText("Home page")).toBeInTheDocument();
    const last = calls[calls.length - 1];
    expect(last?.headers["X-Zogo-Tenant"]).toBe(BETA);
    expect(last?.url).toBe("/api/v1/me");
    expect(last?.url).not.toMatch(/tenant/);
    expect(last?.init.body).toBeUndefined();
    expect(window.sessionStorage.getItem("zogo.session.tenant.dave")).toBe(BETA);
    expect(window.localStorage.length).toBe(0);
  });

  it("restores the persisted tenant for that user on reload and sends it on later app requests", async () => {
    window.sessionStorage.setItem("zogo.session.subject", "dave");
    window.sessionStorage.setItem("zogo.session.tenant.dave", ALPHA);
    const { fn, calls } = recordingFetch((call) =>
      call.url.endsWith("/me") ? json(200, me("dave", ALPHA, "tenant_alpha", "member")) : json(200, []),
    );
    function Data() {
      const api = useApiClient();
      return (
        <button type="button" onClick={() => void api.request("/cloud/findings", { method: "POST", body: { x: 1 } })}>
          Load
        </button>
      );
    }
    renderApp({ fetchImpl: fn, children: <Data /> });
    await userEvent.click(await screen.findByRole("button", { name: "Load" }));
    await waitFor(() => expect(calls.length).toBeGreaterThanOrEqual(2));
    const post = calls.find((c) => c.url.endsWith("/cloud/findings"));
    expect(post?.headers["X-Zogo-Tenant"]).toBe(ALPHA);
    expect(post?.headers["X-Zogo-App"]).toBe("cloud");
    expect(post?.init.body).toBe(JSON.stringify({ x: 1 }));
    expect(post?.url).not.toMatch(/tenant_id|app_id/);
  });

  it("shows an inline error and the tenant picker on 403 tenant_not_permitted, and forgets the tenant", async () => {
    window.sessionStorage.setItem("zogo.session.subject", "alice");
    window.sessionStorage.setItem("zogo.session.tenant.alice", BETA);
    const { fn } = recordingFetch((call) =>
      call.headers["X-Zogo-Tenant"] === BETA
        ? json(403, errorBody("tenant_not_permitted", "You are not a member of that tenant."))
        : json(200, me("alice")),
    );
    renderApp({ fetchImpl: fn });
    const prompt = await screen.findByRole("region", { name: "You cannot use that tenant" });
    expect(within(prompt).getByText(/not a member of that tenant/)).toBeInTheDocument();
    expect(window.sessionStorage.getItem("zogo.session.tenant.alice")).toBeNull();
    await userEvent.click(within(prompt).getByRole("button", { name: "tenant_alpha (owner)" }));
    expect(await screen.findByText("Home page")).toBeInTheDocument();
  });

  it("falls back to typing a tenant ID (with validation) when no tenant list is known", async () => {
    window.sessionStorage.setItem("zogo.session.subject", "alice");
    const unknownSubjectConfig = config();
    const { fn } = recordingFetch((call) =>
      call.headers["X-Zogo-Tenant"] === undefined
        ? json(400, errorBody("tenant_selection_required", "Choose a tenant."))
        : json(200, me("alice")),
    );
    // alice is seeded, so make the list empty by signing in as an identity unknown to the seed.
    window.sessionStorage.setItem("zogo.session.subject", "zed");
    renderApp({ fetchImpl: fn, config: unknownSubjectConfig });
    const prompt = await screen.findByRole("region", { name: "Choose a tenant" });
    const input = within(prompt).getByLabelText("Tenant ID");
    await userEvent.type(input, "not-a-uuid");
    await userEvent.click(within(prompt).getByRole("button", { name: "Use this tenant" }));
    expect(within(prompt).getByText("Enter the tenant ID in UUID format.")).toBeInTheDocument();
    expect(input).toHaveAttribute("aria-invalid", "true");
    await userEvent.clear(input);
    await userEvent.type(input, ALPHA);
    await userEvent.click(within(prompt).getByRole("button", { name: "Use this tenant" }));
    expect(await screen.findByText("Home page")).toBeInTheDocument();
  });

  it("the header workspace switcher lists only /me memberships and switches by validated ID", async () => {
    window.sessionStorage.setItem("zogo.session.subject", "dave");
    window.sessionStorage.setItem("zogo.session.tenant.dave", ALPHA);
    const { fn, calls } = recordingFetch((call) => {
      const tenant = call.headers["X-Zogo-Tenant"];
      return json(200, me("dave", tenant ?? ALPHA, tenant === BETA ? "tenant_beta" : "tenant_alpha", "member"));
    });
    renderApp({ fetchImpl: fn });
    await screen.findByText("Home page");
    const trigger = screen.getByRole("button", { name: "Workspace: tenant_alpha" });
    await userEvent.click(trigger);
    const panel = screen.getByRole("group", { name: "Switch workspace" });
    // Only the membership confirmed by /me is listed; seed-only tenants are not.
    expect(within(panel).getByRole("button", { name: "tenant_alpha (member)" })).toHaveAttribute("aria-pressed", "true");
    expect(within(panel).queryByRole("button", { name: /tenant_beta/ })).not.toBeInTheDocument();
    const input = within(panel).getByLabelText("Workspace ID");
    await userEvent.type(input, "not-a-uuid");
    await userEvent.click(within(panel).getByRole("button", { name: "Switch workspace" }));
    expect(within(panel).getByText("Enter the tenant ID in UUID format.")).toBeInTheDocument();
    await userEvent.clear(input);
    await userEvent.type(input, BETA);
    await userEvent.click(within(panel).getByRole("button", { name: "Switch workspace" }));
    expect(await screen.findByRole("button", { name: "Workspace: tenant_beta" })).toHaveFocus();
    expect(calls[calls.length - 1]?.headers["X-Zogo-Tenant"]).toBe(BETA);
  });
});

describe("app switcher", () => {
  it("links to the other apps with a fragment hand-off carrying only the subject", async () => {
    window.sessionStorage.setItem("zogo.session.subject", "alice");
    renderApp({ fetchImpl: recordingFetch(meHandler("alice")).fn });
    await screen.findByText("Home page");
    await userEvent.click(screen.getByRole("button", { name: "Apps" }));
    const nav = screen.getByRole("navigation", { name: "ZOGO apps" });
    const home = within(nav).getByRole("link", { name: "ZOGO Home" });
    const desk = within(nav).getByRole("link", { name: "ZOGO Status Desk" });
    expect(home.getAttribute("href")).toMatch(/^http:\/\/localhost:5174\/#zogo_handoff=alice~\d+$/);
    expect(desk.getAttribute("href")).toMatch(/^http:\/\/localhost:5175\/#zogo_handoff=alice~\d+$/);
    expect(home.getAttribute("href")).not.toContain("?");
    expect(home.getAttribute("href")).not.toContain("test:");
    const current = within(nav).getByRole("link", { name: "ZOGO Cloud" });
    expect(current).toHaveAttribute("aria-current", "page");
    expect(current.getAttribute("href")).toBe("http://localhost:5173/");
  });

  it("uses plain URLs in oidc mode (the identity provider session provides single sign-on)", async () => {
    const auth: AuthProvider = { getToken: () => Promise.resolve("opaque-session-token"), signIn: vi.fn() };
    renderApp({
      fetchImpl: recordingFetch(meHandler("alice")).fn,
      config: config({ authMode: "oidc", oidcAuthorizeUrl: "https://idp.example/authorize" }),
      oidcAuth: auth,
    });
    await screen.findByText("Home page");
    await userEvent.click(screen.getByRole("button", { name: "Apps" }));
    expect(screen.getByRole("link", { name: "ZOGO Home" })).toHaveAttribute("href", "http://localhost:5174/");
  });

  it("is omitted when no app URLs are configured", async () => {
    window.sessionStorage.setItem("zogo.session.subject", "alice");
    renderApp({ fetchImpl: recordingFetch(meHandler("alice")).fn, config: config({ appLinks: [] }) });
    await screen.findByText("Home page");
    expect(screen.queryByRole("button", { name: "Apps" })).not.toBeInTheDocument();
  });

  it("consumes a fresh hand-off fragment, signs in and strips it from the address bar", async () => {
    resetBrowser(`/#zogo_handoff=carol~${Date.now()}`);
    renderApp({ fetchImpl: recordingFetch(meHandler("carol")).fn });
    expect(await screen.findByText("Home page")).toBeInTheDocument();
    expect(window.sessionStorage.getItem("zogo.session.subject")).toBe("carol");
    expect(window.location.hash).toBe("");
  });

  it("ignores an expired or unseeded hand-off but still strips it", async () => {
    resetBrowser(`/#zogo_handoff=mallory~${Date.now()}`);
    renderApp({ fetchImpl: recordingFetch(meHandler("alice")).fn });
    expect(await screen.findByRole("heading", { level: 1, name: /Sign in/ })).toBeInTheDocument();
    expect(window.sessionStorage.getItem("zogo.session.subject")).toBeNull();
    expect(window.location.hash).toBe("");
  });

  it("does not override an existing session", async () => {
    window.sessionStorage.setItem("zogo.session.subject", "alice");
    resetBrowserKeepSession(`/#zogo_handoff=bob~${Date.now()}`);
    renderApp({ fetchImpl: recordingFetch(meHandler("alice")).fn });
    await screen.findByText("Home page");
    expect(window.sessionStorage.getItem("zogo.session.subject")).toBe("alice");
  });
});

function resetBrowserKeepSession(path: string): void {
  window.history.replaceState(null, "", path);
}

describe("oidc mode", () => {
  it("shows a single organisation button, never the seeded identities, and never writes tokens to localStorage", async () => {
    const signIn = vi.fn();
    const auth: AuthProvider = { getToken: () => Promise.resolve(null), signIn };
    resetBrowser("/missions/m-1");
    renderApp({
      fetchImpl: recordingFetch(meHandler("alice")).fn,
      config: config({ authMode: "oidc", oidcAuthorizeUrl: "https://idp.example/authorize", defaultSubject: "alice" }),
      oidcAuth: auth,
    });
    const button = await screen.findByRole("button", { name: "Continue with your organisation" });
    expect(screen.queryByRole("button", { name: /Sign in as/ })).not.toBeInTheDocument();
    expect(screen.queryByText(/alice|bob|carol|dave/i)).not.toBeInTheDocument();
    expect(screen.queryByText(/Development only/)).not.toBeInTheDocument();
    await userEvent.click(button);
    expect(signIn).toHaveBeenCalledTimes(1);
    expect(window.sessionStorage.getItem("zogo.session.returnTo")).toBe("/missions/m-1");
    expect(window.localStorage.length).toBe(0);
  });

  it("does not treat an oidc provider without a token as signed in", async () => {
    const auth: AuthProvider = { getToken: () => Promise.resolve(null), signIn: vi.fn() };
    const { fn, calls } = recordingFetch(meHandler("alice"));
    renderApp({ fetchImpl: fn, config: config({ authMode: "oidc", oidcAuthorizeUrl: "https://x/authorize" }), oidcAuth: auth });
    await screen.findByRole("button", { name: "Continue with your organisation" });
    expect(calls).toHaveLength(0);
  });
});

describe("landmarks and states", () => {
  it("renders exactly one main in loading, sign-in, signed-in and tenant-prompt states", async () => {
    // loading: me never resolves
    window.sessionStorage.setItem("zogo.session.subject", "alice");
    const pending = recordingFetch(() => new Promise<Response>(() => undefined));
    const first = renderApp({ fetchImpl: pending.fn });
    expect(await screen.findByRole("status")).toHaveTextContent("Loading your workspace");
    expect(screen.getAllByRole("main")).toHaveLength(1);
    first.unmount();

    resetBrowser("/");
    const second = renderApp({ fetchImpl: recordingFetch(meHandler("alice")).fn });
    await screen.findByRole("heading", { level: 1, name: /Sign in/ });
    expect(screen.getAllByRole("main")).toHaveLength(1);
    await userEvent.click(screen.getByRole("button", { name: "Sign in as alice" }));
    await screen.findByText("Home page");
    expect(screen.getAllByRole("main")).toHaveLength(1);
    second.unmount();

    window.sessionStorage.setItem("zogo.session.subject", "dave");
    renderApp({ fetchImpl: recordingFetch(() => json(400, errorBody("tenant_selection_required", "Pick."))).fn });
    await screen.findByRole("region", { name: "Choose a tenant" });
    expect(screen.getAllByRole("main")).toHaveLength(1);
  });

  it("shows an ErrorState with message and correlation id for other API failures, and retries", async () => {
    window.sessionStorage.setItem("zogo.session.subject", "alice");
    let attempt = 0;
    const { fn } = recordingFetch(() => {
      attempt += 1;
      return attempt === 1 ? json(500, errorBody("internal_error", "Database unavailable")) : json(200, me("alice"));
    });
    renderApp({ fetchImpl: fn });
    const alert = await screen.findByRole("alert");
    expect(alert).toHaveTextContent("Database unavailable");
    expect(alert).toHaveTextContent("Correlation ID: corr-42");
    await userEvent.click(within(alert).getByRole("button", { name: "Try again" }));
    expect(await screen.findByText("Home page")).toBeInTheDocument();
  });

  it("moves focus to main after in-app navigation", async () => {
    window.sessionStorage.setItem("zogo.session.subject", "alice");
    renderApp({
      fetchImpl: recordingFetch(meHandler("alice")).fn,
      children: (
        <>
          <Link to="/missions/9">Open</Link>
          <Pages />
        </>
      ),
    });
    await userEvent.click(await screen.findByRole("link", { name: "Open" }));
    expect(await screen.findByText("Mission 9")).toBeInTheDocument();
    await waitFor(() => expect(screen.getByRole("main")).toHaveFocus());
    expect(window.location.pathname).toBe("/missions/9");
  });

  it("LoadingState can be used inside app pages", () => {
    render(<LoadingState />);
    expect(screen.getByRole("status")).toBeInTheDocument();
  });
});
