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
 * Public URLs from the build environment must be http(s) without credentials. Rejects
 * `javascript:`, `data:` and the like before they reach an `href` or a redirect. Messages
 * name the variable only, never the value.
 */
export function assertHttpUrl(name: string, value: string, options: { readonly httpsOnly?: boolean } = {}): string {
  let parsed: URL;
  try {
    parsed = new URL(value);
  } catch {
    throw new Error(`Invalid frontend configuration: ${name} must be an absolute http(s) URL`);
  }
  const loopback = parsed.hostname === "localhost" || parsed.hostname === "127.0.0.1" || parsed.hostname === "[::1]";
  const schemeOk = parsed.protocol === "https:" || (parsed.protocol === "http:" && (options.httpsOnly !== true || loopback));
  if (!schemeOk || parsed.username !== "" || parsed.password !== "") {
    throw new Error(`Invalid frontend configuration: ${name} must be an https URL without credentials (http only for localhost)`);
  }
  return value;
}

/** Accepts `local_test` as an alias of `local-test`; anything else is returned unchanged. */
function normalizeAuthMode(mode: string): string {
  return mode === "local_test" ? "local-test" : mode;
}

/**
 * Builds the frontend configuration from `import.meta.env`-style values.
 * Error messages name the variable only, never a value.
 */
export function parseFrontendEnv(env: PublicEnv): FrontendConfig {
  const appId = required(env, "VITE_ZOGO_APP_ID");
  const baseUrl = required(env, "VITE_ZOGO_API_BASE_URL").replace(/\/+$/, "");
  const mode = normalizeAuthMode(required(env, "VITE_ZOGO_AUTH_MODE"));
  if (mode === "local-test") {
    const subject = env["VITE_ZOGO_LOCAL_TEST_SUBJECT"]?.trim();
    const auth = new LocalTestAuthProvider(subject === undefined || subject === "" ? null : subject);
    return { appId, baseUrl, authMode: mode, auth };
  }
  if (mode === "oidc") {
    const auth = new OidcRedirectAuthProvider(assertHttpUrl("VITE_ZOGO_OIDC_AUTHORIZE_URL", required(env, "VITE_ZOGO_OIDC_AUTHORIZE_URL"), { httpsOnly: true }));
    return { appId, baseUrl, authMode: mode, auth };
  }
  throw new Error("Invalid frontend configuration: VITE_ZOGO_AUTH_MODE must be local-test or oidc");
}

/** Application ids that can appear in the app switcher. */
export const SWITCHER_APPS = [
  { id: "cloud", label: "ZOGO Cloud", envKey: "VITE_ZOGO_APP_URL_CLOUD" },
  { id: "home", label: "ZOGO Home", envKey: "VITE_ZOGO_APP_URL_HOME" },
  { id: "status-desk", label: "ZOGO Status Desk", envKey: "VITE_ZOGO_APP_URL_STATUS_DESK" },
] as const;

export interface AppLinkTarget {
  readonly id: string;
  readonly label: string;
  readonly url: string;
}

/** Everything `ZogoApp` needs. Contains no secret: every value is a public `VITE_` setting. */
export interface ZogoConfig {
  readonly appId: string;
  readonly baseUrl: string;
  readonly authMode: "local-test" | "oidc";
  readonly oidcAuthorizeUrl: string | null;
  /** Optional suggested identity in local-test mode (VITE_ZOGO_LOCAL_TEST_SUBJECT). Never signs in by itself. */
  readonly defaultSubject: string | null;
  readonly appLinks: readonly AppLinkTarget[];
}

function optional(env: PublicEnv, name: string): string | null {
  const value = env[name]?.trim();
  return value === undefined || value === "" ? null : value;
}

/** Parses the public environment for `ZogoApp`. Unlike `parseFrontendEnv` it never builds an auth provider. */
export function parseZogoEnv(env: PublicEnv): ZogoConfig {
  const appId = required(env, "VITE_ZOGO_APP_ID");
  const baseUrl = required(env, "VITE_ZOGO_API_BASE_URL").replace(/\/+$/, "");
  const mode = normalizeAuthMode(required(env, "VITE_ZOGO_AUTH_MODE"));
  if (mode !== "local-test" && mode !== "oidc") {
    throw new Error("Invalid frontend configuration: VITE_ZOGO_AUTH_MODE must be local-test or oidc");
  }
  const oidcAuthorizeUrl = mode === "oidc" ? assertHttpUrl("VITE_ZOGO_OIDC_AUTHORIZE_URL", required(env, "VITE_ZOGO_OIDC_AUTHORIZE_URL"), { httpsOnly: true }) : null;
  const appLinks: AppLinkTarget[] = [];
  for (const app of SWITCHER_APPS) {
    const url = optional(env, app.envKey);
    if (url !== null) appLinks.push({ id: app.id, label: app.label, url: assertHttpUrl(app.envKey, url) });
  }
  return {
    appId,
    baseUrl,
    authMode: mode,
    oidcAuthorizeUrl,
    defaultSubject: mode === "local-test" ? optional(env, "VITE_ZOGO_LOCAL_TEST_SUBJECT") : null,
    appLinks,
  };
}