import { QueryClient, QueryClientProvider, useQuery } from "@tanstack/react-query";
import { useEffect, useMemo, useState, type ReactElement, type ReactNode } from "react";
import { fetchMe, type FetchLike } from "./api";
import type { AuthProvider } from "./auth";
import { AppSwitcher, UserMenu } from "./auth/Menus";
import { SignInPage } from "./auth/SignInPage";
import { findSeedIdentity } from "./auth/seedIdentities";
import { SessionProvider, useSession, type SessionValue } from "./auth/session";
import type { SessionStore } from "./auth/sessionStore";
import { TenantPrompt, type TenantOption } from "./auth/Tenant";
import { AppShell } from "./components/AppShell";
import { ErrorState, LoadingState, ToastProvider, ToastRegion } from "./components/States";
import type { ZogoConfig } from "./frontendConfig";
import { RouterProvider, SIGN_IN_PATH, safeReturnTo, useLocation, useNavigate } from "./router";
import type { ShellNavigation } from "./shell/navigation";
import { SampleBanner, SampleModeProvider, SampleToggle, useSampleMode } from "./shell/SampleMode";
import { MobileAccountSheet, WorkspaceSwitcher } from "./shell/Workspace";

export interface ZogoAppProps {
  readonly config: ZogoConfig;
  /** Brand text in the header, e.g. "ZOGO Cloud". */
  readonly brand: string;
  readonly footer?: ReactNode;
  /** Shown only when the user is signed in and a tenant is resolved. */
  readonly children: ReactNode;
  /** Test/dev seams. */
  readonly fetchImpl?: FetchLike;
  readonly queryClient?: QueryClient;
  readonly store?: SessionStore;
  readonly oidcAuth?: AuthProvider;
  /** Section navigation for the adaptive rail / bottom bar. Shown only to signed-in users. */
  readonly navigation?: ShellNavigation;
  /**
   * Sample workspace. `allowed` must come from a build-time constant so production builds drop
   * the mode (see docs/design/cloud-ux-rationale.md). `initialEnabled` is a test seam.
   */
  readonly sampleWorkspace?: { readonly allowed: boolean; readonly initialEnabled?: boolean };
}

function newQueryClient(): QueryClient {
  return new QueryClient({ defaultOptions: { queries: { retry: false, refetchOnWindowFocus: false } } });
}

/**
 * The shared application frame: query cache, router, session, toasts, app shell, route
 * guard, sign-in page, tenant handling and the header menus. Apps render their own
 * pages as `children` (use `Routes` for several pages) and call `useApiClient()` for data.
 */
export function ZogoApp(props: ZogoAppProps): ReactElement {
  const [ownClient] = useState(newQueryClient);
  return (
    <QueryClientProvider client={props.queryClient ?? ownClient}>
      <RouterProvider>
        <SessionProvider
          config={props.config}
          {...(props.fetchImpl === undefined ? {} : { fetchImpl: props.fetchImpl })}
          {...(props.store === undefined ? {} : { store: props.store })}
          {...(props.oidcAuth === undefined ? {} : { oidcAuth: props.oidcAuth })}
        >
          <SampleModeProvider
            allowed={props.sampleWorkspace?.allowed === true}
            initialEnabled={props.sampleWorkspace?.initialEnabled === true}
          >
            <ToastProvider>
              <Frame brand={props.brand} footer={props.footer} navigation={props.navigation}>
                {props.children}
              </Frame>
            </ToastProvider>
          </SampleModeProvider>
        </SessionProvider>
      </RouterProvider>
    </QueryClientProvider>
  );
}

function tenantsFor(session: SessionValue, meTenant: TenantOption | undefined): readonly TenantOption[] {
  const list: TenantOption[] = [];
  // Local-test: the seed knows each identity's tenants. `/me` returns only the active tenant
  // today, so in oidc mode the list holds that one tenant (plus manual entry when empty).
  if (session.subject !== null) {
    for (const membership of findSeedIdentity(session.subject)?.memberships ?? []) {
      list.push({ id: membership.id, name: membership.name, role: membership.role });
    }
  }
  if (meTenant !== undefined && !list.some((tenant) => tenant.id === meTenant.id)) list.push(meTenant);
  return list;
}

interface FrameProps {
  readonly brand: string;
  readonly footer: ReactNode;
  readonly navigation: ShellNavigation | undefined;
  readonly children: ReactNode;
}

function Frame({ brand, footer, navigation, children }: FrameProps): ReactElement {
  const session = useSession();
  const sample = useSampleMode();
  const location = useLocation();
  const navigate = useNavigate();
  const { config, status } = session;
  const onSignInPath = location.pathname === SIGN_IN_PATH;

  const meQuery = useQuery({
    queryKey: ["zogo", "me", config.baseUrl, session.subject, session.tenantId ?? null],
    queryFn: () =>
      fetchMe(
        session.fetchImpl === undefined
          ? { baseUrl: config.baseUrl, auth: session.auth }
          : { baseUrl: config.baseUrl, auth: session.auth, fetchImpl: session.fetchImpl },
        session.tenantId,
      ),
    enabled: status === "signed_in",
    retry: false,
    refetchOnWindowFocus: false,
  });

  const { reportApiError } = session;
  useEffect(() => {
    if (meQuery.error !== null) reportApiError(meQuery.error);
  }, [meQuery.error, reportApiError]);

  // Route guard: signed-out users go to the sign-in page and come back afterwards.
  useEffect(() => {
    if (status === "signed_out" && !onSignInPath) {
      const wanted = `${location.pathname}${location.search}`;
      const returnTo = safeReturnTo(wanted);
      const target = returnTo === null || returnTo === "/" ? SIGN_IN_PATH : `${SIGN_IN_PATH}?returnTo=${encodeURIComponent(returnTo)}`;
      navigate(target, { replace: true });
    } else if (status === "signed_in" && onSignInPath) {
      navigate(safeReturnTo(new URLSearchParams(location.search).get("returnTo")) ?? "/", { replace: true });
    }
  }, [status, onSignInPath, location.pathname, location.search, navigate]);

  const me = meQuery.data;
  const meTenant = useMemo<TenantOption | undefined>(
    () => (me === undefined ? undefined : { id: me.tenant_id, name: me.tenant_name, role: me.role }),
    [me],
  );
  const tenants = useMemo(() => tenantsFor(session, meTenant), [session, meTenant]);
  const currentTenantId = session.tenantId ?? me?.tenant_id;
  const currentTenantName = tenants.find((tenant) => tenant.id === currentTenantId)?.name ?? me?.tenant_name;

  let content: ReactNode;
  if (status === "checking") {
    content = <LoadingState label="Checking your session" />;
  } else if (status === "signed_out") {
    content = onSignInPath ? <SignInPage appName={brand} /> : <LoadingState label="Redirecting to sign in" />;
  } else if (session.tenantIssue !== null) {
    content = (
      <TenantPrompt issue={session.tenantIssue} tenants={tenants} currentTenantId={currentTenantId} onSelect={session.selectTenant} />
    );
  } else if (meQuery.isPending) {
    content = <LoadingState label="Loading your workspace" />;
  } else if (meQuery.isError) {
    content = <ErrorState error={meQuery.error} onRetry={() => void meQuery.refetch()} />;
  } else {
    content = children;
  }

  const signedIn = status === "signed_in";
  const workspaceReady = signedIn && session.tenantIssue === null && me !== undefined;
  const displayName = me?.subject ?? session.subject ?? "you";
  // The workspace switcher lists only what `/me` confirmed; other workspaces are typed by ID
  // and sent only as `X-Zogo-Tenant`, where the server re-checks membership.
  const memberships = useMemo<readonly TenantOption[]>(() => (meTenant === undefined ? [] : [meTenant]), [meTenant]);
  const { setEnabled: setSampleEnabled } = sample;
  useEffect(() => {
    if (!signedIn) setSampleEnabled(false);
  }, [signedIn, setSampleEnabled]);
  const signOut = (): void => {
    setSampleEnabled(false);
    session.signOut();
  };
  return (
    <AppShell
      appId={config.appId}
      brand={brand}
      footer={footer}
      status={<ToastRegion />}
      {...(workspaceReady && navigation !== undefined ? { navigation } : {})}
      banner={workspaceReady ? <SampleBanner /> : undefined}
      headerActions={workspaceReady ? <SampleToggle /> : undefined}
      appSwitcher={
        signedIn ? (
          <AppSwitcher links={config.appLinks} currentAppId={config.appId} handoffSubject={config.authMode === "local-test" ? session.subject : null} />
        ) : undefined
      }
      tenantSwitcher={
        signedIn ? (
          <WorkspaceSwitcher
            memberships={memberships}
            currentTenantId={currentTenantId}
            currentName={currentTenantName}
            onSelect={session.selectTenant}
          />
        ) : undefined
      }
      userMenu={signedIn ? <UserMenu name={displayName} role={me?.role} tenantName={me?.tenant_name} onSignOut={signOut} /> : undefined}
      mobileAccount={
        signedIn ? (
          <MobileAccountSheet
            name={displayName}
            role={me?.role}
            tenantName={me?.tenant_name}
            memberships={memberships}
            currentTenantId={currentTenantId}
            onSelect={session.selectTenant}
            onSignOut={signOut}
            extra={workspaceReady ? <SampleToggle /> : undefined}
          />
        ) : undefined
      }
    >
      {content}
    </AppShell>
  );
}
