/**
 * Security response headers for the Vite dev and preview servers. Hosted builds get the same set from
 * each app's `amplify.yml` `customHeaders`; keep the two in step (docs/DEPLOYMENT.md).
 *
 * Dev needs a relaxed policy: Vite's React plugin injects an inline refresh preamble script, Vite injects
 * `<style>` tags, and HMR uses a WebSocket. Preview serves the built files and uses the strict policy.
 */
export interface SecurityHeaderOptions {
  /** Absolute API origin (for example https://api.example.com). Omit when the API is same-origin. */
  readonly apiOrigin?: string;
  /** Dev server only: relaxes script-src/style-src and allows the HMR WebSocket on 127.0.0.1 and localhost at this port. */
  readonly dev?: { readonly port: number };
}

/** Returns the origin of an absolute http(s) URL, or null for relative paths such as `/api/v1`. */
export function originOf(value: string | undefined): string | null {
  if (value === undefined || value.trim() === "") return null;
  try {
    const url = new URL(value);
    return url.protocol === "https:" || url.protocol === "http:"
      ? url.origin
      : null;
  } catch {
    return null;
  }
}

export function buildCsp(options: SecurityHeaderOptions = {}): string {
  const connect = ["'self'"];
  if (options.apiOrigin !== undefined) connect.push(options.apiOrigin);
  if (options.dev !== undefined) {
    const port = String(options.dev.port);
    connect.push(`ws://127.0.0.1:${port}`, `ws://localhost:${port}`);
  }
  const dev = options.dev !== undefined;
  return [
    "default-src 'self'",
    dev ? "script-src 'self' 'unsafe-inline'" : "script-src 'self'",
    dev ? "style-src 'self' 'unsafe-inline'" : "style-src 'self'",
    "img-src 'self' data:",
    "font-src 'self'",
    `connect-src ${connect.join(" ")}`,
    "form-action 'self'",
    "frame-ancestors 'none'",
    "base-uri 'none'",
    "object-src 'none'",
  ].join("; ");
}

/**
 * Headers for a dev or preview server, with the API origin taken from `VITE_ZOGO_API_BASE_URL`
 * (relative values such as `/api/v1` are same-origin and add nothing).
 */
export function headersFromEnv(
  env: Readonly<Record<string, string | undefined>>,
  dev?: { readonly port: number },
): Record<string, string> {
  const apiOrigin = originOf(env["VITE_ZOGO_API_BASE_URL"]);
  return securityHeaders({
    ...(apiOrigin === null ? {} : { apiOrigin }),
    ...(dev === undefined ? {} : { dev }),
  });
}

export function securityHeaders(
  options: SecurityHeaderOptions = {},
): Record<string, string> {
  return {
    "Content-Security-Policy": buildCsp(options),
    "X-Frame-Options": "DENY",
    "X-Content-Type-Options": "nosniff",
    "Referrer-Policy": "no-referrer",
    "Permissions-Policy":
      "camera=(), microphone=(), geolocation=(), payment=(), usb=()",
  };
}
