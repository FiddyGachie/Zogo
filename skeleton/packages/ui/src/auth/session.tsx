import { useQueryClient } from "@tanstack/react-query";
import {
  createContext,
  useCallback,
  useContext,
  useEffect,
  useMemo,
  useState,
  useSyncExternalStore,
  type ReactElement,
  type ReactNode,
} from "react";
import { ApiError, apiRequest, type FetchLike, type RawBody } from "../api";
import { LocalTestAuthProvider, OidcRedirectAuthProvider, type AuthProvider } from "../auth";
import type { ZogoConfig } from "../frontendConfig";
import { parseHandoff, stripHandoff } from "./handoff";
import { safeReturnTo } from "../router";
import { OIDC_SCOPE, SessionStore } from "./sessionStore";
import { validateTenantId } from "./Tenant";

export type SessionStatus = "checking" | "signed_out" | "signed_in";

export type TenantIssueKind = "selection_required" | "not_permitted";

/** A tenant problem reported by the API; the UI shows the tenant switcher in response. */
export interface TenantIssue {
  readonly kind: TenantIssueKind;
  readonly message: string;
  readonly correlationId: string | undefined;
}

export interface SessionValue {
  readonly config: ZogoConfig;
  readonly status: SessionStatus;
  /** Seed subject in local-test mode; null in oidc mode (read it from `/me`). */
  readonly subject: string | null;
  /** Token source for API calls. Never persisted in `localStorage`. */
  readonly auth: AuthProvider;
  readonly fetchImpl: FetchLike | undefined;
  /** Selected tenant for this user; sent only as `X-Zogo-Tenant`. */
  readonly tenantId: string | undefined;
  readonly tenantIssue: TenantIssue | null;
  /** Message to show on the sign-in page after a forced sign-out. */
  readonly notice: string | null;
  signInLocal(subject: string, returnTo?: string): void;
  signInOidc(returnTo?: string): void;
  selectTenant(tenantId: string): void;
  /** Signs out, clears session storage and the React Query cache. */
  signOut(message?: string): void;
  /**
   * Maps an API failure to session state. Returns true when it was a session or tenant
   * problem that the shell now handles (401 -> sign-out; 400/403 tenant -> switcher).
   */
  reportApiError(error: unknown): boolean;
  readonly store: SessionStore;
}

const SessionContext = createContext<SessionValue | null>(null);

export const SESSION_EXPIRED_MESSAGE = "Your session is no longer valid. Sign in again to continue.";

/**
 * TODO(oidc): PKCE callback handling is NOT implemented. A real adapter must, on return
 * from the identity provider, verify `state`, exchange the code with the PKCE verifier,
 * keep the resulting tokens in memory only (never `localStorage`), and expose them through
 * `AuthProvider.getToken()`. Until then `OidcRedirectAuthProvider.getToken()` is null, so an
 * oidc-mode user is never shown as signed in. Implement this interface and pass it as
 * `oidcCallback` to `ZogoApp`; the callback route is not wired and nothing here fakes it.
 */
export interface OidcCallbackHandler {
  /** Completes sign-in for the given callback URL. Resolves with the post-login return path. */
  handleCallback(callbackUrl: URL): Promise<{ readonly returnTo: string | null }>;
}

export interface SessionProviderProps {
  readonly config: ZogoConfig;
  readonly store?: SessionStore;
  readonly fetchImpl?: FetchLike;
  /** Test seam; defaults to a redirecting `OidcRedirectAuthProvider`. */
  readonly oidcAuth?: AuthProvider;
  readonly children: ReactNode;
}

function useStore(provided: SessionStore | undefined, config: ZogoConfig): SessionStore {
  const [store] = useState(() => {
    const created = provided ?? new SessionStore();
    if (config.authMode === "local-test" && created.getSubject() === null) {
      const subject = parseHandoff(window.location.hash, Date.now());
      if (subject !== null) created.signIn(subject);
    }
    if (config.authMode === "local-test") stripHandoff(window.location, window.history);
    return created;
  });
  return store;
}

export function SessionProvider(props: SessionProviderProps): ReactElement {
  const { config, fetchImpl, children } = props;
  const queryClient = useQueryClient();
  const store = useStore(props.store, config);
  const storedSubject = useSyncExternalStore(store.subscribe, store.getSubject, () => null);
  const [notice, setNotice] = useState<string | null>(null);
  const [tenantIssue, setTenantIssue] = useState<TenantIssue | null>(null);

  const oidcAuth = useMemo<AuthProvider>(
    () => props.oidcAuth ?? new OidcRedirectAuthProvider(config.oidcAuthorizeUrl ?? "/"),
    [props.oidcAuth, config.oidcAuthorizeUrl],
  );
  const [oidcSignedIn, setOidcSignedIn] = useState<boolean | null>(config.authMode === "oidc" ? null : false);
  useEffect(() => {
    if (config.authMode !== "oidc") return;
    let cancelled = false;
    void oidcAuth.getToken().then((token) => {
      if (!cancelled) setOidcSignedIn(token !== null);
    });
    return () => {
      cancelled = true;
    };
  }, [config.authMode, oidcAuth]);

  const isLocal = config.authMode === "local-test";
  const subject = isLocal ? storedSubject : null;
  const scope = subject ?? OIDC_SCOPE;
  const tenantSnapshot = useSyncExternalStore(
    store.subscribe,
    () => store.getTenant(scope) ?? "",
    () => "",
  );
  // A stored value that is not a UUID is ignored, so only a UUID is ever sent as the tenant header.
  const tenantId = tenantSnapshot === "" || validateTenantId(tenantSnapshot) !== null ? undefined : tenantSnapshot;

  const status: SessionStatus = isLocal
    ? subject === null
      ? "signed_out"
      : "signed_in"
    : oidcSignedIn === null
      ? "checking"
      : oidcSignedIn
        ? "signed_in"
        : "signed_out";

  const auth = useMemo<AuthProvider>(
    () => (isLocal ? new LocalTestAuthProvider(subject) : oidcAuth),
    [isLocal, subject, oidcAuth],
  );

  const signOut = useCallback(
    (message?: string) => {
      store.clear();
      queryClient.clear();
      setTenantIssue(null);
      setNotice(message ?? null);
      if (config.authMode === "oidc") setOidcSignedIn(false);
    },
    [store, queryClient, config.authMode],
  );

  const signInLocal = useCallback(
    (next: string) => {
      setNotice(null);
      setTenantIssue(null);
      queryClient.clear();
      store.signIn(next);
    },
    [store, queryClient],
  );

  const signInOidc = useCallback(
    (returnTo?: string) => {
      const safe = safeReturnTo(returnTo);
      if (safe !== null) store.setReturnTo(safe);
      setNotice(null);
      void oidcAuth.signIn();
    },
    [store, oidcAuth],
  );

  const selectTenant = useCallback(
    (next: string) => {
      if (validateTenantId(next) !== null) return;
      store.setTenant(scope, next.trim());
      setTenantIssue(null);
      queryClient.clear();
    },
    [store, scope, queryClient],
  );

  const reportApiError = useCallback(
    (error: unknown): boolean => {
      if (!(error instanceof ApiError)) return false;
      if (error.status === 401) {
        signOut(SESSION_EXPIRED_MESSAGE);
        return true;
      }
      const code = error.error?.code;
      if (error.status === 400 && code === "tenant_selection_required") {
        setTenantIssue({ kind: "selection_required", message: error.message, correlationId: error.error?.correlation_id });
        return true;
      }
      if (error.status === 403 && code === "tenant_not_permitted") {
        store.clearTenant(scope);
        setTenantIssue({ kind: "not_permitted", message: error.message, correlationId: error.error?.correlation_id });
        return true;
      }
      return false;
    },
    [signOut, store, scope],
  );

  const value = useMemo<SessionValue>(
    () => ({
      config,
      status,
      subject,
      auth,
      fetchImpl,
      tenantId,
      tenantIssue,
      notice,
      signInLocal,
      signInOidc,
      selectTenant,
      signOut,
      reportApiError,
      store,
    }),
    [config, status, subject, auth, fetchImpl, tenantId, tenantIssue, notice, signInLocal, signInOidc, selectTenant, signOut, reportApiError, store],
  );

  return <SessionContext.Provider value={value}>{children}</SessionContext.Provider>;
}

export function useSession(): SessionValue {
  const context = useContext(SessionContext);
  if (context === null) throw new Error("useSession must be used inside <ZogoApp> or <SessionProvider>.");
  return context;
}

export interface ApiClient {
  /**
   * Authenticated JSON request below `config.baseUrl`. Adds `Authorization`,
   * `X-Zogo-Tenant` (if selected) and `X-Zogo-App`; reports 401/tenant failures to the
   * session, then rethrows the `ApiError` so the caller can render its own error state.
   */
  request<T>(
    path: string,
    options?: ApiClientRequestOptions<T>,
  ): Promise<T>;
}

export interface ApiClientRequestOptions<T> {
  readonly method?: string;
  /** JSON-serialised. Excludes `rawBody`. */
  readonly body?: unknown;
  /** Sent unchanged with its own `Content-Type`. Excludes `body`. */
  readonly rawBody?: RawBody;
  /**
   * Extra request headers such as `Idempotency-Key`. `Authorization`, `Content-Type` and any
   * `X-Zogo-*` header are reserved: passing one throws a `TypeError` before anything is sent.
   */
  readonly headers?: Readonly<Record<string, string>>;
  readonly parse?: (payload: unknown) => T;
}

const RESERVED_HEADER = /^(authorization|content-type|x-zogo-.*)$/i;

/** Header names a caller may not set through `request`; compared case-insensitively. */
export function assertAllowedExtraHeaders(headers: Readonly<Record<string, string>> | undefined): void {
  if (headers === undefined) return;
  for (const name of Object.keys(headers)) {
    if (RESERVED_HEADER.test(name.trim())) throw new TypeError(`The header ${name} is set by the client and cannot be overridden.`);
  }
}

/** Use this (not bare `fetch`) so sign-out and tenant handling are consistent in every app. */
export function useApiClient(): ApiClient {
  const session = useSession();
  const { config, auth, fetchImpl, tenantId, reportApiError } = session;
  return useMemo<ApiClient>(
    () => ({
      async request<T>(
        path: string,
        options: ApiClientRequestOptions<T> = {},
      ): Promise<T> {
        assertAllowedExtraHeaders(options.headers);
        try {
          return await apiRequest<T>({
            config: fetchImpl === undefined ? { baseUrl: config.baseUrl, auth } : { baseUrl: config.baseUrl, auth, fetchImpl },
            tenantId,
            path,
            headers: { ...options.headers, "X-Zogo-App": config.appId },
            ...(options.method === undefined ? {} : { method: options.method }),
            ...(options.body === undefined ? {} : { body: options.body }),
            ...(options.rawBody === undefined ? {} : { rawBody: options.rawBody }),
            ...(options.parse === undefined ? {} : { parse: options.parse }),
          });
        } catch (error) {
          reportApiError(error);
          throw error;
        }
      },
    }),
    [config.baseUrl, config.appId, auth, fetchImpl, tenantId, reportApiError],
  );
}
