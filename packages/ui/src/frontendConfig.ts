import { LocalTestAuthProvider, OidcRedirectAuthProvider, type AuthProvider } from "./auth";

/** The public, `VITE_`-prefixed variables a frontend reads. None of them is a secret. */
export type PublicEnv = Readonly<Record<string, string | undefined>>;

export interface FrontendConfig {
  readonly appId: string;
  readonly baseUrl: string;
  readonly authMode: "local-test" | "oidc";
  readonly auth: AuthProvider;
}

function required(env: PublicEnv, name: string): string {
  const value = env[name];
  if (value === undefined || value.trim() === "") {
    throw new Error(`Missing frontend configuration: ${name}`);
  }
  return value.trim();
}

/**
 * Builds the frontend configuration from `import.meta.env`-style values.
 * Error messages name the variable only, never a value.
 */
export function parseFrontendEnv(env: PublicEnv): FrontendConfig {
  const appId = required(env, "VITE_ZOGO_APP_ID");
  const baseUrl = required(env, "VITE_ZOGO_API_BASE_URL").replace(/\/+$/, "");
  const mode = required(env, "VITE_ZOGO_AUTH_MODE");
  if (mode === "local-test") {
    const subject = env["VITE_ZOGO_LOCAL_TEST_SUBJECT"]?.trim();
    const auth = new LocalTestAuthProvider(subject === undefined || subject === "" ? null : subject);
    return { appId, baseUrl, authMode: mode, auth };
  }
  if (mode === "oidc") {
    const auth = new OidcRedirectAuthProvider(required(env, "VITE_ZOGO_OIDC_AUTHORIZE_URL"));
    return { appId, baseUrl, authMode: mode, auth };
  }
  throw new Error("Invalid frontend configuration: VITE_ZOGO_AUTH_MODE must be local-test or oidc");
}
