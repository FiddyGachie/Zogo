/**
 * Typed portal configuration. Every URL comes from a `VITE_ZOGO_PORTAL_*` variable with a default,
 * and must be an absolute http(s) URL; anything else stops the portal at startup (see main.tsx).
 */
export interface PortalConfig {
  /** Repository base URL without a trailing slash. */
  readonly repoUrl: string;
  readonly cloudUrl: string;
  readonly homeUrl: string;
  readonly statusDeskUrl: string;
}

export const DEFAULT_PORTAL_CONFIG: PortalConfig = {
  repoUrl: "https://github.com/FiddyGachie/Zogo",
  cloudUrl: "http://localhost:5173",
  homeUrl: "http://localhost:5174",
  statusDeskUrl: "http://localhost:5175",
};

export class PortalConfigError extends Error {
  readonly variable: string;
  constructor(variable: string, reason: string) {
    super(`${variable}: ${reason}`);
    this.name = "PortalConfigError";
    this.variable = variable;
  }
}

type Env = Readonly<Record<string, unknown>>;

function readUrl(env: Env, variable: string, fallback: string): string {
  const raw = env[variable];
  if (raw === undefined || raw === null) return fallback;
  if (typeof raw !== "string") throw new PortalConfigError(variable, "must be a string");
  const value = raw.trim();
  if (value === "") return fallback;
  let url: URL;
  try {
    url = new URL(value);
  } catch {
    throw new PortalConfigError(variable, "must be an absolute http(s) URL");
  }
  if (url.protocol !== "http:" && url.protocol !== "https:") {
    throw new PortalConfigError(variable, "must use http or https");
  }
  if (url.username !== "" || url.password !== "") {
    throw new PortalConfigError(variable, "must not contain credentials");
  }
  return url.toString();
}

/** Parses and validates the portal configuration; throws PortalConfigError on the first bad value. */
export function loadPortalConfig(env: Env): PortalConfig {
  const repo = readUrl(env, "VITE_ZOGO_PORTAL_REPO_URL", DEFAULT_PORTAL_CONFIG.repoUrl);
  return {
    repoUrl: repo.replace(/\/+$/, ""),
    cloudUrl: readUrl(env, "VITE_ZOGO_PORTAL_CLOUD_URL", DEFAULT_PORTAL_CONFIG.cloudUrl),
    homeUrl: readUrl(env, "VITE_ZOGO_PORTAL_HOME_URL", DEFAULT_PORTAL_CONFIG.homeUrl),
    statusDeskUrl: readUrl(
      env,
      "VITE_ZOGO_PORTAL_STATUS_DESK_URL",
      DEFAULT_PORTAL_CONFIG.statusDeskUrl,
    ),
  };
}

/** GitHub blob URL of a repository file or folder on the main branch. */
export function repoDocUrl(config: PortalConfig, path: string): string {
  return `${config.repoUrl}/blob/main/${path}`;
}
