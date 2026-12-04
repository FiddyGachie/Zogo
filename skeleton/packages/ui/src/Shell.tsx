import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { sameIdentity, type IdentityKey, type MeResponse } from "@zogo/contracts";
import {
  useEffect,
  useMemo,
  useRef,
  useState,
  type ReactElement,
  type ReactNode,
} from "react";
import { ApiError, type ApiConfig, type FetchLike } from "./api";
import type { AuthProvider } from "./auth";
import { useMe } from "./useMe";

export interface ShellProps {
  readonly title: string;
  readonly auth: AuthProvider;
  /** Base URL of the API, e.g. `/api/v1`. */
  readonly baseUrl?: string;
  /** Tenant selector, sent only as the `X-Zogo-Tenant` header. */
  readonly tenantId?: string;
  readonly fetchImpl?: FetchLike;
  readonly queryClient?: QueryClient;
  readonly children?: ReactNode;
  /** Called when `/me` returns an identity whose (issuer, subject) pair differs from the previous one. */
  readonly onIdentityChange?: (next: IdentityKey, previous: IdentityKey) => void;
}

function newQueryClient(): QueryClient {
  return new QueryClient({ defaultOptions: { queries: { retry: false } } });
}

export function Shell(props: ShellProps): ReactElement {
  const [ownClient] = useState(newQueryClient);
  return (
    <QueryClientProvider client={props.queryClient ?? ownClient}>
      <ShellContent {...props} />
    </QueryClientProvider>
  );
}

function ShellContent(props: ShellProps): ReactElement {
  const { title, auth, tenantId, fetchImpl, onIdentityChange } = props;
  const baseUrl = props.baseUrl ?? "/api/v1";
  const config = useMemo<ApiConfig>(
    () => (fetchImpl === undefined ? { baseUrl, auth } : { baseUrl, auth, fetchImpl }),
    [baseUrl, auth, fetchImpl],
  );
  const query = useMe(config, tenantId);

  const previous = useRef<IdentityKey | null>(null);
  const me = query.data;
  useEffect(() => {
    if (me === undefined) return;
    const next: IdentityKey = { issuer: me.issuer, subject: me.subject };
    const prior = previous.current;
    previous.current = next;
    if (prior !== null && !sameIdentity(prior, next)) onIdentityChange?.(next, prior);
  }, [me, onIdentityChange]);

  return (
    <div className="zogo-shell">
      <header className="zogo-shell__header">
        <h1>{title}</h1>
      </header>
      {me !== undefined ? <AppNav apps={me.apps} /> : null}
      <main className="zogo-shell__main" id="main" tabIndex={-1}>
        {query.isPending ? <p role="status">Loading</p> : null}
        {query.isError ? <ErrorView error={query.error} auth={auth} /> : null}
        {me !== undefined ? <MeView me={me} /> : null}
        {props.children}
      </main>
    </div>
  );
}

function AppNav({ apps }: { readonly apps: readonly string[] }): ReactElement {
  return (
    <nav aria-label="Apps">
      {apps.length > 0 ? (
        <ul>
          {apps.map((appId) => (
            <li key={appId}>
              <a href={`#${encodeURIComponent(appId)}`}>{appId}</a>
            </li>
          ))}
        </ul>
      ) : null}
    </nav>
  );
}

function MeView({ me }: { readonly me: MeResponse }): ReactElement {
  return (
    <section aria-label="Session">
      <dl>
        <dt>Subject</dt>
        <dd>{me.subject}</dd>
        <dt>Tenant</dt>
        <dd>{me.tenant_name}</dd>
        <dt>Role</dt>
        <dd>{me.role}</dd>
      </dl>
      {me.apps.length === 0 ? <p>No apps are installed for this tenant</p> : null}
    </section>
  );
}

function ErrorView({ error, auth }: { readonly error: Error; readonly auth: AuthProvider }): ReactElement {
  if (error instanceof ApiError && error.status === 401) {
    return (
      <section aria-label="Sign in">
        <p>Sign in to continue.</p>
        <button type="button" onClick={() => void auth.signIn()}>
          Sign in
        </button>
      </section>
    );
  }
  const apiError = error instanceof ApiError ? error : null;
  const correlationId = apiError?.error?.correlation_id;
  return (
    <div role="alert">
      <p>{error.message}</p>
      {correlationId !== undefined ? <p>Correlation ID: {correlationId}</p> : null}
    </div>
  );
}
