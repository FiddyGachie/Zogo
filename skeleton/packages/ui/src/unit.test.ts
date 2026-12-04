import { describe, expect, it } from "vitest";
import { HANDOFF_TTL_MS, buildHandoffHref, parseHandoff } from "./auth/handoff";
import { SEEDED_IDENTITIES } from "./auth/seedIdentities";
import { SessionStore } from "./auth/sessionStore";
import { validateTenantId } from "./auth/Tenant";
import { parseZogoEnv } from "./frontendConfig";
import { matchPath, safeReturnTo } from "./router";

describe("router helpers", () => {
  it("matches exact paths and :params, decoding values", () => {
    expect(matchPath("/", "/")).toEqual({});
    expect(matchPath("/missions/:id", "/missions/a%20b")).toEqual({ id: "a b" });
    expect(matchPath("/missions/:id", "/missions")).toBeNull();
    expect(matchPath("/missions", "/other")).toBeNull();
    expect(matchPath("/m/:id", "/m/%E0%A4%A")).toBeNull();
  });

  it.each([
    ["/missions/1?x=2", "/missions/1?x=2"],
    ["/", "/"],
    ["//evil.example", null],
    ["/\\evil.example", null],
    ["https://evil.example", null],
    ["javascript:alert(1)", null],
    ["/sign-in?returnTo=/x", null],
    ["", null],
    [null, null],
  ])("safeReturnTo(%s) -> %s", (input, expected) => {
    expect(safeReturnTo(input)).toBe(expected);
  });
});

describe("hand-off", () => {
  const now = 1_700_000_000_000;
  it("builds a fragment-only link carrying the subject and issue time, never a token", () => {
    const href = buildHandoffHref("http://localhost:5174/", "alice", now);
    expect(href).toBe(`http://localhost:5174/#zogo_handoff=alice~${now}`);
    expect(href).not.toContain("?");
    expect(href).not.toContain("test:");
  });

  it("replaces an existing fragment", () => {
    expect(buildHandoffHref("http://x/#old", "bob", now)).toBe(`http://x/#zogo_handoff=bob~${now}`);
  });

  it("accepts a fresh seeded subject", () => {
    expect(parseHandoff(`#zogo_handoff=alice~${now - 1000}`, now)).toBe("alice");
  });

  it.each([
    ["expired", `#zogo_handoff=alice~${now - HANDOFF_TTL_MS - 1}`],
    ["from the future", `#zogo_handoff=alice~${now + 5000}`],
    ["unseeded subject", `#zogo_handoff=mallory~${now}`],
    ["a token-looking value", `#zogo_handoff=test%3Aalice~${now}`],
    ["no timestamp", "#zogo_handoff=alice"],
    ["bad timestamp", "#zogo_handoff=alice~soon"],
    ["absent", "#other=1"],
  ])("rejects %s", (_label, hash) => {
    expect(parseHandoff(hash, now)).toBeNull();
  });
});

describe("seed identities", () => {
  it("mirrors the platform_core seed memberships", () => {
    const flat = SEEDED_IDENTITIES.flatMap((i) => i.memberships.map((m) => `${i.subject}:${m.name}:${m.role}`));
    expect(flat).toEqual([
      "alice:tenant_alpha:owner",
      "bob:tenant_alpha:member",
      "carol:tenant_beta:owner",
      "dave:tenant_alpha:member",
      "dave:tenant_beta:member",
    ]);
  });
});

describe("SessionStore", () => {
  it("stores only under sessionStorage and clears every zogo.session key", () => {
    window.sessionStorage.clear();
    window.localStorage.clear();
    const store = new SessionStore(window.sessionStorage);
    store.signIn("alice");
    store.setTenant("alice", "t1");
    store.setReturnTo("/x");
    expect(store.getSubject()).toBe("alice");
    expect(store.getTenant("alice")).toBe("t1");
    expect(window.localStorage.length).toBe(0);
    window.sessionStorage.setItem("unrelated", "keep");
    store.clear();
    expect(store.getSubject()).toBeNull();
    expect(store.getTenant("alice")).toBeUndefined();
    expect(window.sessionStorage.getItem("unrelated")).toBe("keep");
  });

  it("notifies subscribers on change", () => {
    window.sessionStorage.clear();
    const store = new SessionStore(window.sessionStorage);
    let calls = 0;
    const off = store.subscribe(() => {
      calls += 1;
    });
    store.signIn("bob");
    off();
    store.signIn("carol");
    expect(calls).toBe(1);
  });
});

describe("tenant id validation and env parsing", () => {
  it("accepts UUIDs only", () => {
    expect(validateTenantId("00000000-0000-4000-8000-00000000a001")).toBeNull();
    expect(validateTenantId(" nope ")).not.toBeNull();
    expect(validateTenantId("")).not.toBeNull();
  });

  const env = {
    VITE_ZOGO_APP_ID: "home",
    VITE_ZOGO_API_BASE_URL: "/api/v1/",
    VITE_ZOGO_AUTH_MODE: "local_test",
    VITE_ZOGO_LOCAL_TEST_SUBJECT: "dave",
    VITE_ZOGO_APP_URL_CLOUD: "http://localhost:5173/",
    VITE_ZOGO_APP_URL_STATUS_DESK: " http://localhost:5175/ ",
  };

  it("accepts local_test as an alias, keeps a suggested subject and lists configured app URLs", () => {
    const parsed = parseZogoEnv(env);
    expect(parsed.authMode).toBe("local-test");
    expect(parsed.baseUrl).toBe("/api/v1");
    expect(parsed.defaultSubject).toBe("dave");
    expect(parsed.appLinks.map((l) => [l.id, l.url])).toEqual([
      ["cloud", "http://localhost:5173/"],
      ["status_desk", "http://localhost:5175/"],
    ]);
  });

  it("drops the suggested subject and requires the authorize URL in oidc mode", () => {
    expect(() => parseZogoEnv({ ...env, VITE_ZOGO_AUTH_MODE: "oidc" })).toThrow("VITE_ZOGO_OIDC_AUTHORIZE_URL");
    const parsed = parseZogoEnv({ ...env, VITE_ZOGO_AUTH_MODE: "oidc", VITE_ZOGO_OIDC_AUTHORIZE_URL: "https://idp.example/authorize" });
    expect(parsed.defaultSubject).toBeNull();
    expect(parsed.oidcAuthorizeUrl).toBe("https://idp.example/authorize");
  });

  it("rejects unknown modes", () => {
    expect(() => parseZogoEnv({ ...env, VITE_ZOGO_AUTH_MODE: "x" })).toThrow(/local-test or oidc/);
  });
});
