import { describe, expect, it } from "vitest";
import { assertBuildAuthMode, guardAuthMode } from "./guardAuthMode";
import { buildCsp, headersFromEnv, originOf } from "./securityHeaders";

describe("guardAuthMode", () => {
  it("refuses a build with local-test", () => {
    expect(() => assertBuildAuthMode("build", { VITE_ZOGO_AUTH_MODE: "local-test" })).toThrow(/local-test/);
  });

  it("refuses the local_test alias, with any case and padding", () => {
    expect(() => assertBuildAuthMode("build", { VITE_ZOGO_AUTH_MODE: "local_test" })).toThrow();
    expect(() => assertBuildAuthMode("build", { VITE_ZOGO_AUTH_MODE: " LOCAL-TEST " })).toThrow();
  });

  it("allows a local-test build only with the explicit flag set to 1", () => {
    const base = { VITE_ZOGO_AUTH_MODE: "local-test" };
    expect(() => assertBuildAuthMode("build", { ...base, VITE_ZOGO_ALLOW_LOCAL_TEST_BUILD: "1" })).not.toThrow();
    expect(() => assertBuildAuthMode("build", { ...base, VITE_ZOGO_ALLOW_LOCAL_TEST_BUILD: "true" })).toThrow();
    expect(() => assertBuildAuthMode("build", { ...base, VITE_ZOGO_ALLOW_LOCAL_TEST_BUILD: "0" })).toThrow();
  });

  it("passes oidc and an unset mode", () => {
    expect(() => assertBuildAuthMode("build", { VITE_ZOGO_AUTH_MODE: "oidc" })).not.toThrow();
    expect(() => assertBuildAuthMode("build", {})).not.toThrow();
  });

  it("does not affect dev or preview", () => {
    expect(() => assertBuildAuthMode("serve", { VITE_ZOGO_AUTH_MODE: "local-test" })).not.toThrow();
  });

  it("hooks configResolved of the plugin", () => {
    const plugin = guardAuthMode();
    expect(plugin.name).toBe("zogo:guard-auth-mode");
    expect(() => plugin.configResolved({ command: "build", env: { VITE_ZOGO_AUTH_MODE: "local-test" } })).toThrow();
    expect(() => plugin.configResolved({ command: "serve", env: { VITE_ZOGO_AUTH_MODE: "local-test" } })).not.toThrow();
  });

  it("does not echo unrelated env values in the error", () => {
    try {
      assertBuildAuthMode("build", { VITE_ZOGO_AUTH_MODE: "local-test", VITE_SECRET_LIKE: "s3cret-value" });
      expect.unreachable();
    } catch (error) {
      expect(String(error)).not.toContain("s3cret-value");
    }
  });
});

describe("security headers", () => {
  it("builds a strict CSP with no unsafe-inline", () => {
    const csp = buildCsp();
    expect(csp).toContain("default-src 'self'");
    expect(csp).toContain("script-src 'self'");
    expect(csp).toContain("frame-ancestors 'none'");
    expect(csp).toContain("connect-src 'self'");
    expect(csp).toContain("font-src 'self'");
    expect(csp).not.toMatch(/font-src[^;]*(data:|https?:)/);
    expect(csp).not.toContain("unsafe-inline");
    expect(csp).not.toContain("unsafe-eval");
  });

  it("adds the API origin from config to connect-src and ignores relative bases", () => {
    expect(headersFromEnv({ VITE_ZOGO_API_BASE_URL: "https://api.example.com/api/v1" })["Content-Security-Policy"]).toContain(
      "connect-src 'self' https://api.example.com;",
    );
    expect(headersFromEnv({ VITE_ZOGO_API_BASE_URL: "/api/v1" })["Content-Security-Policy"]).toContain("connect-src 'self';");
    expect(originOf("javascript:alert(1)")).toBeNull();
  });

  it("relaxes only script/style/connect for the dev server", () => {
    const csp = headersFromEnv({}, { port: 5173 })["Content-Security-Policy"] ?? "";
    expect(csp).toContain("script-src 'self' 'unsafe-inline'");
    expect(csp).toContain("ws://127.0.0.1:5173");
    expect(csp).toContain("frame-ancestors 'none'");
  });

  it("sets the non-CSP headers", () => {
    const headers = headersFromEnv({});
    expect(headers["X-Content-Type-Options"]).toBe("nosniff");
    expect(headers["X-Frame-Options"]).toBe("DENY");
    expect(headers["Referrer-Policy"]).toBe("no-referrer");
    expect(headers["Permissions-Policy"]).toContain("camera=()");
  });
});
