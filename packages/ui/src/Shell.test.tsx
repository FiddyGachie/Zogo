import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { sameIdentity } from "@zogo/contracts";
import { describe, expect, it, vi } from "vitest";
import { LocalTestAuthProvider, OidcRedirectAuthProvider } from "./auth";
import { Shell } from "./Shell";

const ME = {
  issuer: "https://issuer.example",
  subject: "alice",
  tenant_id: "11111111-1111-1111-1111-111111111111",
  tenant_name: "Acme",
  role: "admin",
  apps: ["cloud"],
};

function jsonResponse(status: number, body: unknown): Response {
  return new Response(JSON.stringify(body), { status, headers: { "Content-Type": "application/json" } });
}

function errorBody(code: string, message: string) {
  return { error: { code, message, correlation_id: "corr-123", details: [] } };
}

type Fetch = (input: string, init?: RequestInit) => Promise<Response>;

function renderShell(fetchImpl: Fetch, extra: Partial<Parameters<typeof Shell>[0]> = {}) {
  return render(<Shell title="ZOGO" auth={new LocalTestAuthProvider("alice")} fetchImpl={fetchImpl} {...extra} />);
}

describe("Shell states", () => {
  it("shows a Loading status while pending", async () => {
    const fetchImpl = vi.fn<Fetch>(() => new Promise<Response>(() => undefined));
    renderShell(fetchImpl);
    expect(await screen.findByRole("status")).toHaveTextContent("Loading");
  });

  it("shows subject, tenant name and role on 200", async () => {
    renderShell(() => Promise.resolve(jsonResponse(200, ME)));
    expect(await screen.findByText("alice")).toBeInTheDocument();
    expect(screen.getByText("Acme")).toBeInTheDocument();
    expect(screen.getByText("admin")).toBeInTheDocument();
    expect(screen.queryByRole("status")).not.toBeInTheDocument();
    expect(screen.queryByRole("alert")).not.toBeInTheDocument();
  });

  it("shows a sign-in prompt on 401 and starts sign-in from a button", async () => {
    const onSignIn = vi.fn();
    renderShell(() => Promise.resolve(jsonResponse(401, errorBody("unauthenticated", "No."))), {
      auth: new LocalTestAuthProvider(null, onSignIn),
    });
    const button = await screen.findByRole("button", { name: "Sign in" });
    await userEvent.click(button);
    expect(onSignIn).toHaveBeenCalledTimes(1);
    expect(screen.queryByRole("alert")).not.toBeInTheDocument();
  });

  it.each([
    [403, "no_membership", "No membership for this identity."],
    [500, "internal_error", "Something failed."],
    [503, "unavailable", "Try later."],
  ])("shows an alert with message and correlation id on %i", async (status, code, message) => {
    renderShell(() => Promise.resolve(jsonResponse(status, errorBody(code, message))));
    const alert = await screen.findByRole("alert");
    expect(alert).toHaveTextContent(message);
    expect(alert).toHaveTextContent("corr-123");
  });

  it("shows an alert for a non-envelope 502 body without a correlation id", async () => {
    renderShell(() => Promise.resolve(new Response("<html>bad gateway</html>", { status: 502 })));
    const alert = await screen.findByRole("alert");
    expect(alert).not.toHaveTextContent("Correlation ID");
  });

  it("shows the empty apps message", async () => {
    renderShell(() => Promise.resolve(jsonResponse(200, { ...ME, apps: [] })));
    expect(await screen.findByText("No apps are installed for this tenant")).toBeInTheDocument();
  });
});

describe("Shell requests", () => {
  it("sends the tenant only in X-Zogo-Tenant, with no body", async () => {
    const fetchImpl = vi.fn<Fetch>(() => Promise.resolve(jsonResponse(200, ME)));
    renderShell(fetchImpl, { tenantId: ME.tenant_id });
    await screen.findByText("Acme");
    expect(fetchImpl).toHaveBeenCalledTimes(1);
    const [url, init] = fetchImpl.mock.calls[0] as [string, RequestInit];
    expect(url).toBe("/api/v1/me");
    const headers = init.headers as Record<string, string>;
    expect(headers["X-Zogo-Tenant"]).toBe(ME.tenant_id);
    expect(headers["Authorization"]).toBe("Bearer test:alice");
    expect(init.body).toBeUndefined();
    expect(url).not.toMatch(/tenant_id|app_id/);
  });

  it("omits the tenant header when none is selected", async () => {
    const fetchImpl = vi.fn<Fetch>(() => Promise.resolve(jsonResponse(200, ME)));
    renderShell(fetchImpl);
    await screen.findByText("Acme");
    const init = (fetchImpl.mock.calls[0] as [string, RequestInit])[1];
    expect(Object.keys(init.headers as Record<string, string>)).not.toContain("X-Zogo-Tenant");
  });
});

describe("Shell identity comparison", () => {
  it("treats same subject with different issuer as a different identity", async () => {
    const onIdentityChange = vi.fn();
    const responses = [ME, { ...ME, issuer: "https://other.example" }];
    let call = 0;
    const fetchImpl: Fetch = () => Promise.resolve(jsonResponse(200, responses[Math.min(call++, 1)]));
    const { rerender } = renderShell(fetchImpl, { onIdentityChange, tenantId: "a" });
    await screen.findByText("Acme");
    rerender(
      <Shell
        title="ZOGO"
        auth={new LocalTestAuthProvider("alice")}
        fetchImpl={fetchImpl}
        onIdentityChange={onIdentityChange}
        tenantId="b"
      />,
    );
    await waitFor(() => expect(onIdentityChange).toHaveBeenCalledTimes(1));
    expect(onIdentityChange).toHaveBeenCalledWith(
      { issuer: "https://other.example", subject: "alice" },
      { issuer: ME.issuer, subject: "alice" },
    );
  });

  it("sameIdentity compares the pair", () => {
    expect(sameIdentity({ issuer: "a", subject: "s" }, { issuer: "b", subject: "s" })).toBe(false);
    expect(sameIdentity({ issuer: "a", subject: "s" }, { issuer: "a", subject: "s" })).toBe(true);
  });
});

describe("Shell semantics and keyboard", () => {
  it("renders nav and main landmarks and reaches app links and buttons by Tab", async () => {
    renderShell(() => Promise.resolve(jsonResponse(200, { ...ME, apps: ["cloud", "home"] })));
    await screen.findByText("Acme");
    expect(screen.getByRole("navigation", { name: "Apps" })).toBeInTheDocument();
    expect(screen.getByRole("main")).toBeInTheDocument();
    await userEvent.tab();
    expect(screen.getByRole("link", { name: "cloud" })).toHaveFocus();
    await userEvent.tab();
    expect(screen.getByRole("link", { name: "home" })).toHaveFocus();
  });

  it("activates the sign-in button with Enter and Space", async () => {
    const onSignIn = vi.fn();
    renderShell(() => Promise.resolve(jsonResponse(401, errorBody("unauthenticated", "No."))), {
      auth: new LocalTestAuthProvider(null, onSignIn),
    });
    await screen.findByRole("button", { name: "Sign in" });
    await userEvent.tab();
    expect(screen.getByRole("button", { name: "Sign in" })).toHaveFocus();
    await userEvent.keyboard("{Enter}");
    await userEvent.keyboard(" ");
    expect(onSignIn).toHaveBeenCalledTimes(2);
  });
});

describe("AuthProvider implementations", () => {
  it("local provider yields test:<subject> or null", async () => {
    expect(await new LocalTestAuthProvider("bob").getToken()).toBe("test:bob");
    expect(await new LocalTestAuthProvider(null).getToken()).toBeNull();
  });

  it("OIDC placeholder redirects and holds no token", async () => {
    const redirect = vi.fn();
    const provider = new OidcRedirectAuthProvider("https://issuer.example/authorize", redirect);
    provider.signIn();
    expect(redirect).toHaveBeenCalledWith("https://issuer.example/authorize");
    expect(await provider.getToken()).toBeNull();
  });
});
