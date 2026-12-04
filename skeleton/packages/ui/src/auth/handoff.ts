import { findSeedIdentity } from "./seedIdentities";

/**
 * Cross-app sign-in hand-off (local-test mode only).
 *
 * The three web apps run on different origins, so `sessionStorage` is not shared. When the
 * user follows an app-switcher link in local-test mode, the link carries the seed *subject
 * name* plus an issue timestamp in the URL **fragment** (`#zogo_handoff=alice~1700000000000`).
 * A fragment is never sent to a server, appears in no access log and not in `Referer`. The
 * receiving app consumes it once, removes it from the address bar, and only accepts it when
 * (a) the subject is in the seeded list, (b) it is younger than `HANDOFF_TTL_MS`, and
 * (c) the receiving app has no session yet. No bearer token is ever placed in a URL.
 *
 * In oidc mode there is no hand-off: the identity provider's own session provides single
 * sign-on when the other app redirects to the provider.
 */
export const HANDOFF_PARAM = "zogo_handoff";
export const HANDOFF_TTL_MS = 60_000;

export function buildHandoffHref(url: string, subject: string, now: number): string {
  const base = url.split("#")[0] ?? url;
  return `${base}#${HANDOFF_PARAM}=${encodeURIComponent(subject)}~${now}`;
}

/** Returns the subject when `hash` holds a fresh, seeded hand-off; otherwise null. */
export function parseHandoff(hash: string, now: number): string | null {
  const params = new URLSearchParams(hash.startsWith("#") ? hash.slice(1) : hash);
  const raw = params.get(HANDOFF_PARAM);
  if (raw === null) return null;
  const separator = raw.lastIndexOf("~");
  if (separator <= 0) return null;
  const subject = raw.slice(0, separator);
  const issuedAt = Number(raw.slice(separator + 1));
  if (!Number.isFinite(issuedAt)) return null;
  const age = now - issuedAt;
  if (age < 0 || age > HANDOFF_TTL_MS) return null;
  return findSeedIdentity(subject) === undefined ? null : subject;
}

export function hasHandoffParam(hash: string): boolean {
  return new URLSearchParams(hash.startsWith("#") ? hash.slice(1) : hash).has(HANDOFF_PARAM);
}

/** Removes the hand-off fragment from the address bar without adding a history entry. */
export function stripHandoff(location: Location, history: History): void {
  if (!hasHandoffParam(location.hash)) return;
  history.replaceState(history.state, "", `${location.pathname}${location.search}`);
}
