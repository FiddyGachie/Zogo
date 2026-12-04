import { QueryClientProvider } from "@tanstack/react-query";
import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { beforeEach, describe, expect, it, vi } from "vitest";
import type { AuthProvider } from "./auth";
import { SessionProvider, useSession } from "./auth/session";
import { assertHttpUrl, parseZogoEnv } from "./frontendConfig";
import { RouterProvider } from "./router";
import { ALPHA, config, json, me, newClient, recordingFetch, resetBrowser } from "./testUtils";
import { ZogoApp } from "./ZogoApp";

beforeEach(() => {
  resetBrowser("/");
});

const baseEnv = {
  VITE_ZOGO_APP_ID: "cloud",
  VITE_ZOGO_API_BASE_URL: "/api/v1",
  VITE_ZOGO_AUTH_MODE: "local-test",
};

describe("public URL validation (security review)", () => {
  it.each(["javascript:alert(1)", "data:text/html,x", "//evil.example", "/relative", "https://user:example@evil.example/"])(
    "rejects app switcher URL %s without echoing the value",
    (url) => {
      expect(() => parseZogoEnv({ ...baseEnv, VITE_ZOGO_APP_URL_HOME: url })).toThrow(/VITE_ZOGO_APP_URL_HOME/);
      try {
        parseZogoEnv({ ...baseEnv, VITE_ZOGO_APP_URL_HOME: url });
      } catch (error) {
        expect(String(error)).not.toContain(url);
      }
    },
  );

  it("accepts http and https app URLs", () => {
    const parsed = parseZogoEnv({ ...baseEnv, VITE_ZOGO_APP_URL_HOME: "http://localhost:5174", VITE_ZOGO_APP_URL_CLOUD: "https://cloud.example" });
    expect(parsed.appLinks.map((link) => link.url)).toEqual(["https://cloud.example", "http://localhost:5174"]);
  });

  it("requires an https OIDC authorize URL (http only for loopback)", () => {
    const oidc = { ...baseEnv, VITE_ZOGO_AUTH_MODE: "oidc" };
    expect(() => parseZogoEnv({ ...oidc, VITE_ZOGO_OIDC_AUTHORIZE_URL: "http://idp.example/authorize" })).toThrow(/VITE_ZOGO_OIDC_AUTHORIZE_URL/);
    expect(() => parseZogoEnv({ ...oidc, VITE_ZOGO_OIDC_AUTHORIZE_URL: "javascript:alert(1)" })).toThrow(/VITE_ZOGO_OIDC_AUTHORIZE_URL/);
    expect(parseZogoEnv({ ...oidc, VITE_ZOGO_OIDC_AUTHORIZE_URL: "https://idp.example/authorize" }).oidcAuthorizeUrl).toBe(
      "https://idp.example/authorize",
    );
    expect(assertHttpUrl("X", "http://127.0.0.1:9000/auth", { httpsOnly: true })).toBe("http://127.0.0.1:9000/auth");
  });
});

function Probe() {
  const session = useSession();
  return (
    <>
      <p>tenant:{session.tenantId ?? "none"}</p>
      <button type="button" onClick={() => session.signInOidc("//evil.example/x")}>oidc-evil</button>
      <button type="button" onClick={() => session.selectTenant("../../admin")}>bad-tenant</button>
      <button type="button" onClick={() => session.selectTenant(ALPHA)}>good-tenant</button>
    </>
  );
}

function renderProbe(cfg = config(), oidcAuth?: AuthProvider) {
  return render(
    <QueryClientProvider client={newClient()}>
      <RouterProvider>
        <SessionProvider config={cfg} {...(oidcAuth === undefined ? {} : { oidcAuth })}>
          <Probe />
        </SessionProvider>
      </RouterProvider>
    </QueryClientProvider>,
  );
}

describe("session hardening (security review)", () => {
  it("never stores an unsafe returnTo before the OIDC redirect", async () => {
    const auth: AuthProvider = { getToken: () => Promise.resolve(null), signIn: vi.fn() };
    renderProbe(config({ authMode: "oidc", oidcAuthorizeUrl: "https://idp.example/authorize" }), auth);
    await userEvent.click(screen.getByRole("button", { name: "oidc-evil" }));
    expect(auth.signIn).toHaveBeenCalledTimes(1);
    expect(window.sessionStorage.getItem("zogo.session.returnTo")).toBeNull();
  });

  it("refuses a non-UUID tenant from code and ignores one already in storage", async () => {
    window.sessionStorage.setItem("zogo.session.subject", "alice");
    renderProbe();
    await userEvent.click(screen.getByRole("button", { name: "bad-tenant" }));
    expect(window.sessionStorage.getItem("zogo.session.tenant.alice")).toBeNull();
    expect(screen.getByText("tenant:none")).toBeInTheDocument();
    await userEvent.click(screen.getByRole("button", { name: "good-tenant" }));
    expect(screen.getByText(`tenant:${ALPHA}`)).toBeInTheDocument();
  });

  it("does not send a tampered stored tenant as X-Zogo-Tenant", async () => {
    window.sessionStorage.setItem("zogo.session.subject", "alice");
    window.sessionStorage.setItem("zogo.session.tenant.alice", "x\r\nX-Evil: 1");
    const { fn, calls } = recordingFetch(() => json(200, me("alice")));
    render(
      <ZogoApp config={config()} brand="ZOGO Cloud" queryClient={newClient()} fetchImpl={fn}>
        <p>Home page</p>
      </ZogoApp>,
    );
    expect(await screen.findByText("Home page")).toBeInTheDocument();
    expect(calls[0]?.headers["X-Zogo-Tenant"]).toBeUndefined();
  });

  it("ignores a hand-off fragment in oidc mode", async () => {
    resetBrowser(`/#zogo_handoff=alice~${Date.now()}`);
    const auth: AuthProvider = { getToken: () => Promise.resolve(null), signIn: vi.fn() };
    const { fn, calls } = recordingFetch(() => json(200, me("alice")));
    render(
      <ZogoApp
        config={config({ authMode: "oidc", oidcAuthorizeUrl: "https://idp.example/authorize" })}
        brand="ZOGO Cloud"
        queryClient={newClient()}
        fetchImpl={fn}
        oidcAuth={auth}
      >
        <p>Home page</p>
      </ZogoApp>,
    );
    expect(await screen.findByRole("button", { name: "Continue with your organisation" })).toBeInTheDocument();
    await waitFor(() => expect(window.sessionStorage.getItem("zogo.session.subject")).toBeNull());
    expect(screen.queryByRole("button", { name: /Sign in as/ })).not.toBeInTheDocument();
    expect(calls).toHaveLength(0);
  });
});