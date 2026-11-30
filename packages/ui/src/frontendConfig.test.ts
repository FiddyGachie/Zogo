import { describe, expect, it } from "vitest";
import { parseFrontendEnv } from "./frontendConfig";

const base = {
  VITE_ZOGO_APP_ID: "cloud",
  VITE_ZOGO_API_BASE_URL: "http://localhost:8000/api/v1/",
  VITE_ZOGO_AUTH_MODE: "local-test",
  VITE_ZOGO_LOCAL_TEST_SUBJECT: "alice",
};

describe("parseFrontendEnv", () => {
  it("parses local-test mode and trims the trailing slash", async () => {
    const config = parseFrontendEnv(base);
    expect(config.baseUrl).toBe("http://localhost:8000/api/v1");
    expect(await config.auth.getToken()).toBe("test:alice");
  });

  it("is signed out in local-test mode without a subject", async () => {
    const config = parseFrontendEnv({ ...base, VITE_ZOGO_LOCAL_TEST_SUBJECT: "" });
    expect(await config.auth.getToken()).toBeNull();
  });

  it("requires the authorize URL in oidc mode", () => {
    expect(() => parseFrontendEnv({ ...base, VITE_ZOGO_AUTH_MODE: "oidc" })).toThrow(
      "VITE_ZOGO_OIDC_AUTHORIZE_URL",
    );
  });

  it("rejects an unknown auth mode and a missing variable without echoing values", () => {
    expect(() => parseFrontendEnv({ ...base, VITE_ZOGO_AUTH_MODE: "secret-x" })).toThrow(/local-test or oidc/);
    try {
      parseFrontendEnv({ ...base, VITE_ZOGO_AUTH_MODE: "secret-x" });
    } catch (error) {
      expect(String(error)).not.toContain("secret-x");
    }
    expect(() => parseFrontendEnv({ VITE_ZOGO_AUTH_MODE: "oidc" })).toThrow("VITE_ZOGO_APP_ID");
  });
});
