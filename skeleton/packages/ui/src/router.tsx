import {
  createContext,
  useCallback,
  useContext,
  useEffect,
  useMemo,
  useRef,
  useSyncExternalStore,
  type AnchorHTMLAttributes,
  type MouseEvent,
  type ReactElement,
  type ReactNode,
} from "react";
import { MAIN_ID } from "./components/AppShell";

/**
 * A deliberately small History-API router (no dependency). It supports exact paths with
 * `:param` segments, `navigate`, `<Link>`, and moves focus to `<main>` after a route
 * change so keyboard and screen-reader users land at the new content. It does not do
 * nested routes, loaders or a base path; adopt a full router only if those are needed.
 */
export const SIGN_IN_PATH = "/sign-in";
const NAV_EVENT = "zogo:navigate";

export interface LocationState {
  readonly pathname: string;
  readonly search: string;
  readonly hash: string;
}

export interface NavigateOptions {
  readonly replace?: boolean;
}

interface RouterContextValue {
  readonly location: LocationState;
  navigate(to: string, options?: NavigateOptions): void;
}

const RouterContext = createContext<RouterContextValue | null>(null);

function snapshot(): string {
  const { pathname, search, hash } = window.location;
  return `${pathname}${search}${hash}`;
}

function subscribe(listener: () => void): () => void {
  window.addEventListener("popstate", listener);
  window.addEventListener("hashchange", listener);
  window.addEventListener(NAV_EVENT, listener);
  return () => {
    window.removeEventListener("popstate", listener);
    window.removeEventListener("hashchange", listener);
    window.removeEventListener(NAV_EVENT, listener);
  };
}

export function parseLocation(url: string): LocationState {
  const parsed = new URL(url, "http://zogo.invalid");
  return { pathname: parsed.pathname, search: parsed.search, hash: parsed.hash };
}

/**
 * Accepts only same-origin absolute paths. Rejects `//host`, `/\host`, schemes and the
 * sign-in page itself, so `returnTo` cannot be used as an open redirect.
 */
export function safeReturnTo(value: string | null | undefined): string | null {
  if (value === null || value === undefined || value === "") return null;
  if (!value.startsWith("/") || value.startsWith("//") || value.includes("\\")) return null;
  if (/[\u0000-\u001f]/.test(value)) return null;
  if (parseLocation(value).pathname === SIGN_IN_PATH) return null;
  return value;
}

export function RouterProvider({ children }: { readonly children: ReactNode }): ReactElement {
  const current = useSyncExternalStore(subscribe, snapshot, () => "/");
  const location = useMemo(() => parseLocation(current), [current]);
  const firstPath = useRef(location.pathname);

  const navigate = useCallback((to: string, options?: NavigateOptions) => {
    if (options?.replace === true) window.history.replaceState(null, "", to);
    else window.history.pushState(null, "", to);
    window.dispatchEvent(new Event(NAV_EVENT));
  }, []);

  useEffect(() => {
    if (firstPath.current === location.pathname) return;
    firstPath.current = location.pathname;
    document.getElementById(MAIN_ID)?.focus({ preventScroll: false });
  }, [location.pathname]);

  const value = useMemo(() => ({ location, navigate }), [location, navigate]);
  return <RouterContext.Provider value={value}>{children}</RouterContext.Provider>;
}

function useRouterContext(): RouterContextValue {
  const context = useContext(RouterContext);
  if (context === null) throw new Error("Router hooks must be used inside <ZogoApp> or <RouterProvider>.");
  return context;
}

export function useLocation(): LocationState {
  return useRouterContext().location;
}

export function useNavigate(): RouterContextValue["navigate"] {
  return useRouterContext().navigate;
}

export type RouteParams = Readonly<Record<string, string>>;

/** Matches `/missions/:id` style patterns exactly; returns params or null. */
export function matchPath(pattern: string, pathname: string): RouteParams | null {
  const patternParts = pattern.split("/").filter(Boolean);
  const pathParts = pathname.split("/").filter(Boolean);
  if (patternParts.length !== pathParts.length) return null;
  const params: Record<string, string> = {};
  for (const [index, part] of patternParts.entries()) {
    const actual = pathParts[index];
    if (actual === undefined) return null;
    if (part.startsWith(":")) {
      try {
        params[part.slice(1)] = decodeURIComponent(actual);
      } catch {
        return null;
      }
    } else if (part !== actual) {
      return null;
    }
  }
  return params;
}

export interface RouteDefinition {
  readonly path: string;
  readonly element: (params: RouteParams) => ReactNode;
}

export interface RoutesProps {
  readonly routes: readonly RouteDefinition[];
  /** Rendered when nothing matches. */
  readonly notFound: ReactNode;
}

/** Renders the first matching route. Place inside `ZogoApp` children. */
export function Routes({ routes, notFound }: RoutesProps): ReactElement {
  const { pathname } = useLocation();
  for (const route of routes) {
    const params = matchPath(route.path, pathname);
    if (params !== null) return <>{route.element(params)}</>;
  }
  return <>{notFound}</>;
}

export interface LinkProps extends Omit<AnchorHTMLAttributes<HTMLAnchorElement>, "href"> {
  readonly to: string;
}

/** In-app link: client-side navigation for plain clicks, normal browser behaviour otherwise. */
export function Link({ to, onClick, children, ...rest }: LinkProps): ReactElement {
  const navigate = useNavigate();
  function handle(event: MouseEvent<HTMLAnchorElement>): void {
    onClick?.(event);
    if (
      event.defaultPrevented ||
      event.button !== 0 ||
      event.metaKey ||
      event.ctrlKey ||
      event.shiftKey ||
      event.altKey ||
      rest.target === "_blank"
    ) {
      return;
    }
    event.preventDefault();
    navigate(to);
  }
  return (
    <a {...rest} href={to} onClick={handle}>
      {children}
    </a>
  );
}
